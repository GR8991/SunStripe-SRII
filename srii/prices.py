"""Hourly MISO-compatible price screening. Offline import; no web calls."""
import csv
import hashlib
import io
import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from .seasonal import percentile

UTC = timezone.utc
EST = timezone(timedelta(hours=-5))
HOUR = timedelta(hours=1)
MARKETS = ("DA_EX_POST", "RT_FINAL", "DA_EX_ANTE", "RT_PRELIMINARY")
COMPONENTS = ("mec_usd_mwh", "mcc_usd_mwh", "mlc_usd_mwh")
REQUIRED = ("period_utc","node","market","lmp_usd_mwh")
FIELDS = REQUIRED + COMPONENTS
MAX_BYTES = 10_000_000
MAX_ROWS = 100_000
MAX_HOURS = 366 * 24
ROUND_TOL = 0.031  # USD/MWh; accommodates independently rounded cents, internal QA only.


def csv_records(raw):
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_BYTES:
        raise ValueError("CSV must be nonempty and no larger than 10 MB.")
    try:
        return csv.reader(io.StringIO(raw.decode("utf-8-sig"),newline=""),strict=True)
    except UnicodeError:
        raise ValueError("CSV must be UTF-8 text.") from None


def utc_hour(value):
    try:
        t=datetime.fromisoformat(value.strip().replace("Z","+00:00"))
    except (ValueError,AttributeError):
        raise ValueError("Expected explicit UTC ISO hour-ending timestamp.") from None
    if t.utcoffset()!=timedelta(0) or t.minute or t.second or t.microsecond or "T" not in value:
        raise ValueError("Expected explicit UTC ISO hour-ending timestamp.")
    return t.astimezone(UTC)


def label(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:00:00Z")


def node_id(value):
    value=value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_.:-]{0,79}",value):
        raise ValueError("Node must be an explicit 1–80 character identifier.")
    return value


def number(value, optional=False):
    if optional and (value is None or not str(value).strip()):
        return None
    try:
        n=float(value)
    except (TypeError,ValueError):
        raise ValueError("Invalid numerical price value.") from None
    if not math.isfinite(n) or abs(n)>1_000_000:
        raise ValueError("Nonfinite or out-of-range numerical price.")
    return n


def make_row(t,node,market,lmp,components,digest,kind):
    if market not in MARKETS:
        raise ValueError("Market series not supported. Select hourly DA or hourly RT explicitly.")
    row={"period_utc":label(t),"node":node_id(node),"market":market,
         "lmp_usd_mwh":number(lmp)}
    row.update({k:number(components.get(k),True) for k in COMPONENTS})
    if all(row[k] is not None for k in COMPONENTS):
        if abs(row["lmp_usd_mwh"]-math.fsum(row[k] for k in COMPONENTS))>ROUND_TOL:
            raise ValueError("Reported MEC + MCC + MLC does not reconcile to LMP (internal tolerance $0.031/MWh).")
    row.update(source_sha256=digest,source_format=kind)
    return row


def merge(*groups):
    entries={}
    for group in groups:
        for row in group:
            key=(row["node"],row["market"],row["period_utc"])
            if key in entries:
                # Exact duplicate observations allowed; no silent revision or component substitution.
                if any(entries[key][f]!=row[f] for f in FIELDS):
                    raise ValueError("Conflicting duplicate node/market/hour. Resolve source revisions first.")
                continue
            entries[key]=row
            if len(entries)>MAX_ROWS:
                raise ValueError("Maximum 100,000 unique uploaded observations.")
    return sorted(entries.values(),key=lambda r:(r["node"],r["market"],r["period_utc"]))


def parse_normalized(raw):
    reader=csv_records(raw)
    digest=hashlib.sha256(raw).hexdigest()
    try:
        header=[x.strip().lower() for x in next(reader)]
        if len(header)!=len(set(header)) or not set(REQUIRED)<=set(header):
            raise ValueError("Required columns: "+", ".join(REQUIRED))
        if set(header)-set(FIELDS)-{"source_sha256","source_format"}:
            raise ValueError("Unexpected CSV columns; use the documented normalized format.")
        out=[]
        for i,values in enumerate(reader,1):
            if i>MAX_ROWS:
                raise ValueError("Maximum 100,000 CSV rows.")
            if not any(v.strip() for v in values):
                continue
            if len(values)!=len(header):
                raise ValueError("Ragged normalized CSV row.")
            r=dict(zip(header,values))
            out.append(make_row(utc_hour(r["period_utc"]),r["node"],r["market"].strip().upper(),
                                r["lmp_usd_mwh"],r,digest,"normalized CSV (user supplied)"))
    except (StopIteration,csv.Error):
        raise ValueError("Empty or invalid normalized CSV.") from None
    if not out:
        raise ValueError("No valid price observations.")
    return merge(out)


