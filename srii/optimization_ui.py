"""Streamlit workspace for bounded chronological technical optimization."""
import pandas as pd
import streamlit as st
from .optimization import baseline,solve,make_pack,LIMITATIONS,MAX_RATING
from .screening import GRID,RENEWABLE,MODES,synthetic_profile,parse_profile,candidates
from .reporting import csv_bytes


def show(p,submitted=False):
    st.header("BESS sizing & dispatch optimization")
    st.caption("Deterministic sparse mathematical optimization · cyclic SOC · full supplied profile · no AI/LLM.")
    st.warning("Public hosting: use synthetic or authorized nonsensitive profiles only. Results are preliminary technical feasibility, not a project specification or interconnection approval.")
    if not submitted:
        st.info("Illustrative benchmark project is loaded. Change project assumptions in Project assessment before using real profiles.")
    st.write(f"{p.region} · {p.technology} · POI {p.poi_kv:g} kV")
    cols=st.columns(3)
    cols[0].metric("Configured BESS",f"{p.bess_mw:g} MW / {p.bess_mwh:g} MWh")
    cols[1].metric("POI import / export",f"{p.import_limit_mw:g} / {p.export_limit_mw:g} MW")
    cols[2].metric("Ramp target",f"{p.ramp_target:g} MW/min")
    st.caption(f"Facility demand {p.load_mw:g} MW, generation {p.generation_mw:g} MW, fixed losses {p.loss_mw:g} MW. "
               f"SOC {100*p.soc_min:g}–{100*p.soc_max:g}% with initial and final {100*p.soc_initial:g}%; SOH {100*p.soh:g}%; "
               f"charge / discharge efficiency {100*p.eta_charge:g}% / {100*p.eta_discharge:g}%. "
               "Battery energy is nominal DC; charging/discharging power is AC. Study uses these current project settings.")
    mode=st.radio("Optimization mode",MODES,key="opt_mode")
    if mode==GRID:
        st.caption("Hard POI limits; choose whether to enforce the adjacent-average ramp target. No generation curtailment or load shedding is permitted. Fixed case minimizes AC throughput among feasible schedules.")
    else:
        st.caption("Export-only surplus capture, without grid charging. Set facility demand and fixed losses to zero in Project assessment. Fixed cases maximize recovered curtailment; size optimization meets an explicit recovery target.")
    source=st.radio("Profile source",["Synthetic demonstration","User-supplied authorized CSV"],key="opt_source")
    profile=None
    try:
        if source=="Synthetic demonstration":
            profile=synthetic_profile(p,mode)
            st.warning("SYNTHETIC DEMONSTRATION — artificial short profile; not an actual plant, market, or annual duty cycle.")
            st.download_button("Download synthetic profile CSV",csv_bytes(profile.rows()),"SYNTHETIC_optimization_profile.csv",
                               "text/csv",key="opt_demo",on_click="ignore")
        else:
            st.caption("Exact CSV header: timestamp_utc,load_mw,generation_mw. UTC interval-start timestamps, contiguous uniform 1-second to 1-hour spacing, 2–20,000 rows, maximum 5 MB. AC average MW. No gaps filled.")
            reference=st.text_input("Nonconfidential source declaration",max_chars=300,key="opt_reference")
            upload=st.file_uploader("Authorized chronological profile CSV",type="csv",key="opt_upload")
            permitted=st.checkbox("I am permitted to process this profile on this hosting service",key="opt_permit")
            if upload is not None and permitted:
                profile=parse_profile(upload.getvalue(),reference)
    except (ValueError,TypeError,OverflowError) as exc:
        st.error(str(exc));return
    if profile is not None:
        st.caption(f"{len(profile.timestamps):,} consecutive intervals · {profile.step_seconds} seconds each · {len(profile.timestamps)*profile.hours:,.3f} hours total.")
    st.subheader("Sizing bounds and technical preferences")
    with st.form("opt_settings"):
        cols=st.columns(2)
        max_p=cols[0].number_input("Upper AC power bound (MW)",.01,float(MAX_RATING),
                                   float(min(MAX_RATING,max(1,2*p.bess_mw))),key="opt_p")
        max_e=cols[1].number_input("Upper nominal DC energy bound (MWh)",.01,float(MAX_RATING),
                                   float(min(MAX_RATING,max(1,2*p.bess_mwh))),key="opt_e")
        min_duration=cols[0].number_input("Minimum nominal DC MWh / AC MW duration (hours)",0.,48.,1.,step=.25,key="opt_duration")
        weight=cols[1].slider("Power weight in normalized sizing objective",.01,.99,.5,.01,key="opt_weight")
        st.caption("Minimize weight × P / maximum P + (1 − weight) × E / maximum E. Defaults are illustrative. Duration limit is a user design assumption, not a vendor C-rate or thermal qualification.")
        enforce=st.checkbox("Enforce the current project ramp target as a hard constraint",value=True,key="opt_ramp")
        target_pct=st.number_input("Minimum renewable surplus captured for sizing (%)",.0,100.,50.,key="opt_capture") if mode==RENEWABLE else 0.
        budget=st.number_input("Solver time limit per case (seconds)",1,30,10,key="opt_time")
        extra=st.text_area("Optional alternatives: MW,MWh,PCS MVA — one case per line, up to four",
                           placeholder="50,100,55\n150,300,160",key="opt_extra")
        st.caption("No-BESS reference, bounded continuous sizing and configured fixed BESS are included. Each fixed case must meet its nameplate and duration bounds. The renewable target applies to optimized sizing; fixed cases report whether they meet it.")
        confirm=st.checkbox("I confirm the displayed assumptions and the full profile for preliminary technical assessment.",key="opt_confirm")
        run=st.form_submit_button("Run BESS optimization",type="primary")
    if not run:
        return
    if profile is None or not confirm:
        st.warning("Supply a valid authorized or synthetic profile and confirm the displayed assumptions.");return
    settings={"max_power_mw":max_p,"max_energy_mwh":max_e,"minimum_nominal_duration_h":min_duration,
              "power_weight":weight,"enforce_ramp":enforce,"renewable_capture_target_fraction":target_pct/100,
              "solver_time_limit_per_case_seconds":budget,"alternatives":extra}
    summaries=[];traces={}
    kwargs=dict(enforce_ramp=enforce,power_weight=weight,capture_target=target_pct/100,
                min_duration_h=min_duration,time_limit=budget)
    try:
        opts=candidates(p,extra)
        with st.spinner("Solving constrained chronological models…"):
            s,t=baseline(p,profile,mode,enforce,target_pct/100)
            summaries.append(s);traces[s["case"]]=t
            # Sizing can have no solution; preserve case comparison regardless.
            if mode==RENEWABLE and max(profile.generation)<=p.export_limit_mw:
                summaries.append(dict(case="Optimized sizing",status="Not applicable — no baseline renewable surplus"))
            else:
                s,t=solve(p,profile,mode,max_p,max_e,**kwargs)
                summaries.append(s)
                if t is not None: traces[s["case"]]=t
            for cand in opts[1:]:
                if not cand.power_mw:
                    summaries.append(dict(case=cand.name,status="Zero rating — see No BESS reference",
                                          bess_power_mw=0,nominal_dc_mwh=0))
                    continue
                s,t=solve(p,profile,mode,cand.power_mw,cand.energy_mwh,name=cand.name,variable=False,**kwargs)
                s["entered_pcs_mva"]=cand.pcs_mva
                summaries.append(s)
                if t is not None:traces[s["case"]]=t
    except (ValueError,TypeError,OverflowError,RuntimeError) as exc:
        st.error(f"Optimization could not be completed: {exc}");return
    st.subheader("Technical optimization results")
    sizing=summaries[1]
    if sizing.get("hard_constraints_feasible") and sizing["case"] in traces:
        st.success(sizing["status"]+" — independent feasibility and energy QA passed.")
        c=st.columns(4)
        c[0].metric("Optimized AC rating",f"{sizing['bess_power_mw']:,.3f} MW")
        c[1].metric("Optimized nominal DC energy",f"{sizing['nominal_dc_mwh']:,.3f} MWh")
        c[2].metric("Optimized peak import",f"{sizing['peak_import_mw']:,.3f} MW")
        c[3].metric("Recovered curtailment" if mode==RENEWABLE else "Peak average ramp",
                    f"{sizing['curtailment_recovered_mwh']:,.3f} MWh" if mode==RENEWABLE else f"{sizing['peak_abs_ramp_mw_min']:,.3f} MW/min")
        st.caption("The continuous sizing result is a profile-specific optimum or time-limited feasible incumbent, not an equipment recommendation. A real design must use approved discrete OEM ratings and additional studies.")
    else:
        st.warning(sizing["status"]+". No optimized sizing is claimed for this case.")
    df=pd.DataFrame(summaries)
    preferred=["case","status","bess_power_mw","nominal_dc_mwh","peak_import_mw","peak_export_mw",
               "peak_abs_ramp_mw_min","hard_constraints_feasible","nominal_duration_h","solver_gap",
               "import_violation_intervals","export_violation_intervals","ramp_violation_intervals"]
    if mode==RENEWABLE:
        preferred+=["curtailed_mwh","curtailment_recovered_mwh","capture_target_met"]
    preferred+=["discharged_ac_mwh","conversion_loss_mwh","equivalent_usable_discharge_cycles"]
    st.dataframe(df[[c for c in preferred if c in df.columns]],hide_index=True,width="stretch")
    st.caption("Infeasible or solver-limited cases without a validated incumbent have blank numerical results. Fixed-case comparison is technical, not a ranked financial decision.")
    preview=min(168,len(profile.timestamps))
    st.subheader("Chronological grid power")
    plot=pd.DataFrame({name:[r["net_import_mw"] for r in trace[:preview]] for name,trace in traces.items()},
                      index=pd.to_datetime(list(profile.timestamps[:preview]),utc=True))
    st.line_chart(plot,y_label="Signed grid power (MW; + import / − export)")
    if sizing["case"] in traces:
        trace=traces[sizing["case"]][:preview]
        st.subheader("Optimized battery dispatch")
        v=pd.DataFrame(trace).set_index("timestamp_utc");v.index=pd.to_datetime(v.index,utc=True)
        st.line_chart(v[["charge_ac_mw","discharge_ac_mw"]],y_label="AC battery power (MW)")
        if v.soc_end_pct.notna().any():
            st.line_chart(v[["soc_end_pct"]],y_label="End-of-interval SOC (%)")
        else:
            st.caption("Zero capacity; SOC percentage not defined.")
    st.caption(f"First {preview} intervals shown; the optimizer and downloadable traces include the entire supplied profile.")
    with st.expander("Detailed numerical QA and solver results"):
        st.dataframe(df,hide_index=True,width="stretch")
    with st.expander("Assumptions and model limitations"):
        for text in LIMITATIONS: st.write("- "+text)
    pack=make_pack(p,profile,mode,settings,summaries,traces)
    prefix="SYNTHETIC_" if source=="Synthetic demonstration" else ""
    st.download_button("Download optimization evidence pack (ZIP)",pack,prefix+"SRII_Optimization_Evidence.zip",
                       "application/zip",type="primary",key="opt_pack",on_click="ignore")
