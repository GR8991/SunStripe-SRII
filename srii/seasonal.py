"""Observed-only UTC calendar and seasonal demand analytics (no external services)."""
from collections import defaultdict
from math import fsum
from .market_history import HOUR, hour, demand

SEASONS = ("Winter (DJF)", "Spring (MAM)", "Summer (JJA)", "Autumn (SON)")


def season(month):
    return SEASONS[(month % 12)//3]


def percentile(values, p):
    if not values:
        return None
    if not 0 <= p <= 1:
        raise ValueError("Percentile outside 0..1")
    vals = sorted(values)
    index = (len(vals)-1)*p
    low = int(index)
    high = min(low+1,len(vals)-1)
    return vals[low]+(vals[high]-vals[low])*(index-low)


def summarize(values, expected):
    if expected < len(values) or expected <= 0:
        raise ValueError("Invalid coverage denominator")
    avg = fsum(values)/len(values) if values else None
    peak = max(values,default=None)
    return {
        "Expected hours": expected, "Observed hours":len(values),
        "Missing hours":expected-len(values), "Coverage %":100*len(values)/expected,
        "Mean MW":avg,"Peak MW":peak,"P95 MW":percentile(values,.95),
        "Minimum MW":min(values,default=None),
        "Observed MWh":fsum(values) if values else None,
        "Load factor %":100*avg/peak if peak else None,
    }


def calendar_groups(rows, start, end, mode="month"):
    """Window-clipped UTC intervals grouped by interval START, not hour-ending date."""
    if end < start or (end-start)/HOUR > 366*24 or mode not in ("month","season","hour","day"):
        raise ValueError("Invalid analytics window")
    def key(t):
        t=t-HOUR
        if mode=="month": return t.strftime("%Y-%m")
        if mode=="day": return t.strftime("%Y-%m-%d")
        if mode=="hour": return t.strftime("%H:00")
        # Combine December/January/February under the January year.
        year=t.year+(1 if t.month==12 else 0)
        return f"{year} {season(t.month)}"
    expected=defaultdict(int)
    observed=defaultdict(list)
    for i in range(int((end-start)/HOUR)+1):
        expected[key(start+HOUR*i)]+=1
    seen=set()
    for row in rows:
        t=hour(row["period"])
        if start<=t<=end:
            if t in seen:
                raise ValueError("Duplicate hour in analytics")
            seen.add(t)
            observed[key(t)].append(demand(row["demand_mwh"]))
    # Winter first within each season-year, then spring/summer/autumn.
    order=(lambda k:(k[:4],SEASONS.index(k[5:]))) if mode=="season" else (lambda k:k)
    return [{"Period":k,**summarize(observed[k],expected[k])} for k in sorted(expected,key=order)]
