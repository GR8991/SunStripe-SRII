"""Bounded, manual EIA-930 demand backfill. Existing observations are never overwritten."""
import argparse
import json
import os
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .market_history import DATA, REGIONS, HOUR, demand, hour, partition, read_history, write_partition

URL = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
DAYS = (30, 90, 365)
CHUNK_HOURS = 90 * 24
LIMIT = 2500
STATUS = "eia_backfill_status.json"


class BackfillError(ValueError):
    """Sanitized failure that contains no URLs, API credentials, or response bodies."""


def label(t):
    return t.strftime("%Y-%m-%dT%H")


def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def chunks(start, end):
    while start <= end:
        stop = min(end, start + HOUR * (CHUNK_HOURS - 1))
        yield start, stop
        start = stop + HOUR


def labels(start, end):
    return {label(start + HOUR * i) for i in range(int((end-start)/HOUR)+1)}


def params(region, start, end):
    if region not in REGIONS or end < start or (end-start)/HOUR >= CHUNK_HOURS:
        raise BackfillError("Invalid bounded query")
    # One extra hour on each side avoids ambiguity in API date-bound inclusion.
    return {"frequency":"hourly", "data[0]":"value",
            "facets[respondent][]":region, "facets[type][]":"D",
            "start":label(start-HOUR), "end":label(end+HOUR),
            "sort[0][column]":"period", "sort[0][direction]":"asc", "length":LIMIT}


def decode(payload, region, start, end):
    """Reject truncated or inconsistent responses; null/negative values remain gaps."""
    try:
        response = payload["response"]
        raw = response["data"]
        total = int(response["total"])
        if not isinstance(raw,list) or total != len(raw) or total > LIMIT or total < 0:
            raise BackfillError("Truncated or inconsistent EIA result")
        out = {}
        for r in raw:
            if r["respondent"] != region or r["type"] != "D":
                raise BackfillError("Unexpected EIA series")
            t = hour(r["period"])
            if not start-HOUR <= t <= end+HOUR:
                raise BackfillError("EIA response outside requested bounds")
            if not start <= t <= end:
                continue
            if r.get("value") is None:
                continue
            if r.get("value-units","").lower() not in ("megawatthours","megawatt hours","mwh"):
                raise BackfillError("Unexpected EIA demand unit")
            try:
                value = demand(r["value"])
            except ValueError:
                continue
            if r["period"] in out and out[r["period"]] != value:
                raise BackfillError("Conflicting duplicate EIA hour")
            out[r["period"]] = value
        return out
    except BackfillError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        raise BackfillError("Invalid EIA response schema") from None


def request(region, start, end, key):
    """Limited retries, no redirects, no secrets or raw response body in logs."""
    import requests
    query = {**params(region,start,end), "api_key":key}
    for attempt in range(3):
        try:
            response = requests.get(URL, params=query, timeout=(10,45), allow_redirects=False)
            code = response.status_code
            if code == 200:
                try:
                    payload = response.json()
                except ValueError:
                    raise BackfillError("Invalid EIA JSON") from None
                return decode(payload,region,start,end)
            if code not in (500,502,503,504):
                raise BackfillError("EIA HTTP " + str(code))
            error = "EIA HTTP " + str(code)
        except requests.RequestException:
            error = "EIA network failure"
        if attempt < 2:
            # Bounded pause; rate limits or repeated server errors remain visible.
            time.sleep((2,5)[attempt])
    raise BackfillError(error)


def fill(data, region, values, retrieved):
    """Only insert missing periods with revision=1. Never modify old records or snapshots."""
    if region not in REGIONS:
        raise BackfillError("Unknown region")
    by_path = defaultdict(list)
    from .market_history import stamp
    now = stamp(retrieved)
    for p,v in values.items():
        if hour(p) > now:
            raise BackfillError("Future publisher hour")
        by_path[Path(data)/"eia_history"/region/(p[:7]+".csv")].append(
            dict(region=region,period=p,demand_mwh=demand(v),
                 retrieved_at_utc=now.isoformat(),revision=1))
    pending = {}
    added = 0
    for path, rows in by_path.items():
        prior = partition(path,region)
        known = {r["period"] for r in prior}
        new = [r for r in rows if r["period"] not in known]
        if new:
            pending[path] = prior+new
            added += len(new)
    for path, rows in pending.items():
        write_partition(path,rows)
    return added


