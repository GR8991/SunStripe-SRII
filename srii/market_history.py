"""Versioned EIA-930 public hourly demand archive and deterministic analytics."""
import argparse
import csv
import json
import math
import os
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
REGIONS = ("MISO", "ERCO", "PJM", "SWPP", "CISO", "NYIS", "ISNE")
FIELDS = ("region", "period", "demand_mwh", "retrieved_at_utc", "revision")
HOUR = timedelta(hours=1)


def hour(value):
    t = datetime.strptime(value, "%Y-%m-%dT%H")
    if t.strftime("%Y-%m-%dT%H") != value:
        raise ValueError("Expected canonical UTC hour label")
    return t.replace(tzinfo=timezone.utc)


def stamp(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("Retrieval timestamp must be timezone aware")
    return t.astimezone(timezone.utc)


def demand(value):
    n = float(value)
    if not math.isfinite(n) or n < 0:
        raise ValueError("Invalid demand")
    return n


def snapshot(data=DATA):
    path = Path(data) / "market.json"
    obj = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
    if not isinstance(obj, dict) or set(obj) - set(REGIONS):
        raise ValueError("Invalid EIA snapshot region registry")
    return obj


def validated(region, entry):
    rows = entry.get("rows", [])
    if not rows:
        return {}
    if entry.get("status") not in ("Success", "Error"):
        raise ValueError("Unverified snapshot status")
    retrieved = stamp(entry.get("last_success") or
                      (entry.get("checked_at") if entry["status"] == "Success" else None))
    results = {}
    for row in rows:
        if row["region"] != region or row["unit"] != "MWh per hour":
            raise ValueError("Unexpected region or demand unit")
        period = row["period"]
        if hour(period) > retrieved:
            raise ValueError("Publisher hour later than retrieval")
        n = demand(row["demand_mwh"])
        if period in results and results[period]["demand_mwh"] != n:
            raise ValueError("Conflicting snapshot duplicate")
        results[period] = dict(region=region, period=period, demand_mwh=n,
                               retrieved_at_utc=retrieved.isoformat(), revision=1)
    return results


def partition(path, region):
    if not path.exists():
        return []
    rows = []
    revisions = {}
    with path.open(encoding="utf8", newline="") as source:
        reader = csv.DictReader(source)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise ValueError("Invalid archive schema: " + path.name)
        for row in reader:
            if None in row or row["region"] != region or row["period"][:7] != path.stem:
                raise ValueError("Invalid archive partition")
            h = hour(row["period"])
            retrieved = stamp(row["retrieved_at_utc"])
            if h > retrieved:
                raise ValueError("Invalid archive chronology")
            row["demand_mwh"] = demand(row["demand_mwh"])
            row["revision"] = int(row["revision"])
            prev = revisions.get(row["period"])
            if row["revision"] != (prev["revision"] + 1 if prev else 1):
                raise ValueError("Invalid revision sequence")
            if prev and (retrieved <= stamp(prev["retrieved_at_utc"]) or
                         row["demand_mwh"] == prev["demand_mwh"]):
                raise ValueError("Invalid archive revision")
            revisions[row["period"]] = row
            rows.append(row)
    return rows


def write_partition(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf8", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(sorted(rows, key=lambda r: (r["period"], r["revision"])))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def archive(data=DATA):
    """Validate all affected partitions before writing; preserve old revisions."""
    data = Path(data)
    proposed = defaultdict(list)
    for region, entry in snapshot(data).items():
        for row in validated(region, entry).values():
            proposed[data / "eia_history" / region / (row["period"][:7] + ".csv")].append(row)
    pending = {}
    added = 0
    for path, incoming in proposed.items():
        old = partition(path, path.parent.name)
        latest = {r["period"]: r for r in old}
        new_rows = []
        for row in incoming:
            prev = latest.get(row["period"])
            if prev:
                t = stamp(row["retrieved_at_utc"])
                p = stamp(prev["retrieved_at_utc"])
                if t < p:
                    continue
                if row["demand_mwh"] == prev["demand_mwh"]:
                    continue
                if t == p:
                    raise ValueError("Conflicting values at same retrieval time")
                row["revision"] = prev["revision"] + 1
            new_rows.append(row)
        if new_rows:
            pending[path] = old + new_rows
            added += len(new_rows)
    for path, rows in pending.items():
        write_partition(path, rows)
    return added


def read_history(data=DATA):
    """Latest known value per UTC hour; no gap filling or interpolation."""
    results = {}
    for region in REGIONS:
        rows = {}
        for path in sorted((Path(data) / "eia_history" / region).glob("*.csv")):
            for row in partition(path, region):
                rows[row["period"]] = row
        results[region] = sorted(rows.values(), key=lambda r: r["period"])
    return results


def window(rows, end, days):
    start = end - HOUR * (24 * days - 1)
    return [r for r in rows if start <= hour(r["period"]) <= end]


def metrics(rows, end, days):
    """Observed-only metrics; ramps only between adjacent publisher hours."""
    selected = window(rows, end, days)
    ordered = sorted(selected, key=lambda r: r["period"])
    values = [r["demand_mwh"] for r in ordered]
    ramps = [b["demand_mwh"] - a["demand_mwh"]
             for a, b in zip(ordered, ordered[1:])
             if hour(b["period"]) - hour(a["period"]) == HOUR]
    expected = days * 24
    total = math.fsum(values)
    peak = max(values, default=None)
    average = total / len(values) if values else None
    return {
        "Observed hours": len(values), "Expected hours": expected,
        "Missing hours": expected - len(values), "Coverage %": 100 * len(values) / expected,
        "Mean MW": average, "Peak MW": peak, "Minimum MW": min(values, default=None),
        "Observed MWh": total if values else None,
        "Load factor %": 100 * average / peak if peak else None,
        "Max increase MW/h": max([0.0] + ramps) if ramps else None,
        "Max decrease MW/h": max([0.0] + [-r for r in ramps]) if ramps else None,
    }


def weekly_growth(rows, end):
    """Compare two adjacent complete seven-day windows; otherwise unknown."""
    current = metrics(rows, end, 7)
    previous = metrics(rows, end - timedelta(days=7), 7)
    if current["Missing hours"] or previous["Missing hours"] or not previous["Mean MW"]:
        return None
    return 100 * (current["Mean MW"] / previous["Mean MW"] - 1)


def check(data=DATA):
    state = snapshot(data)
    history = read_history(data)
    ok = True
    for region in REGIONS:
        entry = state.get(region, {})
        rows = validated(region, entry)
        if entry.get("status") != "Success" or not rows:
            print(f"{region}: ingestion unsuccessful or empty")
            ok = False
            continue
        archived = {r["period"]: r for r in history[region]}
        matches = all(p in archived and archived[p]["demand_mwh"] == row["demand_mwh"]
                      for p, row in rows.items())
        end = hour(max(rows))
        missing = 168 - len(window(list(rows.values()), end, 7))
        print(f"{region}: {'Success' if matches else 'Archive mismatch'}; "
              f"{len(rows)} snapshot / {len(archived)} archived hours; {missing} missing in latest 7 days")
        ok &= matches
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("archive", "check"))
    args = parser.parse_args()
    if args.action == "archive":
        print(f"Archive: {archive()} new observations/revisions")
    else:
        raise SystemExit(0 if check() else 1)


if __name__ == "__main__":
    main()
