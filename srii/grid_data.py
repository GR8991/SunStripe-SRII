"""Independent, revision-aware EIA-930 grid archive; never modifies demand history."""
import argparse
import csv
import gzip
import io
import json
import math
import os
import re
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .market_history import DATA, REGIONS, HOUR, hour, stamp

BASE = "https://api.eia.gov/v2/electricity/rto/"
ROUTES = {"region-data": ("D", "NG", "TI"), "fuel-type-data": None}
CORE = ("D", "NG", "TI", "F:SUN", "F:WND")
FIELDS = ("period", "series", "value_mwh", "retrieved_at_utc", "revision")
DAYS = (7, 30, 90, 365)
FUEL = re.compile(r"F:[A-Z0-9_]{1,12}\Z")


class FetchError(ValueError):
    """Safe diagnostic: no request URLs, credentials or untrusted response text."""
    def __init__(self, message, stop=False):
        super().__init__(message)
        self.stop = stop


def label(t):
    return t.strftime("%Y-%m-%dT%H")


def series_ok(s):
    return isinstance(s, str) and (s in ROUTES["region-data"] or FUEL.fullmatch(s) is not None)


def numeric(v, series):
    if isinstance(v, bool):
        raise ValueError("Boolean observation")
    n = float(v)
    if not math.isfinite(n) or (series == "D" and n < 0):
        raise ValueError("Invalid observation")
    return n


def hours(first, last):
    a, b = hour(first), hour(last)
    if not a <= b or b - a >= timedelta(days=365):
        raise ValueError("Window must contain 1–8760 hours")
    return [label(a + i * HOUR) for i in range(int((b-a)/HOUR)+1)]


def cutoffs(days, now=None):
    if days not in DAYS:
        raise ValueError("Unsupported comparison window")
    t = now or datetime.now(timezone.utc)
    if t.tzinfo is None:
        raise ValueError("Timezone required")
    end = t.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=48)
    return label(end - timedelta(hours=24*days-1)), label(end)


def months(first, last):
    return sorted({p[:7] for p in hours(first, last)})


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def partition(data, region, month):
    if region not in REGIONS or not re.fullmatch(r"\d{4}-\d{2}", month):
        raise ValueError("Invalid grid partition")
    return Path(data)/"eia_grid"/region/(month+".csv.gz")