def atomic_json(path, payload):
    path = Path(path)
    fd,tmp = tempfile.mkstemp(dir=path.parent,suffix=".tmp")
    try:
        with os.fdopen(fd,"w",encoding="utf8") as f:
            json.dump(payload,f,indent=2,allow_nan=False)
            f.write("\n")
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def run(data, days, key, retrieve=request, clock=utcnow):
    if days not in DAYS:
        raise BackfillError("Only 30, 90 or 365 days allowed")
    if not key or not key.strip():
        raise BackfillError("EIA_API_KEY is not configured")
    data = Path(data)
    history = read_history(data)
    if any(not history[r] for r in REGIONS):
        raise BackfillError("Run the current Market Scanner successfully before backfill")
    # Common end across all seven region archives. Do not request future data.
    end = min(hour(history[r][-1]["period"]) for r in REGIONS)
    start = end-HOUR*(days*24-1)
    requested = labels(start,end)
    state = {"source":"EIA-930", "requested_days":days, "start_utc":label(start),
             "end_utc":label(end), "started_at":clock(), "regions":{}}
    abort_reason = None
    for region in REGIONS:
        known = {r["period"] for r in history[region]}
        before = len(known & requested)
        added = calls = 0
        errors = []
        for a,b in chunks(start,end):
            missing = labels(a,b)-known
            if not missing:
                continue
            if abort_reason:
                errors.append(abort_reason)
                break
            calls += 1
            try:
                values = retrieve(region,a,b,key)
                # Defense in depth: only insert hours actually requested and absent.
                selected = {p:v for p,v in values.items() if p in missing}
                added += fill(data,region,selected,clock())
                known.update(selected)
            except BackfillError as exc:
                # Only module-authored sanitized exceptions are caught.
                msg = str(exc)
                errors.append(label(a)+" to "+label(b)+": "+msg)
                if msg in ("EIA HTTP 401","EIA HTTP 403","EIA HTTP 429"):
                    abort_reason = "Remaining requests stopped: "+msg
                    break
            time.sleep(1)
        observed = len(known & requested)
        left = len(requested)-observed
        status = "Success" if not errors and not left else "Incomplete"
        state["regions"][region] = {"status":status,"before_hours":before,
            "added_hours":added,"observed_hours":observed,"expected_hours":len(requested),
            "missing_hours":left,"requests":calls,"errors":errors}
        print(f"{region}: {status}; {added} new, {observed}/{len(requested)} observed, {left} missing; {calls} bounded requests")
    state["finished_at"] = clock()
    state["status"] = "Success" if all(v["status"]=="Success" for v in state["regions"].values()) else "Incomplete"
    atomic_json(data/STATUS,state)
    return state


def verify(data=DATA):
    obj = json.loads((Path(data)/STATUS).read_text(encoding="utf8"))
    wanted = labels(hour(obj["start_utc"]),hour(obj["end_utc"]))
    if obj["requested_days"] not in DAYS or len(wanted)!=24*obj["requested_days"]:
        raise BackfillError("Invalid backfill status window")
    history = read_history(data)
    ok = True
    for region in REGIONS:
        n = len({r["period"] for r in history[region]} & wanted)
        r = obj["regions"][region]
        passed = n == len(wanted) and n == r["observed_hours"] and not r["errors"]
        print(f"{region}: {'Success' if passed else 'Incomplete'}; {n}/{len(wanted)} verified archived hours")
        ok &= passed
    return ok


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("run","check"))
    parser.add_argument("--days",type=int,choices=DAYS,default=365)
    args=parser.parse_args()
    try:
        if args.action=="run":
            report=run(DATA,args.days,os.getenv("EIA_API_KEY",""))
            print("Backfill result:",report["status"],"(verify after publishing)")
        else:
            raise SystemExit(0 if verify() else 1)
    except BackfillError as exc:
        print("Backfill stopped:",exc)
        raise SystemExit(1) from None
    except Exception:
        # Never expose a raw request URL or response payload.
        print("Backfill stopped: archive validation, configuration or unexpected runtime error")
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