def parse_daily_wide(raw, market_day, market, node, fixed_est_confirmed):
    """Recognized daily wide Node/Type/Value, HE1..HE24 format; one exact node.
    Date, market series, units and fixed EST convention must be confirmed externally.
    """
    if not fixed_est_confirmed or not isinstance(market_day,date) or isinstance(market_day,datetime):
        raise ValueError("Explicit market date and fixed EST hour-ending convention required.")
    node=node_id(node)
    if market not in MARKETS:
        raise ValueError("Unsupported market series.")
    reader=csv_records(raw)
    digest=hashlib.sha256(raw).hexdigest()
    header=None
    try:
        for i,values in enumerate(reader):
            if i>=30:
                break
            names=[re.sub(r"\s+","",v.strip().upper()) for v in values]
            if {"NODE","TYPE","VALUE"}<=set(names):
                if len(names)!=len(set(names)) or not {f"HE{j}" for j in range(1,25)}<=set(names):
                    raise ValueError("Daily report must contain unique HE1–HE24 columns.")
                if any(re.fullmatch(r"HE\d+",x) and x not in {f"HE{j}" for j in range(1,25)} for x in names):
                    raise ValueError("Unexpected HE column; do not assume a daylight-saving convention.")
                header=names
                break
        if header is None:
            raise ValueError("Unsupported wide report. Use normalized CSV or recognized Node/Type/Value format.")
        values_by_component={}
        relevant={"LMP":"lmp_usd_mwh","MEC":COMPONENTS[0],"MCC":COMPONENTS[1],"MLC":COMPONENTS[2]}
        for i,values in enumerate(reader,1):
            if i>MAX_ROWS:
                raise ValueError("Maximum 100,000 daily file rows.")
            if not any(v.strip() for v in values): continue
            # Ignore report footers and rows for different nodes, never infer missing data.
            if len(values)<=header.index("NODE") or values[header.index("NODE")].strip().upper()!=node:
                continue
            if len(values)!=len(header):
                raise ValueError("Ragged row for selected node.")
            r=dict(zip(header,values))
            k=relevant.get(r["VALUE"].strip().upper())
            if k is None:
                continue
            vals=[number(r[f"HE{j}"],True) for j in range(1,25)]
            if k in values_by_component and values_by_component[k]!=vals:
                raise ValueError("Conflicting component rows for selected node.")
            values_by_component[k]=vals
    except csv.Error:
        raise ValueError("Invalid daily CSV.") from None
    if "lmp_usd_mwh" not in values_by_component:
        raise ValueError("No LMP row for the selected node.")
    base=datetime.combine(market_day,datetime.min.time(),tzinfo=EST)
    rows=[]
    for i,lmp in enumerate(values_by_component["lmp_usd_mwh"]):
        if lmp is None:
            continue
        comps={k:values_by_component[k][i] if k in values_by_component else None for k in COMPONENTS}
        rows.append(make_row(base+(i+1)*HOUR,node,market,lmp,comps,digest,"daily wide CSV (declared EST)"))
    if not rows:
        raise ValueError("No observed LMP values.")
    return rows


def select(rows,node,market):
    return sorted([r for r in rows if r["node"]==node and r["market"]==market],key=lambda r:r["period_utc"])


def coverage(rows,start=None,end=None):
    if not rows:
        expected=int((end-start)/HOUR)+1 if start is not None and end is not None else 0
        return {"observed_hours":0,"expected_hours":expected,"missing_hours":expected,
                "coverage_pct":0.0 if expected else None}
    times=[utc_hour(r["period_utc"]) for r in rows]
    a=start or min(times)
    b=end or max(times)
    if b<a or len(set(times))!=len(times) or min(times)<a or max(times)>b:
        raise ValueError("Invalid analytical window or duplicate hours.")
    expected=int((b-a)/HOUR)+1
    return dict(observed_hours=len(times),expected_hours=expected,missing_hours=expected-len(times),
                coverage_pct=100*len(times)/expected)