def read_partition(path, month):
    latest = {}
    rows = []
    if not path.exists():
        return rows, latest
    with gzip.open(path, "rt", encoding="utf8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise ValueError("Invalid grid archive schema")
        for r in reader:
            p, s = r["period"], r["series"]
            if None in r or not p or p[:7] != month or not series_ok(s):
                raise ValueError("Invalid grid archive row")
            t = stamp(r["retrieved_at_utc"])
            if hour(p) > t:
                raise ValueError("Observation later than retrieval")
            r["value_mwh"] = numeric(r["value_mwh"], s)
            r["revision"] = int(r["revision"])
            prev = latest.get((p,s))
            if r["revision"] != (prev["revision"]+1 if prev else 1):
                raise ValueError("Invalid grid revision chain")
            if prev and (t <= stamp(prev["retrieved_at_utc"]) or
                         r["value_mwh"] == prev["value_mwh"]):
                raise ValueError("Invalid grid revision chronology")
            rows.append(r)
            latest[p,s] = r
    return rows, latest


def write_observations(data, region, observations, retrieved):
    """Append changed observations only; never erase data when a field is absent."""
    t = stamp(retrieved)
    grouped = defaultdict(dict)
    for (p,s), v in observations.items():
        if hour(p)>t or not series_ok(s):
            raise ValueError("Invalid grid observation")
        grouped[p[:7]][p,s] = numeric(v,s)
    changed = 0
    for month, obs in sorted(grouped.items()):
        path = partition(data,region,month)
        rows, latest = read_partition(path,month)
        added = []
        for (p,s), v in sorted(obs.items()):
            prev = latest.get((p,s))
            if prev and t <= stamp(prev["retrieved_at_utc"]):
                if v != prev["value_mwh"]:
                    raise ValueError("Stale conflicting grid observation")
                continue
            if prev and prev["value_mwh"] == v:
                continue
            added.append(dict(period=p,series=s,value_mwh=v,
                              retrieved_at_utc=t.isoformat(),revision=prev["revision"]+1 if prev else 1))
        if added:
            out = io.StringIO(newline="")
            w = csv.DictWriter(out,fieldnames=FIELDS,lineterminator="\n")
            w.writeheader()
            w.writerows(sorted(rows+added,key=lambda r:(r["period"],r["series"],r["revision"])))
            atomic(path,gzip.compress(out.getvalue().encode("utf8"),mtime=0))
            changed += len(added)
    return changed


def read_window(data, region, first, last):
    all_rows = {}
    for month in months(first,last):
        _, latest = read_partition(partition(data,region,month),month)
        all_rows.update({k:v for k,v in latest.items() if first<=k[0]<=last})
    return all_rows


def parse_response(payload, route, region, first, last):
    """Validate complete response. Null is missing, never zero. Unknown fuel codes retained."""
    try:
        response = payload["response"]
        rows = response["data"]
        total = int(response["total"])
        if not isinstance(rows,list) or total<0 or len(rows)>5000 or len(rows)>total:
            raise ValueError
        if total>len(rows):
            return None, 0  # split window; never archive a truncated response
        found = {}
        nulls = 0
        for row in rows:
            p = row["period"]
            hour(p)
            if row["respondent"] != region:
                raise ValueError
            if route == "region-data":
                s = row["type"]
                if s not in ROUTES[route]:
                    raise ValueError
            else:
                s = "F:"+row["fueltype"]
                if not FUEL.fullmatch(s):
                    raise ValueError
            if not first<=p<=last:
                raise ValueError
            if row.get("value-units","").lower() != "megawatthours":
                raise ValueError
            value = row["value"]
            if value is None or value == "":
                nulls += 1
                continue
            v = numeric(value,s)
            if (p,s) in found and found[p,s]!=v:
                raise ValueError
            found[p,s] = v
        return found,nulls
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        raise FetchError("Unexpected EIA response schema, scope, units or value") from None


class Client:
    def __init__(self,key,get=None):
        self.key = key.strip()
        if not self.key:
            raise FetchError("EIA_API_KEY is not configured",True)
        if get is None:
            import requests
            get = requests.get
        self.get = get
        self.calls = 0

    def fetch(self,route,region,first,last):
        if self.calls>=500:
            raise FetchError("Request budget exhausted",True)
        self.calls += 1
        params = {"api_key":self.key,"frequency":"hourly","data[0]":"value",
                  "facets[respondent][]":region,"start":first,"end":last,
                  "sort[0][column]":"period","sort[0][direction]":"asc","length":5000,"offset":0}
        if route=="region-data":
            params["facets[type][]"] = list(ROUTES[route])
        try:
            response = self.get(BASE+route+"/data/",params=params,timeout=(10,40),allow_redirects=False)
        except Exception:
            raise FetchError("EIA transport failure") from None
        code = response.status_code
        if code!=200:
            raise FetchError("EIA HTTP "+str(code), code in (401,403,429))
        try:
            payload = response.json()
        except Exception:
            raise FetchError("EIA returned non-JSON data") from None
        observations, nulls = parse_response(payload,route,region,first,last)
        if observations is not None:
            return observations,nulls
        span = hours(first,last)
        if len(span)<2:
            raise FetchError("EIA response truncated for a single hour")
        mid = len(span)//2
        left,n1=self.fetch(route,region,span[0],span[mid-1])
        right,n2=self.fetch(route,region,span[mid],span[-1])
        return {**left,**right},n1+n2


def coverage(rows, periods):
    expected=set(periods)
    return {s:sum((p,s) in rows for p in expected) for s in CORE}


def status_path(data):
    return Path(data)/"eia_grid_status.json"


def read_status(data=DATA):
    path=status_path(data)
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else {}


def ingest(client, data=DATA, days=7, now=None, regions=REGIONS, pause=.25):
    first,last=cutoffs(days,now)
    periods=hours(first,last)
    status={"first":first,"last":last,"requested_hours":len(periods),
            "checked_at_utc":datetime.now(timezone.utc).isoformat(),"regions":{}}
    stopped=False
    for region in regions:
        errors=[]
        observed={}
        nulls=0
        for route, chunk in (("region-data",720),("fuel-type-data",336)):
            for i in range(0,len(periods),chunk):
                if stopped:
                    errors.append("Remaining requests stopped after authorization, rate or budget limit")
                    break
                a,b=periods[i],periods[min(i+chunk,len(periods))-1]
                try:
                    values,n=client.fetch(route,region,a,b)
                    observed.update(values)
                    nulls+=n
                except FetchError as exc:
                    errors.append(f"{route} {a}–{b}: {exc}")
                    stopped=exc.stop
                if pause:
                    time.sleep(pause)
        changed=write_observations(data,region,observed,datetime.now(timezone.utc).isoformat())
        archived=coverage(read_window(data,region,first,last),periods)
        fetched=coverage(observed,periods)
        ok=not errors and all(v==len(periods) for v in fetched.values())
        result=dict(status="Success" if ok else "Incomplete",errors=errors,
                    new_or_revised_rows=changed,null_source_rows=nulls,
                    fetched_core_hours=fetched,archived_core_hours=archived)
        status["regions"][region]=result
        print(f"{region}: {result['status']}; verified archive hours {archived}; retrieved core hours {fetched}",flush=True)
    atomic(status_path(data),(json.dumps(status,indent=2,sort_keys=True)+"\n").encode())
    return status


def check(data=DATA):
    status=read_status(data)
    if not status:
        print("Grid status unavailable")
        return False
    periods=hours(status["first"],status["last"])
    ok=True
    for region in REGIONS:
        counts=coverage(read_window(data,region,status["first"],status["last"]),periods)
        item=status["regions"].get(region,{})
        complete=(item.get("status")=="Success" and not item.get("errors") and
                  counts==item.get("archived_core_hours") and
                  all(v==len(periods) for v in counts.values()) and
                  item.get("fetched_core_hours")==counts)
        print(f"{region}: {'Success' if complete else 'Incomplete'}; {counts} / {len(periods)} hours per core series")
        ok &= complete
    return ok


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    r=sub.add_parser("ingest")
    r.add_argument("--days",type=int,choices=DAYS,default=7)
    sub.add_parser("check")
    args=p.parse_args()
    try:
        if args.command=="ingest":
            ingest(Client(os.environ.get("EIA_API_KEY","")),days=args.days)
            return 0
        return 0 if check() else 1
    except FetchError as exc:
        print(str(exc))
        return 1
    except Exception:
        print("Grid archive processing failed; inspect schema and tests. No credentials printed.")
        return 1


if __name__=="__main__":
    raise SystemExit(main())
