"""Integrated screening Streamlit workspace; imported only from the UI."""
import pandas as pd
import streamlit as st
from .screening import (MODES,GRID,RENEWABLE,synthetic_profile,parse_profile,
                        evaluate,regional_context,make_pack,LIMITATIONS)
from .market_history import read_history
from .reporting import csv_bytes
from .knowledge import DATA


def _table(rows):
    st.dataframe(pd.DataFrame(rows),hide_index=True,width="stretch")


def show(project,submitted=False):
    st.header("Integrated project screening")
    st.caption("Deterministic scenario comparison · technical screening and evidence pack · no AI or additional API keys.")
    st.warning("Use synthetic or authorized nonsensitive inputs only. Public Streamlit hosting is not approved for confidential customer profiles.")
    if not submitted:
        st.info("Current project is the illustrative benchmark. Use Project assessment to change ratings, limits, SOC, utility and region before screening.")
    st.subheader("Current project assumptions")
    st.write(f"{project.region} · {project.technology} · {project.load_mw:g} MW facility load · "
             f"{project.generation_mw:g} MW coincident generation · {project.poi_kv:g} kV POI")
    a,b,c=st.columns(3)
    a.metric("Configured BESS",f"{project.bess_mw:g} MW / {project.bess_mwh:g} MWh")
    b.metric("Proposed import / export",f"{project.import_limit_mw:g} / {project.export_limit_mw:g} MW")
    c.metric("Assumed ramp target",f"{project.ramp_target:g} MW/min")
    st.caption(f"Nominal DC energy; AC PCS {project.pcs_mva:g} MVA; "
               f"SOC {project.soc_min*100:g}–{project.soc_max*100:g}%, initial {project.soc_initial*100:g}%; "
               f"SOH {project.soh*100:g}%; charge/discharge efficiency "
               f"{project.eta_charge*100:g}/{project.eta_discharge*100:g}%; assumed PF {project.pf:g}. "
               "Change these in Project assessment. No contractual limits inferred.")
    mode=st.radio("Screening mode",MODES,key="screen_mode")
    if mode==RENEWABLE:
        st.info("Set facility demand and fixed losses to zero and enter the assumed coincident renewable output in Project assessment. "
                "Renewable mode is export-only surplus capture without grid charging or ramp control.")
    else:
        st.caption("Grid mode handles import, export and ramp violations without automatic curtailment. Grid limit priority can leave ramp violations.")
    source=st.radio("Chronological profile source",["Synthetic demonstration","User-supplied authorized CSV"],key="screen_source")
    if source=="Synthetic demonstration":
        st.warning("SYNTHETIC DEMONSTRATION — illustrative profile scaled to project inputs; not actual customer or market data.")
        try:
            profile=synthetic_profile(project,mode)
        except (ValueError,TypeError,OverflowError) as exc:
            st.error(str(exc)); return
        st.caption(f"{len(profile.timestamps)} intervals at {profile.step_seconds} seconds each. "
                   "Grid profile includes stepped increases/decreases; renewable profile is a fabricated two-day shape.")
        st.download_button("Download synthetic profile CSV",csv_bytes(profile.rows()),
                           "srii_synthetic_project_profile.csv","text/csv",key="screen_template",on_click="ignore")
    else:
        st.caption("Required exact header: timestamp_utc,load_mw,generation_mw. "
                   "Explicit UTC interval-start timestamp (2025-01-01T00:00:00Z). MW AC interval averages, "
                   "2–20,000 rows, 1 second to 1 hour spacing, max 5 MB. No missing or duplicated intervals.")
        reference=st.text_input("Nonconfidential source declaration",max_chars=300,key="screen_reference")
        upload=st.file_uploader("Authorized profile CSV",type="csv",key="screen_upload")
        permitted=st.checkbox("I am permitted to process this profile on this hosting service",key="screen_permitted")
        profile=None
        if upload is not None and permitted:
            try:
                if upload.size>5_000_000: raise ValueError("Upload exceeds 5 MB.")
                profile=parse_profile(upload.getvalue(),reference)
            except ValueError as exc:
                st.error(str(exc)); return
        elif upload is not None:
            st.info("Confirm authorization before processing.")
        if profile is not None:
            st.success(f"Validated CSV structure: {len(profile.timestamps):,} intervals at {profile.step_seconds} seconds. "
                       "This does not authenticate the source.")
    st.subheader("BESS candidate comparison")
    st.caption("No-BESS baseline and configured BESS are always included. Enter up to four optional alternative cases; "
               "all use identical project ratings, limits, efficiencies, SOH and initial SOC fraction. "
               "Different capacities therefore have different initial stored energy.")
    with st.form("screen_candidates"):
        extra=st.text_area("Additional cases — one MW,MWh,PCS MVA row per line",
                           placeholder="50,100,55\n150,300,160",height=100)
        if project.bess_mw:
            st.caption("Example formatting: 50,100,55. These are entered alternatives, not recommended equipment.")
        confirmed=st.checkbox("I confirm the displayed project assumptions and profile for preliminary screening.")
        run=st.form_submit_button("Run integrated screening",type="primary")
    if not run: return
    if not confirmed or profile is None:
        st.warning("Confirm assumptions and supply a valid profile before running."); return
    try:
        rows,traces,statics=evaluate(project,profile,mode,extra)
        try:
            context=regional_context(project,read_history(DATA))
        except (OSError,ValueError,TypeError,KeyError):
            context={"status":"Archive could not be validated; context unavailable",
                     "interpretation":"No regional observations inferred."}
        pack,summary=make_pack(project,profile,mode,rows,traces,statics,context)
    except (ValueError,TypeError,KeyError,OSError,OverflowError) as exc:
        st.error(str(exc)); return
    st.success("Independent interval power, battery energy and SOC checks passed. This is numerical QA, not grid compliance.")
    st.subheader("Candidate results")
    display_cols=["candidate","bess_power_mw","nominal_dc_mwh","pcs_mva","usable_ac_mwh",
                  "peak_import_mw","peak_export_mw","import_exceedance_intervals","export_exceedance_intervals"]
    if mode==GRID: display_cols+=["ramp_exceedance_intervals","import_excess_mwh","export_excess_mwh"]
    else: display_cols+=["curtailed_mwh","curtailment_reduction_mwh","export_change_mwh"]
    display_cols+=["delta_stored_dc_mwh"]
    st.dataframe(pd.DataFrame(rows)[display_cols],hide_index=True,width="stretch")
    if mode==GRID:
        st.bar_chart(pd.DataFrame(rows).set_index("candidate")[["peak_import_mw","peak_export_mw"]],
                     y_label="Peak directional power (MW)")
    else:
        st.bar_chart(pd.DataFrame(rows).set_index("candidate")[["curtailed_mwh","curtailment_reduction_mwh"]],
                     y_label="Energy over the entered profile (MWh)")
    preview=min(168,len(profile.timestamps))
    plot=pd.DataFrame({name:[r["net_import_mw"] for r in trace[:preview]] for name,trace in traces.items()})
    plot.index=pd.to_datetime(list(profile.timestamps[:preview]),utc=True)
    plot.index.name="UTC interval start"
    st.line_chart(plot,y_label="Signed net grid power (MW; + import / − export)")
    st.caption(f"Chronological chart preview: {preview} intervals. Download contains every interval. "
               "Negative net import means export. Plotted values are interval averages.")
    with st.expander("Detailed numerical QA and battery utilization"):
        _table(rows)
        st.caption("End minus start stored DC energy can differ across options. No cyclic terminal SOC constraint; "
                   "initial stored energy may contribute to delivered energy. Do not extrapolate these results to sustainable duty.")
    with st.expander("Coincident nameplate and transformer rating cases"):
        _table([{"candidate":n,**v} for n,cases in statics.items() for v in cases])
        st.caption("Static cases include unrestricted full charge/discharge sensitivity, even if policy would avoid those states. "
                   "Constant net PF and aggregate transformer rating only; not N−1 network power flow.")
    st.subheader("Regional demand context (EIA)")
    st.caption("Context uses the latest available 365-day window for the selected balancing authority. "
               "It does not drive BESS sizing or imply local interconnection capacity.")
    if "metrics" in context:
        a,b,c=st.columns(3)
        a.metric("Observed peak MW",f"{context['metrics']['Peak MW']:,.2f}" if context['metrics']['Peak MW'] is not None else "N/A")
        b.metric("Observed mean MW",f"{context['metrics']['Mean MW']:,.2f}" if context['metrics']['Mean MW'] is not None else "N/A")
        c.metric("Coverage %",f"{context['metrics']['Coverage %']:.2f}")
        st.write(f"Window: {context['window_first_hour_utc']} to {context['window_last_hour_utc']}. "
                 "Historical archive; check freshness in Historical market intelligence.")
        st.markdown("[EIA source methodology](https://www.eia.gov/electricity/930-content/about.html)")
    else:
        st.info(context["status"])
    st.subheader("Engineering readiness and evidence gaps")
    _table(summary["decision_register"])
    st.warning("No automatic go/no-go approval or compliance percentage. Open items require independent evidence and qualified review.")
    with st.expander("Assumptions and limitations"):
        for item in LIMITATIONS: st.write("- "+item)
    st.download_button("Download integrated screening evidence pack (ZIP)",pack,
                       "SRII_Integrated_Screening.zip","application/zip",type="primary",
                       key="screen_evidence_pack",on_click="ignore")
    st.caption("Contains reproducible project assumptions, profile, per-candidate full traces, evidence gaps, rule references and SHA-256 manifest. "
               "Download locally; this workspace does not commit project data to GitHub.")