def price_summary(rows,start=None,end=None):
    cov=coverage(rows,start,end)
    vals=[r["lmp_usd_mwh"] for r in rows]
    if not vals:
        return {**cov,"mean_usd_mwh":None}
    p5=percentile(vals,.05); p95=percentile(vals,.95)
    return {**cov,"mean_usd_mwh":math.fsum(vals)/len(vals),"min_usd_mwh":min(vals),
            "max_usd_mwh":max(vals),"median_usd_mwh":percentile(vals,.5),
            "p05_usd_mwh":p5,"p95_usd_mwh":p95,"p95_p05_spread_usd_mwh":p95-p5,
            "negative_hours":sum(v<0 for v in vals),"negative_pct":100*sum(v<0 for v in vals)/len(vals)}


def component_summary(rows,threshold):
    threshold=number(threshold)
    if threshold<0: raise ValueError("Absolute MCC threshold must be nonnegative.")
    out=[]
    for key in COMPONENTS:
        vals=[r[key] for r in rows if r[key] is not None]
        out.append({"component":key,"observed_hours":len(vals),"missing_hours":len(rows)-len(vals),
                    "mean_usd_mwh":math.fsum(vals)/len(vals) if vals else None,
                    "mean_absolute_usd_mwh":math.fsum(abs(v) for v in vals)/len(vals) if vals else None,
                    "min_usd_mwh":min(vals,default=None),"max_usd_mwh":max(vals,default=None),
                    "hours_abs_mcc_ge_threshold":sum(abs(v)>=threshold for v in vals) if key==COMPONENTS[1] and vals else None})
    return out


def monthly(rows):
    if not rows: return []
    first=min(utc_hour(r["period_utc"]) for r in rows)
    last=max(utc_hour(r["period_utc"]) for r in rows)
    if (last-first)/HOUR>=MAX_HOURS:
        raise ValueError("Monthly analysis supports at most 366 consecutive calendar days per series.")
    grouped=defaultdict(list)
    expected=defaultdict(list)
    for i in range(int((last-first)/HOUR)+1):
        t=first+i*HOUR
        expected[(t-HOUR).strftime("%Y-%m")].append(t)
    for r in rows:
        grouped[(utc_hour(r["period_utc"])-HOUR).strftime("%Y-%m")].append(r)
    return [{"utc_interval_start_month":m,**price_summary(grouped[m],hours[0],hours[-1])}
            for m,hours in sorted(expected.items())]


def compare_da_rt(rows,node):
    da={r["period_utc"]:r["lmp_usd_mwh"] for r in select(rows,node,"DA_EX_POST")}
    rt={r["period_utc"]:r["lmp_usd_mwh"] for r in select(rows,node,"RT_FINAL")}
    return [{"period_utc":t,"da_ex_post_usd_mwh":da[t],"rt_final_usd_mwh":rt[t],
             "rt_minus_da_usd_mwh":rt[t]-da[t]} for t in sorted(da.keys()&rt.keys())]


def synthetic_csv():
    """Deliberately artificial test series; node name is not an actual MISO pnode."""
    buf=io.StringIO()
    w=csv.DictWriter(buf,fieldnames=FIELDS,lineterminator="\n")
    w.writeheader()
    start=datetime(2025,1,1,1,tzinfo=UTC)
    for market,adder in (("DA_EX_POST",0),("RT_FINAL",3)):
        for i in range(7*24):
            t=start+i*HOUR
            h=(t-HOUR).hour
            mec=10 if h<6 else (70 if 16<=h<21 else 32)
            mcc=-18 if h<3 else (12 if 17<=h<20 else 2)
            mlc=1+adder
            w.writerow(dict(period_utc=label(t),node="SYNTHETIC_TEST_NODE",market=market,
                            lmp_usd_mwh=mec+mcc+mlc,mec_usd_mwh=mec,
                            mcc_usd_mwh=mcc,mlc_usd_mwh=mlc))
    return buf.getvalue().encode("utf-8")
