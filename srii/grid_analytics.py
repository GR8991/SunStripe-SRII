"""Hourly reported-grid metrics; no capacity, curtailment or dispatch inference."""
import math
from statistics import mean
from .grid_data import CORE, hours, numeric

FUEL_NAMES = {"SUN":"Solar","WND":"Wind","NG":"Natural gas","COL":"Coal","NUC":"Nuclear",
              "WAT":"Hydro","OIL":"Petroleum","OTH":"Other","BAT":"Battery storage",
              "SNB":"Solar with integrated storage","GEO":"Geothermal","BIO":"Biomass"}


def analyze(observations, first, last):
    """Missing observations remain None. Ramps compare adjacent complete hours."""
    periods=hours(first,last)
    fuels=sorted({s for p,s in observations if first<=p<=last and s.startswith("F:")})
    all_series=list(CORE[:3])+sorted(set(fuels)|set(CORE[3:]))
    def get(p,s):
        row=observations.get((p,s))
        return None if row is None else numeric(row["value_mwh"],s)
    rows=[]
    previous=None
    for p in periods:
        d,g,t,w,s=(get(p,k) for k in ("D","NG","TI","F:WND","F:SUN"))
        net=d-w-s if None not in (d,w,s) else None
        ramp=net-previous if net is not None and previous is not None else None
        residual=g-t-d if None not in (d,g,t) else None
        row=dict(period=p,demand_mw=d,net_generation_mw=g,net_interchange_mw=t,
                 wind_mw=w,solar_mw=s,wind_solar_adjusted_demand_mw=net,
                 adjusted_demand_ramp_mw_per_hour=ramp,balance_residual_mw=residual)
        row.update({k:get(p,k) for k in all_series if k.startswith("F:")})
        rows.append(row)
        previous=net
    cov=[]
    for k in all_series:
        vals=[get(p,k) for p in periods]
        valid=[v for v in vals if v is not None]
        cov.append(dict(series=k,label=FUEL_NAMES.get(k[2:],k[2:]) if k.startswith("F:") else
                        {"D":"Demand","NG":"Net generation","TI":"Total interchange"}[k],
                        observed_hours=len(valid),missing_hours=len(periods)-len(valid),
                        coverage_pct=100*len(valid)/len(periods),
                        observed_signed_mwh=sum(valid) if valid else None))
    net=[r["wind_solar_adjusted_demand_mw"] for r in rows if r["wind_solar_adjusted_demand_mw"] is not None]
    ramps=[r["adjusted_demand_ramp_mw_per_hour"] for r in rows if r["adjusted_demand_ramp_mw_per_hour"] is not None]
    residuals=[abs(r["balance_residual_mw"]) for r in rows if r["balance_residual_mw"] is not None]
    interchange=[r["net_interchange_mw"] for r in rows if r["net_interchange_mw"] is not None]
    share_rows=[r for r in rows if None not in (r["net_generation_mw"],r["wind_mw"],r["solar_mw"]) and r["net_generation_mw"]>0]
    denominator=sum(r["net_generation_mw"] for r in share_rows)
    core_hours=sum(all(get(p,s) is not None for s in CORE) for p in periods)
    summary=dict(expected_hours=len(periods),core_complete_hours=core_hours,
                 core_coverage_pct=100*core_hours/len(periods),
                 adjusted_demand_hours=len(net),
                 adjusted_demand_peak_mw=max(net) if net else None,
                 adjusted_demand_min_mw=min(net) if net else None,
                 adjacent_ramp_pairs=len(ramps),
                 max_up_ramp_mw_per_hour=max(0,max(ramps)) if ramps else None,
                 max_down_ramp_mw_per_hour=max(0,-min(ramps)) if ramps else None,
                 share_matched_hours=len(share_rows),
                 reported_wind_solar_share_pct=100*sum(r["wind_mw"]+r["solar_mw"] for r in share_rows)/denominator if denominator>0 else None,
                 interchange_hours=len(interchange),
                 observed_net_import_mwh=sum(max(-v,0) for v in interchange) if interchange else None,
                 observed_net_export_mwh=sum(max(v,0) for v in interchange) if interchange else None,
                 residual_matched_hours=len(residuals),
                 mean_absolute_balance_residual_mw=mean(residuals) if residuals else None,
                 max_absolute_balance_residual_mw=max(residuals) if residuals else None)
    return summary,cov,rows


def demo(region_index=0):
    """Fixed artificial week. Never written to archive."""
    first,last="2025-01-01T01","2025-01-08T00"
    out={}
    scale=1+region_index*.2
    for i,p in enumerate(hours(first,last)):
        h=i%24
        d=scale*(60_000+8_000*math.sin((h-7)*math.pi/12))
        sun=scale*max(0,12_000*math.sin((h-6)*math.pi/12))
        wind=scale*(10_000+3_000*math.cos(i*math.pi/20))
        ti=scale*(1_000*math.sin(i*math.pi/18))
        g=d+ti
        bat=scale*(-500 if 11<=h<=14 else 350 if 18<=h<=21 else 0)
        for s,v in {"D":d,"NG":g,"TI":ti,"F:SUN":sun,"F:WND":wind,"F:BAT":bat,
                    "F:NG":g-sun-wind-bat}.items():
            out[p,s]={"period":p,"series":s,"value_mwh":round(v,4),
                      "retrieved_at_utc":"2025-01-10T00:00:00+00:00","revision":1}
    return first,last,out
