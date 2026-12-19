"""Operational archive QA; a warning is not engineering readiness or data imputation."""
import argparse
import os
from pathlib import Path
from .grid_data import DATA, REGIONS, CORE, DAYS, hours, coverage, read_status, read_window, hour
from .market_history import stamp

# Provisional collection-availability threshold, not a regulatory/engineering requirement.
MIN_COVERAGE_PCT = 98


def missing_rows(rows, periods, region):
    """Explicit missing core keys only; no synthesized observations."""
    for p in periods:
        for s in CORE:
            if (p,s) not in rows:
                yield {"region":region,"period":p,"missing_series":s}


def valid_counts(obj, n):
    return (isinstance(obj,dict) and set(obj)==set(CORE) and
            all(type(x) is int and 0<=x<=n for x in obj.values()))


def longest_missing(rows, periods, series):
    longest=run=0
    for p in periods:
        run=run+1 if (p,series) not in rows else 0
        longest=max(longest,run)
    return longest


def evaluate_region(rows, periods, item):
    """Verify actual archive counts, last-fetch receipt, errors, and matched coverage."""
    n=len(periods)
    if not n:
        raise ValueError("Empty verification window")
    counts=coverage(rows,periods)
    matched=sum(all((p,s) in rows for s in CORE) for p in periods)
    fetched=item.get("fetched_core_hours")
    errors=item.get("errors")
    issues=[]
    if not isinstance(errors,list) or any(not isinstance(x,str) for x in errors):
        issues.append("Invalid ingestion error metadata")
    elif errors:
        issues.append("Ingestion reported request or validation errors")
    if not valid_counts(item.get("archived_core_hours"),n) or counts!=item.get("archived_core_hours"):
        issues.append("Actual archive does not match ingestion receipt")
    if not valid_counts(fetched,n):
        issues.append("Invalid fetched-series counts")
    elif any(fetched[s]>counts[s] for s in CORE):
        issues.append("Fetched records exceed verified archive")
    if valid_counts(fetched,n) and isinstance(errors,list):
        intended="Success" if not errors and all(v==n for v in fetched.values()) else "Incomplete"
        if item.get("status")!=intended:
            issues.append("Inconsistent ingestion status")
    # Compare integers to avoid floating-point threshold rounding.
    if any(100*v<MIN_COVERAGE_PCT*n for v in counts.values()):
        issues.append("One or more archived series below operational threshold")
    if valid_counts(fetched,n) and any(100*v<MIN_COVERAGE_PCT*n for v in fetched.values()):
        issues.append("One or more freshly fetched series below operational threshold")
    if 100*matched<MIN_COVERAGE_PCT*n:
        issues.append("Matched core-hour coverage below operational threshold")
    incomplete=matched<n or not valid_counts(fetched,n) or any(v<n for v in fetched.values())
    return {
        "status":"FAILED" if issues else "WARNING" if incomplete else "PASS",
        "expected_hours":n,"archived_core_hours":counts,
        "fetched_core_hours":fetched if valid_counts(fetched,n) else None,
        "archived_missing_observations":len(CORE)*n-sum(counts.values()),
        "matched_hours":matched,"matched_coverage_pct":100*matched/n,
        "lowest_series_coverage_pct":100*min(counts.values())/n,
        "longest_missing_hours":{s:longest_missing(rows,periods,s) for s in CORE},
        "issues":issues,
    }


def evaluate(data=DATA):
    status=read_status(data)
    if not isinstance(status,dict) or not status:
        raise ValueError("Grid status unavailable")
    periods=hours(status["first"],status["last"])
    if type(status["requested_hours"]) is not int or status["requested_hours"]!=len(periods) or len(periods) not in [24*d for d in DAYS]:
        raise ValueError("Invalid ingestion window")
    if stamp(status["checked_at_utc"])<hour(status["last"]):
        raise ValueError("Invalid ingestion timestamp")
    if not isinstance(status["regions"],dict) or set(status["regions"])!=set(REGIONS):
        raise ValueError("Missing or unexpected regions in ingestion receipt")
    results={}
    for r in REGIONS:
        item=status["regions"][r]
        if not isinstance(item,dict):
            raise ValueError("Invalid ingestion metadata")
        results[r]=evaluate_region(read_window(data,r,status["first"],status["last"]),periods,item)
    return {"first":status["first"],"last":status["last"],"checked_at_utc":status["checked_at_utc"],
            "minimum_operational_coverage_pct":MIN_COVERAGE_PCT,"regions":results}


def verdict(result):
    states={v["status"] for v in result["regions"].values()}
    return "FAILED" if "FAILED" in states else "WARNING" if "WARNING" in states else "PASS"


def render_summary(result):
    final=verdict(result)
    lines=[f"## SRII Grid operational QA — {final}",
           f"Archive window: {result['first']} to {result['last']} (UTC hour ending).",
           f"Ingestion receipt: {result['checked_at_utc']}.",
           f"Operational minimum: {MIN_COVERAGE_PCT}% per series (archive and fetched) and matched core hours. Not engineering acceptance.",
           "| Region | Status | Missing archived observations | Matched hours | Worst archived series coverage | Longest missing run (h) |",
           "|---|---|---:|---:|---:|---:|"]
    for r,v in result["regions"].items():
        lines.append(f"| {r} | {v['status']} | {v['archived_missing_observations']} | {v['matched_hours']}/{v['expected_hours']} | {v['lowest_series_coverage_pct']:.4f}% | {max(v['longest_missing_hours'].values())} |")
    lines+=["", "Missing observations remain missing. Strict 100% completeness check remains available; no engineering approval implied."]
    return "\n".join(lines)+"\n"


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--strict",action="store_true",help="Require 100% completeness in addition to operational QA")
    args=p.parse_args(argv)
    try:
        report=evaluate()
        for r,v in report["regions"].items():
            print(f"{r}: {v['status']}; archived {v['archived_core_hours']}; fetched {v['fetched_core_hours']}; "
                  f"matched {v['matched_hours']}/{v['expected_hours']}; "
                  f"longest missing by series {v['longest_missing_hours']}")
            for issue in v["issues"]:
                print(f"  {issue}")
            if v["status"]=="WARNING":
                print(f"::warning::{r}: archive contains incomplete observations or incomplete latest retrieval; not imputed")
        state=verdict(report)
        print("Operational QA:",state)
        path=os.environ.get("GITHUB_STEP_SUMMARY")
        if path:
            with Path(path).open("a",encoding="utf8") as out:
                out.write(render_summary(report))
        return 1 if state=="FAILED" or (args.strict and state!="PASS") else 0
    except Exception:
        print("::error::Grid operational QA could not validate the archive or ingestion receipt. No credentials printed.")
        return 1


if __name__=="__main__":
    raise SystemExit(main())
