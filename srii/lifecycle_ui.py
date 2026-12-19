"""Streamlit lifecycle workspace. All real inputs must be explicitly declared."""
import pandas as pd
import streamlit as st
from .lifecycle import LifecycleConfig, parse_curve, demo_curve, plan, evaluate, evidence

def show(p, assessed):
    st.header("BESS lifecycle sizing & augmentation")
    st.caption("Dedicated standalone export-only BESS · annual DC retention cohorts · fixed PCS rating and POI delivery target")
    st.info("Separate lifecycle study; does not reuse the campus load, dispatch profile, project SOH or grid import limits. Enter the POI requirement, AC equipment rating and degradation curve explicitly. No OEM curve is inferred.")
    mode=st.radio("Retention source",["Synthetic demonstration","User-declared retention curve"],key="life_source")
    years=st.number_input("Service lifetime (years)",1,40,15,key="life_years")
    if mode=="Synthetic demonstration":
        ref="Artificial example: 99% at age 0, minus 1.5 percentage points per year. Not an OEM warranty."
        st.warning(ref)
        curve=st.text_area("Cohort age / absolute retention CSV",demo_curve(years),height=160,key=f"life_demo_curve_{years}",disabled=True)
    else:
        st.warning("Use only data you are authorized to process on this host. Do not upload restricted customer or OEM material. A source declaration is not independent authentication.")
        ref=st.text_input("Curve source declaration (nonconfidential reference)",max_chars=500,key="life_ref")
        curve=st.text_area("Cohort age / absolute retention CSV (age_year,retention_pct)",value="age_year,retention_pct\n",height=160,key=f"life_user_curve_{years}")
    st.caption("Every cohort uses the same absolute retention by age, starting at age 0. Retention must not increase and ages 0 through the lifetime must be explicitly present. No interpolation or extrapolation.")
    with st.form("life_form"):
        a,b,c=st.columns(3)
        target=a.number_input("Required net POI MW",.001,1000000.,100.,key="life_target")
        duration=b.number_input("Delivery duration (h)",.001,24.,4.,key="life_duration")
        cap=c.number_input("POI export limit (MW)",.001,1000000.,100.,key="life_cap")
        initial=a.number_input("Initial nominal DC MWh",.001,1000000.,560.,key="life_initial")
        pcs=b.number_input("Fixed gross PCS AC MW",.001,1000000.,110.,key="life_pcs")
        aux=c.number_input("Auxiliary at BESS AC bus while discharging (MW)",0.,1000000.,1.,key="life_aux")
        slo=a.number_input("Minimum SOC (%)",0.,100.,5.,key="life_slo")
        shi=b.number_input("Maximum SOC (%)",0.,100.,95.,key="life_shi")
        eta=c.number_input("DC-to-PCS AC discharge efficiency (%)",1.,100.,95.,key="life_eta")
        path=a.number_input("PCS AC bus to POI efficiency (%)",1.,100.,98.,key="life_path")
        limit=b.number_input("Max added nominal DC MWh (single augmentation)",0.,1000000.,150.,key="life_limit")
        block=c.number_input("Augmentation block MWh (0 = continuous)",0.,1000000.,0.,key="life_block")
        st.caption("Optimization keeps initial DC and PCS fixed; tests every year boundary from 1 to lifetime−1. Installation is after the pre-augmentation check, so it cannot cure an earlier shortfall. Among feasible years minimizes added nameplate, then prefers later year on an exact tie.")
        manual_enabled=st.checkbox("Also check my single-augmentation proposal",key="life_manual",disabled=years<2)
        m1,m2=st.columns(2)
        manual_year=m1.number_input("Proposed installation year boundary",1,max(2,years-1),min(8,max(1,years-1)),key=f"life_manual_year_{years}",disabled=years<2)
        manual_size=m2.number_input("Proposed added nominal DC MWh",.001,1000000.,70.,key="life_manual_size",disabled=years<2)
        confirmed=st.checkbox("I confirm the curve and all assumptions are suitable for this illustrative screening",key="life_confirm")
        run=st.form_submit_button("Run lifecycle assessment",type="primary")
    if run:
        st.session_state.pop("life_result",None)
        if not confirmed:
            st.error("Confirm the assumptions before running."); return
        if not str(ref).strip():
            st.error("Enter a source declaration."); return
        try:
            config=LifecycleConfig(int(years),target,duration,initial,pcs,cap,slo/100,shi/100,eta/100,path/100,aux,
                         parse_curve(curve,years),limit,block).validate()
            res=plan(config)
            manual=None
            if manual_enabled and years>=2:
                rows=evaluate(config,int(manual_year),manual_size)
                manual=dict(assumptions=dict(augmentation_year=int(manual_year),augmentation_dc_mwh=manual_size,
                    meets_all_checkpoints=all(x["meets_target"] for x in rows)),rows=rows)
            blob=evidence(config,res,mode,ref.strip(),manual)
            st.session_state.life_result=(config,res,manual,blob,mode,ref)
        except (ValueError,ArithmeticError) as ex:
            st.error(str(ex)); return
    if "life_result" not in st.session_state:
        return
    config,res,manual,blob,source,decl=st.session_state.life_result
    req=res["requirements"]; chosen=res["selected"]
    st.divider()
    st.subheader("Last completed lifecycle assessment")
    st.caption(f"{source} · {config.years} years · {config.target_poi_mw:g} MW for {config.duration_h:g} h · initial {config.initial_dc_mwh:g} nominal DC MWh. Submit again after changing inputs.")
    if source=="Synthetic demonstration":st.warning("Synthetic screening only — not a vendor guarantee or real-project design.")
    else:st.caption("User-declared curve provenance has not been independently authenticated.")
    if res["selected_trace"] is None: st.error(res["status"])
    else: st.success(res["status"]+" — annual modeled checkpoints only")
    a,b,c,d=st.columns(4)
    a.metric("Required POI energy",f'{req["target_poi_mwh"]:,.2f} MWh')
    b.metric("Required effective DC",f'{req["required_effective_dc_mwh"]:,.2f} MWh')
    c.metric("No-augmentation initial DC",f'{req["no_aug_initial_dc_mwh"]:,.2f} MWh')
    d.metric("Baseline first failed boundary","None" if res["baseline_first_failed_year"] is None else f'Year {res["baseline_first_failed_year"]}')
    st.write(f'Required gross PCS power: **{req["required_gross_ac_mw"]:,.3f} MW** · available net POI power ceiling: **{req["max_poi_power_mw"]:,.3f} MW**.')
    if not req["power_ok"]:
        st.error("PCS active power or POI export limit is insufficient. More energy alone cannot satisfy the target. No-augmentation MWh shown above is an energy-only threshold.")
    if chosen:
        col1,col2,col3=st.columns(3)
        col1.metric("Selected installation boundary",f'Year {chosen["augmentation_year"]}')
        col2.metric("Additional nominal DC MWh",f'{chosen["block_adjusted_addition_mwh"]:,.3f}')
        col3.metric("Total installed nominal DC MWh",f'{config.initial_dc_mwh+chosen["block_adjusted_addition_mwh"]:,.3f}')
    st.subheader("Effective DC capacity over service life")
    base=pd.DataFrame(res["baseline"]).set_index("year")
    graph=pd.DataFrame({"No augmentation":base["effective_dc_mwh"],
                        "Required effective DC":req["required_effective_dc_mwh"]})
    if chosen and res["selected_trace"]:
        post=pd.DataFrame(res["selected_trace"]).groupby("year",sort=True)["effective_dc_mwh"].last()
        pre=pd.DataFrame(res["selected_trace"]).groupby("year",sort=True)["effective_dc_mwh"].first()
        graph["Selected plan before installation"]=pre; graph["Selected plan after installation"]=post
    st.line_chart(graph,x_label="Year boundary",y_label="Effective DC MWh")
    st.caption("Graph shows capacity before and after the selected installation at its boundary. Pre-installation capacity must already pass. No continuous-time performance is claimed.")
    st.subheader("Candidate augmentation years")
    st.caption("Ascending year boundaries. Minimum continuous addition computed from every future energy deficit; entered block rounding and cap applied separately. False pre-installation status cannot be repaired retroactively.")
    if res["candidates"]:st.dataframe(pd.DataFrame(res["candidates"]),hide_index=True,width="stretch")
    else:st.info("No intermediate installation year in a one-year study.")
    with st.expander("No-augmentation annual calculation trace"):
        st.dataframe(pd.DataFrame(res["baseline"]),hide_index=True,width="stretch")
    if chosen and res["selected_trace"]:
        with st.expander("Selected plan — annual and pre/post installation trace",expanded=True):
            st.dataframe(pd.DataFrame(res["selected_trace"]),hide_index=True,width="stretch")
    if manual:
        st.subheader("User-proposed augmentation")
        st.write(manual["assumptions"])
        st.dataframe(pd.DataFrame(manual["rows"]),hide_index=True,width="stretch")
    with st.expander("Equations & limitations"):
        st.markdown("""
- Gross PCS MW required = target POI MW / path efficiency + auxiliary AC MW.
- Effective DC MWh required = gross PCS MW × hours / (SOC window × discharge efficiency).
- Effective DC at year y = initial nominal DC × retention at age y + any commissioned nominal addition × retention at its own age.
- Available POI MW for the required duration = min(export cap, max(0, (min(PCS MW, usable PCS AC MWh / duration) − auxiliaries) × path efficiency)).
- Baseline no-augmentation initial threshold = required effective DC / final-year retention; independent PCS and POI power limits must also pass.
- This is an annual full-SOC-window energy screen, not a time-series dispatch, cell-aging model, availability assessment, contract guarantee, equipment selection, investment analysis or electrical/EMT study.
""")
    st.download_button("Download lifecycle evidence pack",blob,"SRII_Lifecycle_Evidence.zip","application/zip",key="life_download")
