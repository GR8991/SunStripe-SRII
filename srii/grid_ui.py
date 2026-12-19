"""Streamlit grid and renewable intelligence workspace."""
import json
from datetime import timedelta
import pandas as pd
import streamlit as st
from . import __version__
from .grid_data import DATA, DAYS, REGIONS, CORE, hour, label, read_status, read_window
from .grid_analytics import analyze, demo
from .reporting import csv_bytes
from .grid_quality import missing_rows, MIN_COVERAGE_PCT
from .grid_data import hours


def display_value(v,unit=""):
    return "N/A" if v is None else f"{v:,.2f}{unit}"


def table(rows):
    st.dataframe(pd.DataFrame(rows),hide_index=True,width="stretch")


def download(name,rows,synthetic=False):
    prefix="SYNTHETIC_" if synthetic else ""
    output=[dict(source_mode="Synthetic demonstration" if synthetic else "Archived EIA observations",**r) for r in rows]
    st.download_button("Download "+prefix+name,csv_bytes(output),prefix+name+".csv","text/csv",key="grid_"+name)


def show(data=DATA):
    st.header("Grid & renewable intelligence")
    st.caption("EIA-930 balancing-authority observations · UTC hour ending · hourly MWh = mean MW over the hour.")
    st.markdown("[EIA methodology](https://www.eia.gov/electricity/gridmonitor/about) · [EIA Open Data](https://www.eia.gov/opendata/)")
    mode=st.radio("Grid data source",["Archived EIA observations","Synthetic demonstration"],key="grid_source")
    synthetic=mode=="Synthetic demonstration"
    try:
        if synthetic:
            st.warning("SYNTHETIC DEMONSTRATION — fabricated values, not actual grid or market evidence.")
            start,end,_=demo()
            status={}
            days=7
        else:
            status=read_status(data)
            if not status:
                st.info("No grid observations yet. Run SRII Grid Intelligence in GitHub Actions on main using the existing EIA_API_KEY.")
                return
            end=status["last"]
            days=st.selectbox("Common comparison window (days)",list(DAYS),key="grid_days")
            start=label(hour(end)-timedelta(hours=24*days-1))
            st.caption(f"Last ingestion attempt: {status['checked_at_utc']}. Requested window ends 48 hours behind the ingestion clock; publication and revisions can lag further.")
            table([dict(region=r,status=status["regions"].get(r,{}).get("status","Not scanned"),
                        **{s:status["regions"].get(r,{}).get("archived_core_hours",{}).get(s) for s in CORE})
                   for r in REGIONS])
            st.caption(f"Status counts above refer to the last ingestion request, not necessarily the selected comparison window. Operational GitHub QA permits gaps only if each archived and freshly fetched core series and matched core-hour coverage are at least {MIN_COVERAGE_PCT}% and no ingestion or integrity errors occurred. This is not engineering approval.")
            with st.expander("Ingestion diagnostics"):
                st.json(status)
        st.caption(f"Common comparison window (UTC hour ending): {start} to {end}, inclusive.")
        region=st.selectbox("Balancing authority",list(REGIONS),key="grid_region")
        comparison=[]
        selected=None
        records=None
        for i,r in enumerate(REGIONS):
            data_rows=demo(i)[2] if synthetic else read_window(data,r,start,end)
            summary,cov,rows=analyze(data_rows,start,end)
            comparison.append(dict(region=r,**summary))
            if r==region:
                selected=(summary,cov,rows)
                records=data_rows
        st.subheader("Reported grid indicators")
        s,cov,rows=selected
        cols=st.columns(4)
        cols[0].metric("Core coverage",display_value(s["core_coverage_pct"],"%"))
        cols[1].metric("Wind + solar share*",display_value(s["reported_wind_solar_share_pct"],"%"))
        cols[2].metric("Peak adjusted demand",display_value(s["adjusted_demand_peak_mw"]," MW"))
        cols[3].metric("Max upward hourly ramp",display_value(s["max_up_ramp_mw_per_hour"]," MW/h"))
        st.caption(f"*Share uses the {s['share_matched_hours']:,} matched hours with positive reported net generation and observed wind and solar. Adjusted demand = D − WND − SUN. Other renewable categories and solar with integrated storage (SNB) are not subtracted. Negative reported values are retained.")
        if s["core_coverage_pct"]<100:
            st.warning("Incomplete common-window coverage. Missing observations stay blank; comparisons and totals are observed-only, not full-window estimates.")
        st.subheader("Demand, wind and solar")
        preview=pd.DataFrame(rows[-168:]).set_index("period")
        preview.index=pd.to_datetime(preview.index,utc=True)
        st.caption("Latest 168 hours in the selected window. Missing data are not filled.")
        # A point chart makes gaps explicit rather than connecting missing hours.
        demand_plot=preview[["demand_mw","wind_mw","solar_mw","wind_solar_adjusted_demand_mw"]].astype(float)
        if demand_plot.notna().any().any():
            st.scatter_chart(demand_plot)
        else:
            st.info("No matching observations in this preview.")
        st.subheader("Hourly adjusted-demand ramps")
        ramp_plot=preview[["adjusted_demand_ramp_mw_per_hour"]].astype(float)
        if ramp_plot.notna().any().any():
            st.scatter_chart(ramp_plot)
        else:
            st.info("No adjacent complete adjusted-demand pairs in this preview.")
        st.caption("Adjacent hourly averages only; not instantaneous power, plant-level ramp compliance, or a BESS power setpoint.")
        st.subheader("Observed generation by reported fuel")
        table(cov)
        st.caption("Signed observed MWh by series. Differing coverage means totals are not necessarily comparable. BAT and SNB are reported categories, not installed battery MW/MWh or dispatch instructions.")
        download("grid_series_coverage",cov,synthetic)
        st.subheader("Common-window regional comparison")
        table(comparison)
        download("grid_regional_comparison",comparison,synthetic)
        st.caption("Positive total interchange is net outflow; negative is net inflow. Import/export totals are sums of hourly net flow, not gross bilateral transfers. Balance residual = NG − TI − D; nonzero values may reflect reporting differences. No grid capacity, plant curtailment, nodal prices, or compliance conclusions.")
        st.subheader("Hourly observations and audit trail")
        with st.expander("Preview of hourly records"):
            table(rows[-168:])
        download("grid_hourly_analysis",rows,synthetic)
        gaps=list(missing_rows(records,hours(start,end),region))
        if gaps:
            st.caption(f"{len(gaps):,} missing core observations in the selected region and window. No values were fabricated.")
            download("grid_missing_core_observations",gaps,synthetic)
        else:
            st.caption("No missing core observations in the selected region and window.")
        raw=[dict(region=region,**v) for _,v in sorted(records.items())]
        if raw:
            download("grid_source_observations",raw,synthetic)
        st.download_button("Download grid assumptions and QA (JSON)",
                           json.dumps({"version":__version__,"source_mode":mode,"region":region,
                                       "first":start,"last":end,"summary":s,"coverage":cov,
                                       "ingestion":status if not synthetic else None,
                                       "definitions":{"adjusted_demand":"D-WND-SUN","balance_residual":"NG-TI-D",
                                                      "net_interchange":"positive outflow; negative inflow",
                                                      "hour_label":"UTC hour ending","missing":"null; never imputed"}},
                                      indent=2,allow_nan=False),
                           ("SYNTHETIC_" if synthetic else "")+"grid_assumptions_qa.json","application/json",key="grid_qa")
    except (OSError,ValueError,KeyError,TypeError):
        st.error("Grid archive or status could not be validated. Check the latest GitHub workflow; no fabricated fallback was substituted.")
