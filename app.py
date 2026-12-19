import json, io
from dataclasses import asdict, replace
from pathlib import Path
import pandas as pd
import streamlit as st
from srii.engineering import Project, dispatch, renewable_dispatch
from srii.knowledge import DATA, read_rules
from srii.reporting import report, markdown, csv_bytes
from srii.scanner import read
from srii.intelligence import source_health, market_summary
from srii.research import catalog_rows
from srii.market_history import REGIONS, read_history, hour, metrics, weekly_growth, window
from srii.seasonal import calendar_groups
from srii import prices, __version__
from srii.grid_ui import show as show_grid_intelligence
from srii.arbitrage import ReplayConfig, replay
from srii.screening_ui import show as show_integrated_screening

st.set_page_config(page_title='SunStripe | SRII',page_icon='⚡',layout='wide')
st.markdown('''<style>[data-testid="stAppViewContainer"] .block-container{max-width:1250px;padding-top:2rem} [data-testid="stMetric"]{border:1px solid #738b832e;border-radius:10px;padding:14px} .hero{background:#143d35;color:white;padding:24px;border-radius:12px;margin-bottom:18px}.hero h1{margin:0;color:white;font-size:2rem}.hero p{margin:5px 0;color:#c5e7d8}</style><div class="hero"><h1>SunStripe | SRII</h1><p>Renewable Integration Intelligence · United States</p><p>Deterministic engineering · Zero AI / LLM integration · Prototype V{VERSION}</p></div>'''.replace('{VERSION}',__version__),unsafe_allow_html=True)
page=st.sidebar.radio('Workspace',['Overview','Project assessment','Integrated project screening','BESS sizing & dispatch optimization','BESS lifecycle sizing & augmentation','Load & ramp analysis','Renewable + BESS','Market scanner','Historical market intelligence','Grid & renewable intelligence','Price & congestion intelligence','Knowledge & review','Deployment & limitations'])
st.sidebar.caption('Local / private deployment recommended. Do not upload confidential models to public apps.')
if 'project' not in st.session_state: st.session_state.project=Project()
p=st.session_state.project

def show_df(rows): st.dataframe(pd.DataFrame(rows),width='stretch',hide_index=True)
def dl(name,rows): st.download_button('Download '+name,csv_bytes(rows),name+'.csv','text/csv',key=name)
def get_profile(upload,columns):
    if upload.size>10_000_000: raise ValueError('CSV file exceeds 10 MB')
    frame=pd.read_csv(upload)
    if any(c not in frame for c in columns): raise ValueError('Required CSV columns: '+', '.join(columns))
    if len(frame)>100000: raise ValueError('Maximum 100,000 rows')
    vals=frame[columns].apply(pd.to_numeric,errors='raise')
    if 'timestamp' in frame:
        t=pd.to_datetime(frame.timestamp,errors='raise',utc=True); dif=t.diff().dropna().dt.total_seconds()/60
        if len(dif) and (dif<=0).any(): raise ValueError('Timestamps must be strictly increasing')
        if len(dif) and not (abs(dif-dif.iloc[0])<1e-7).all(): raise ValueError('Timestamps must be uniformly spaced')
        detected=float(dif.iloc[0]) if len(dif) else None
    else: detected=None
    return vals,detected

if page=='Overview':
    book,rules=read_rules(); sources=read(DATA/'sources.json',[]); state=read(DATA/'scan_state.json',{}); events=read(DATA/'events.json',[]); reviews=read(DATA/'reviews.json',{})
    cols=st.columns(4)
    for c,(label,val) in zip(cols,[('Registered sources',len(sources)),('Published MISO screening rules',len(rules)),('Current source observations',sum(x['health']=='Current observation' for x in source_health(sources,state))),('Review items',sum(e['event_id'] not in reviews for e in events))]): c.metric(label,val)
    st.subheader('Engineering workspace'); st.write('Configure a project, then open Integrated project screening to compare BESS options against a no-BESS baseline and export a full evidence pack. Other workspaces provide focused electrical, demand, price and regulatory analysis.')
    st.info('15 research topics span the seven ISO/RTO regions, non-RTO utilities and US-wide sources. Only the existing MISO rulebook is encoded. No live data is fabricated.')
    show_df([{'Module':'MISO large load screening','Status':'Implemented — source-based screening only'},{'Module':'Electrical / BESS calculations','Status':'Implemented — preliminary'},{'Module':'Chronological ramp & renewable dispatch','Status':'Implemented — simplified greedy controller'},{'Module':'Market / regulation monitoring','Status':'Source health, change review, optional EIA demand summaries'},{'Module':'Integrated candidate screening and evidence pack','Status':'Implemented — deterministic technical comparison'},{'Module':'Constrained BESS sizing / dispatch','Status':'Implemented — deterministic technical optimization'},{'Module':'BESS lifecycle and augmentation','Status':'Implemented — annual cohort-based energy screening'},{'Module':'OEM / utility database, GridVerify','Status':'Future work'}])
elif page=='Project assessment':
    st.header('Project configuration & assessment'); st.caption('All pre-filled values are illustrative benchmark assumptions. Confirm or edit before use. 500 MW means total facility load, excluding BESS charging; generation is coincident AC output. No actual project approval is implied.')
    with st.form('project_input_form'):
        a,b,c=st.columns(3)
        region=a.selectbox('Region',['MISO','ERCOT','PJM','SPP','CAISO','NYISO','ISO-NE','Non-RTO utility'],index=['MISO','ERCOT','PJM','SPP','CAISO','NYISO','ISO-NE','Non-RTO utility'].index(p.region)); tech=b.selectbox('Technology',['AI Data Center + BESS','Standalone BESS','Solar PV + BESS','Wind + BESS','Solar PV','Wind','Hybrid'],index=['AI Data Center + BESS','Standalone BESS','Solar PV + BESS','Wind + BESS','Solar PV','Wind','Hybrid'].index(p.technology)); utility=c.text_input('Utility / transmission owner',p.utility)
        load=a.number_input('Facility demand MW',0.,value=float(p.load_mw)); gen=b.number_input('Coincident generation MW',0.,value=float(p.generation_mw)); it=c.number_input('IT equipment MW (−1 = unknown)',-1.,value=float(p.it_mw if p.it_mw is not None else -1))
        poi=a.number_input('POI kV',.1,value=float(p.poi_kv)); mv=b.number_input('MV bus kV',.1,value=float(p.mv_kv)); pf=c.number_input('Assumed net PF',.01,1.,float(p.pf))
        bm=a.number_input('BESS AC MW',0.,value=float(p.bess_mw)); be=b.number_input('BESS nominal DC MWh',0.,value=float(p.bess_mwh)); pcs=c.number_input('PCS MVA',0.,value=float(p.pcs_mva))
        smin=a.number_input('Minimum SOC %',0.,100.,float(p.soc_min*100)); smax=b.number_input('Maximum SOC %',0.,100.,float(p.soc_max*100)); sini=c.number_input('Initial SOC %',0.,100.,float(p.soc_initial*100))
        ec=a.number_input('Charge efficiency %',.1,100.,float(p.eta_charge*100)); ed=b.number_input('Discharge efficiency %',.1,100.,float(p.eta_discharge*100)); soh=c.number_input('SOH %',.1,100.,float(p.soh*100))
        imp=a.number_input('Proposed import limit MW',0.,value=float(p.import_limit_mw)); exp=b.number_input('Proposed export limit MW',0.,value=float(p.export_limit_mw)); loss=c.number_input('Assumed fixed losses MW',0.,value=float(p.loss_mw))
        nt=a.number_input('Transformer count',1,value=int(p.transformers)); tm=b.number_input('Each transformer MVA',.1,value=float(p.transformer_mva)); ramp=c.number_input('Internal ramp target MW/min',.1,value=float(p.ramp_target))
        coord=a.selectbox('Qualifying coordinated transmission load at one substation?', ['Unknown','Yes','No'],index=['Unknown','Yes','No'].index(p.coordinated)); scd=b.text_input('Service commencement date (if known)',p.service_date); c.caption('Grid connected only; tariff review unresolved in this release.')
        submitted=st.form_submit_button('Run engineering assessment',type='primary')
    if submitted:
        try:
            p=Project(region=region,technology=tech,load_mw=load,it_mw=None if it<0 else it,generation_mw=gen,poi_kv=poi,mv_kv=mv,bess_mw=bm,bess_mwh=be,pf=pf,soc_min=smin/100,soc_max=smax/100,soc_initial=sini/100,eta_charge=ec/100,eta_discharge=ed/100,soh=soh/100,import_limit_mw=imp,export_limit_mw=exp,transformers=nt,transformer_mva=tm,pcs_mva=pcs,loss_mw=loss,ramp_target=ramp,coordinated=coord,utility=utility,service_date=scd).validate(); st.session_state.project=p; st.session_state.assessed=True
        except ValueError as ex: st.error(str(ex)); st.stop()
    if st.session_state.get('assessed'):
        r=report(p); st.warning(r['verdict']); st.write(r['classification']); cols=st.columns(3); cols[0].metric('Usable AC energy',f"{r['battery']['usable_ac_mwh']:.2f} MWh"); cols[1].metric('N−1 transformer capacity',f'{(p.transformers-1)*p.transformer_mva:.1f} MVA'); cols[2].metric('Max charging-case net import',f"{r['electrical'][2]['net_mw']:.2f} MW")
        for title,key in [('Electrical scenarios','electrical'),('Published regulatory screening','regulatory_screening'),('Ideal ramp step screening','ideal_ramp_steps')]:
            st.subheader(title); show_df(r[key]); dl(key,r[key])
        st.subheader('Study candidates & risks'); st.write('\n'.join('- '+x for x in r['study_candidates']+r['risks_and_limitations']))
        st.download_button('Download engineering report (Markdown)',markdown(r),'SRII_Assessment.md','text/markdown'); st.download_button('Download reproducible assessment (JSON)',json.dumps(r,indent=2),'SRII_Assessment.json','application/json')
    else: st.info('Submit the configuration to generate the assessment.')
elif page=='Integrated project screening':
    show_integrated_screening(p,st.session_state.get('assessed',False))
elif page=='BESS sizing & dispatch optimization':
    from srii.optimization_ui import show as show_bess_optimization
    show_bess_optimization(p,st.session_state.get('assessed',False))
elif page=='BESS lifecycle sizing & augmentation':
    from srii.lifecycle_ui import show as show_lifecycle
    show_lifecycle(p,st.session_state.get('assessed',False))
elif page in ['Load & ramp analysis','Renewable + BESS']:
    is_load=page=='Load & ramp analysis'; st.header(page); st.caption('Uses the last submitted project settings, or the illustrative benchmark defaults. Interval averages, not EMT or measured SCADA endpoint compliance.')
    st.write(f'BESS {p.bess_mw} MW / {p.bess_mwh} MWh · SOC {p.soc_min*100:.0f}–{p.soc_max*100:.0f}% · Import/export {p.import_limit_mw}/{p.export_limit_mw} MW · Ramp target {p.ramp_target} MW/min')
    if not is_load: st.info('Renewable mode: no campus load, no grid charging, no fixed losses, greedy surplus capture. Change export limit in Project assessment first.')
    use_demo=st.checkbox('Use explicitly synthetic demonstration profile',True)
    cols=['load_mw','generation_mw'] if is_load else ['generation_mw']; up=None if use_demo else st.file_uploader('CSV: '+', '.join(cols)+'; optional timestamp column',type='csv')
    dt=st.number_input('Interval minutes — confirm',.01,1440.,1. if is_load else 60.)
    if use_demo:
        frame=pd.DataFrame({'load_mw':[300]*5+[400]*10+[250]*10+[500]*10,'generation_mw':[0]*35}) if is_load else pd.DataFrame({'generation_mw':[0,25,70,110,150,130,80,40,10,0]}); st.caption('Synthetic profile only; not market or customer data.')
    elif up:
        try:
            frame,detected=get_profile(up,cols)
            if detected is not None and abs(detected-dt)>1e-7: st.error(f'Timestamp spacing {detected} min differs from entered interval.'); st.stop()
        except Exception as e: st.error(str(e)); st.stop()
    else: st.stop()
    if st.button('Run chronological screening',type='primary'):
        try:
            rows=dispatch(p,frame.load_mw.tolist(),frame.generation_mw.tolist(),dt) if is_load else renewable_dispatch(p,frame.generation_mw.tolist(),dt)
            df=pd.DataFrame(rows); st.line_chart(df[['load_mw','grid_mw','bess_mw']] if is_load else df[['generation_mw','export_mw','curtailed_mw']]); st.line_chart(df[['soc_pct']]); c=st.columns(3)
            if is_load:
                c[0].metric('Import exceedance intervals',int((df.import_excess_mw>1e-7).sum())); c[1].metric('Export exceedance intervals',int((df.export_excess_mw>1e-7).sum())); c[2].metric('Ramp target exceedance intervals',int((df.ramp_excess_mw_min>1e-7).sum()))
            else:
                c[0].metric('Baseline curtailed MWh',f'{df.baseline_curtailed_mw.sum()*dt/60:.2f}'); c[1].metric('Remaining curtailed MWh',f'{df.curtailed_mw.sum()*dt/60:.2f}'); c[2].metric('Export MWh',f'{df.export_mw.sum()*dt/60:.2f}')
            st.caption(f"Maximum storage energy balance residual: {df.energy_balance_error_mwh.abs().max():.3g} MWh. First interval ramp not evaluated."); show_df(rows); dl('chronological_results',rows)
        except ValueError as e: st.error(str(e))
elif page=='Market scanner':
    st.header('Market & regulatory source monitor'); st.caption('Scheduled GitHub Actions is disabled by default until the source registry is reviewed and enabled. No live results until first successful run. Baselines are not new market developments; changed fingerprints require review.')
    sources=read(DATA/'sources.json',[]); state=read(DATA/'scan_state.json',{}); events=read(DATA/'events.json',[]); reviews=read(DATA/'reviews.json',{})
    health=source_health(sources,state,events,reviews)
    cols=st.columns(4)
    for col,(label,val) in zip(cols,[('Current observations',sum(x['health']=='Current observation' for x in health)),('Need attention',sum(x['health'] not in ('Current observation','Not scanned') for x in health)),('Not scanned',sum(x['health']=='Not scanned' for x in health)),('Approved for schedule',sum(x['scheduled'] for x in health))]): col.metric(label,val)
    st.caption('48-hour source retrieval threshold is an internal monitoring setting, not a regulatory deadline. A current fingerprint does not establish document validity.')
    region_filter=st.selectbox('Source region',['All']+sorted({x['region'] for x in health}))
    filtered=[x for x in health if region_filter=='All' or x['region']==region_filter]
    show_df(filtered); dl('source_health',filtered)
    st.subheader('Detected changes & baselines')
    pending=st.checkbox('Pending reviews only',True)
    view=[e for e in events if (not pending or e['event_id'] not in reviews) and (region_filter=='All' or e['region']==region_filter)]
    if not view: st.info('No matching observations. Run an approved source scan in PyCharm or GitHub Actions.')
    for e in reversed(view[-100:]):
        with st.expander(f"{e['kind']} · {e['region']} · {e['source_id']} · {e['detected_at']}"):
            st.write(e['url']); st.write('Review:',reviews.get(e['event_id'],{'decision':'Pending'})); st.json(e)
    st.subheader('EIA hourly regional demand (optional)')
    market=read(DATA/'market.json',{}); st.caption('EIA-930, energy in MWh per hour; source-reported period labels. Retrieval status is not data recency. No nodal pricing or POI capacity estimate.')
    st.markdown('[EIA methodology](https://www.eia.gov/electricity/930-content/about.html)')
    summary=[market_summary(code,market.get(code,{})) for code in ['MISO','ERCO','PJM','SWPP','CISO','NYIS','ISNE']]
    show_df(summary); dl('eia_summary',summary)
    if not market: st.info('No EIA observations collected yet. Configure the optional free EIA key; no sample values substituted.')
    else:
        region=st.selectbox('EIA region code',sorted(market)); entry=market[region]; stats=market_summary(region,entry)
        st.write('Status:',stats['status'],'Last attempt:',entry.get('checked_at'))
        if stats['count']:
            st.caption(f"Latest publisher period: {stats['latest_period']} · missing hours within observed span: {stats['missing_hours']}. No gap filling.")
            df=pd.DataFrame(entry['rows']); st.line_chart(df.set_index('period')['demand_mwh']); show_df(entry['rows']); dl('eia_demand',entry['rows'])
    st.download_button('Download scanner event register',json.dumps(events,indent=2),'events.json','application/json')
elif page=='Historical market intelligence':
    st.header('Historical market intelligence')
    st.caption('EIA-930 public balancing-authority demand · UTC hour-ending labels · hourly MWh equals average MW over the hour. No AI, forecasts or inferred POI capacity.')
    st.markdown('[EIA methodology](https://www.eia.gov/electricity/930-content/about.html)')
    try:
        history=read_history(DATA)
        market=read(DATA/'market.json',{})
        backfill=read(DATA/'eia_backfill_status.json',{})
        if backfill:
            st.write(f"Latest manual backfill: {backfill.get('status','Unknown')} · {backfill.get('requested_days','?')} days · {backfill.get('start_utc','?')} to {backfill.get('end_utc','?')} UTC")
            if backfill.get('status')!='Success':
                st.warning('Backfill incomplete. Existing observations are retained; inspect the per-region coverage below.')
            show_df([{'Region':r,**{k:v for k,v in item.items() if k!='errors'}} for r,item in backfill.get('regions',{}).items()])
        else:
            st.info('Optional historical backfill has not run. Use SRII EIA Historical Backfill in GitHub Actions after deployment.')
        show_df([{'Region':r,'Latest ingestion status':market.get(r,{}).get('status','Not scanned'),
                  'Last successful retrieval (UTC)':market.get(r,{}).get('last_success'),
                  'First archived hour':history[r][0]['period'] if history[r] else None,
                  'Latest archived hour':history[r][-1]['period'] if history[r] else None,
                  'Unique archived hours':len(history[r])} for r in REGIONS])
        ends=[hour(rows[-1]['period']) for rows in history.values() if rows]
        if not ends:
            st.info('No historical archive yet. Run the updated Market Scanner on main to preserve the existing snapshot and collect new observations.')
        else:
            end=max(ends)
            c1,c2=st.columns(2)
            region=c1.selectbox('Balancing authority',REGIONS)
            days=c2.selectbox('Common comparison window (days)',[7,30,90,365])
            from datetime import datetime, timedelta, timezone
            start=end-timedelta(hours=days*24-1)
            st.caption(f'UTC window: {start:%Y-%m-%d %H:00} through {end:%Y-%m-%d %H:00}, inclusive. All regions use this same publisher-hour window.')
            age=(datetime.now(timezone.utc)-end).total_seconds()/3600
            if age>48: st.warning('Newest publisher hour is more than 48 hours old. Check acquisition status.')
            stats=metrics(history[region],end,days)
            if stats['Missing hours']: st.warning('Selected region has missing hours. All demand statistics describe observed data only; no gaps filled.')
            if market.get(region,{}).get('status')!='Success': st.warning('Latest retrieval was not successful; showing retained historical values.')
            cols=st.columns(4)
            for col,(name,val) in zip(cols,[(k,stats[k]) for k in ['Peak MW','Mean MW','Load factor %','Coverage %']]):
                col.metric(name,'N/A' if val is None else f'{val:,.2f}')
            growth=weekly_growth(history[region],end)
            st.write('Latest seven-day mean demand change vs preceding seven days:', 'N/A — two complete consecutive windows required' if growth is None else f'{growth:+.2f}%')
            selected=window(history[region],end,days)
            if selected:
                if days<=30:
                    # Plot only contiguous observations; explicit gaps remain null.
                    df=pd.DataFrame(selected)
                    df['UTC hour']=pd.to_datetime(df['period'],format='%Y-%m-%dT%H',utc=True)
                    grid=pd.date_range(start,end,freq='h')
                    chart=df.set_index('UTC hour')['demand_mwh'].reindex(grid).rename('Mean demand (MW)')
                    chart.index.name='UTC hour'
                    import altair as alt
                    chart_frame=chart.rename_axis('UTC hour').reset_index()
                    chart_frame['Segment']=chart_frame['Mean demand (MW)'].isna().cumsum()
                    chart_frame=chart_frame.dropna(subset=['Mean demand (MW)'])
                    chart_frame['UTC label']=chart_frame['UTC hour'].dt.strftime('%Y-%m-%d %H:%M')
                    st.altair_chart(alt.Chart(chart_frame).mark_line(point=True).encode(
                        x=alt.X('UTC hour:T',scale=alt.Scale(type='utc'),title='UTC hour ending'),
                        y=alt.Y('Mean demand (MW):Q',title='Hourly mean demand (MW)'),
                        detail='Segment:N',tooltip=[alt.Tooltip('UTC label:N',title='Publisher hour (UTC)'), 'Mean demand (MW):Q']
                    ),width='stretch')
                    st.caption('Missing hours remain null. The plotted values are hourly averages, not instantaneous ramps.')
                else:
                    daily=calendar_groups(selected,start,end,'day')
                    st.bar_chart(pd.DataFrame(daily).set_index('Period')[['Mean MW']],x_label='UTC interval-start date',y_label='Observed daily mean (MW)')
                    st.caption('Long windows use daily averages for visualization. Incomplete UTC days use observed hours only; blank days have no observations. Hourly peaks and ramps remain in the comparison table.')
                with st.expander('Hourly source observations'):
                    show_df(selected); dl('eia_historical_hourly',selected)
            st.subheader('Regional comparison')
            comparison=[{'Region':r,**metrics(history[r],end,days)} for r in REGIONS]
            show_df(comparison); dl('eia_historical_comparison',comparison)
            st.caption('Peak and load factor are based on observed hours; hourly changes use only adjacent available hours. EIA demand is not a measure of available transmission capacity, congestion, or interconnection feasibility.')
            st.subheader('Calendar and seasonal demand')
            st.caption('Groups use the UTC start of each hourly interval. Expected hours are clipped to the selected window; first/last calendar periods may be partial. All energy and percentiles are observed-only.')
            monthly=calendar_groups(selected,start,end,'month')
            seasonal=calendar_groups(selected,start,end,'season')
            clock_profile=calendar_groups(selected,start,end,'hour')
            if selected:
                st.bar_chart(pd.DataFrame(monthly).set_index('Period')[['Mean MW','Peak MW']],x_label='UTC month',y_label='Observed demand (MW)')
            show_df(monthly); dl('eia_monthly_summary',monthly)
            st.caption('P95 is the interpolated 95th percentile of observed hourly mean demand, not a forecast or instantaneous peak.')
            with st.expander('Seasonal demand (DJF / MAM / JJA / SON)'):
                show_df(seasonal); dl('eia_seasonal_summary',seasonal)
                st.caption('Winter uses the January year, including December of the preceding year. Seasons may be partial at the window boundaries.')
            with st.expander('Average hourly demand profile (UTC)'):
                if selected:
                    st.line_chart(pd.DataFrame(clock_profile).set_index('Period')[['Mean MW']],x_label='UTC interval-start hour',y_label='Observed mean MW')
                show_df(clock_profile); dl('eia_hourly_profile',clock_profile)
                st.caption('UTC hours are not local market or tariff hours. Regional profiles do not determine project POI availability.')

    except (ValueError, TypeError, KeyError, OSError) as exc:
        st.error('Historical data validation failed. Review the archive before using these results.')
elif page=='Grid & renewable intelligence':
    show_grid_intelligence()
elif page=='Price & congestion intelligence':
    st.header('Price & congestion intelligence')
    st.caption('Hourly MISO price screening · USD/MWh · user-authorized source files only. No automatic MISO price collection, inferred nodal prices or investment forecast.')
    st.markdown('[MISO Market Reports](https://www.misoenergy.org/markets-and-operations/real-time--market-data/market-reports/) · [Pricing API](https://data-exchange.misoenergy.org/product) · [Access and use terms](https://www.misoenergy.org/meet-miso/legal-and-privacy/)')
    st.info('The EIA demand key does not provide MISO LMP. This offline price module has not been connected to the separate MISO Pricing API. Only use files you are permitted to process on this hosting service; never upload restricted or confidential material.')
    mode=st.radio('Price data input',['Choose data source','Synthetic demonstration','Authorized normalized CSV','Authorized daily wide CSV'])
    st.download_button('Download synthetic CSV template (not MISO data)',prices.synthetic_csv(),'SRII_SYNTHETIC_HOURLY_PRICES.csv','text/csv',key='price_template')
    rows=[]
    reference=''
    try:
        if mode=='Synthetic demonstration':
            reference='Artificial demonstration only — no actual market data'
            st.warning('SYNTHETIC DEMONSTRATION — numbers are fabricated for testing; not real prices, historical evidence or expected revenue.')
            rows=prices.parse_normalized(prices.synthetic_csv())
            for r in rows: r['source_format']='synthetic demonstration (not actual market data)'
        elif mode!='Choose data source':
            allowed=st.checkbox('I have permission to process the selected price data on this hosting service. No confidential or restricted material.')
            if allowed:
                reference=st.text_input('Source reference (public report/authorized export title and date; no credentials)')
                if mode=='Authorized normalized CSV':
                    st.caption('Required columns: period_utc, node, market, lmp_usd_mwh. Optional: mec_usd_mwh, mcc_usd_mwh, mlc_usd_mwh. Explicit UTC hour-ending timestamps, USD/MWh, hourly series only.')
                    st.caption('Market codes: '+', '.join(prices.MARKETS))
                    uploads=st.file_uploader('Upload normalized price CSV files',type=['csv'],accept_multiple_files=True,key='price_csv')
                    if uploads and reference.strip():
                        if len(uploads)>30 or sum(x.size for x in uploads)>prices.MAX_BYTES:
                            raise ValueError('Maximum 30 files and 10 MB total.')
                        rows=prices.merge(*(prices.parse_normalized(x.getvalue()) for x in uploads))
                else:
                    st.caption('Recognized daily wide format only: Node, Type, Value, HE1–HE24. Confirm the published market date, market series and fixed EST hour-ending convention; unsupported layouts must be normalized.')
                    d1,d2,d3=st.columns(3)
                    market_day=d1.date_input('Published market date',value=None)
                    market_type=d2.selectbox('Reported market series',prices.MARKETS)
                    source_node=d3.text_input('Exact pricing node from report')
                    confirmed=st.checkbox('Report uses fixed EST (UTC−05:00) hour endings HE1–HE24 and USD/MWh.')
                    uploaded=st.file_uploader('Upload authorized single-day wide CSV',type=['csv'],key='price_wide')
                    if uploaded and reference.strip() and market_day and source_node.strip() and confirmed:
                        rows=prices.parse_daily_wide(uploaded.getvalue(),market_day,market_type,source_node,confirmed)
                if not reference.strip():
                    st.caption('Enter the source reference before analyzing an upload.')
        if rows:
            if mode!='Synthetic demonstration' and any(r['node']=='SYNTHETIC_TEST_NODE' for r in rows):
                st.warning('The imported file contains the synthetic demonstration node. Do not treat it as actual market data.')
            st.caption('Source declaration: '+reference+' · User-supplied provenance (not independently authenticated). Uploaded price files are not committed to GitHub or placed in a shared app cache.')
            st.subheader('Hourly price analysis')
            node=st.selectbox('Pricing location',sorted({r['node'] for r in rows}))
            market=st.selectbox('Market series (separate settlements)',sorted({r['market'] for r in rows if r['node']==node}))
            selected=prices.select(rows,node,market)
            stats=prices.price_summary(selected)
            st.write(f"Observed publisher hours (UTC): {selected[0]['period_utc']} to {selected[-1]['period_utc']}")
            if stats['missing_hours']:
                st.warning('Missing price hours within the observed span. Statistics are observed-only; dispatch replay is blocked.')
            cols=st.columns(4)
            for col,k,title in zip(cols,['mean_usd_mwh','p95_usd_mwh','negative_hours','coverage_pct'],['Mean $/MWh','P95 $/MWh','Negative hours','Coverage %']):
                col.metric(title,f"{stats[k]:,.2f}" if k!='negative_hours' else str(stats[k]))
            frame=pd.DataFrame(selected)
            frame['UTC hour ending']=pd.to_datetime(frame.period_utc,utc=True)
            if stats['expected_hours']<=prices.MAX_HOURS:
                if len(selected)<=744:
                    # Scatter by timestamp; no line may imply interpolation across missing hours.
                    import altair as alt
                    st.altair_chart(alt.Chart(frame[['UTC hour ending','period_utc','lmp_usd_mwh']]).mark_point(size=25,filled=True).encode(
                        x=alt.X('UTC hour ending:T',scale=alt.Scale(type='utc'),title='UTC hour ending'),
                        y=alt.Y('lmp_usd_mwh:Q',title='LMP (USD/MWh)'),
                        tooltip=[alt.Tooltip('period_utc:N',title='UTC hour ending'),'lmp_usd_mwh:Q']),width='stretch')
                else:
                    st.caption('Long windows use monthly summaries below; hourly observations remain downloadable.')
                month=prices.monthly(selected)
                mf=pd.DataFrame(month).set_index('utc_interval_start_month')
                st.bar_chart(mf[['mean_usd_mwh']],x_label='UTC interval-start month',y_label='Observed mean LMP (USD/MWh)')
                show_df(month); dl('price_monthly_summary',month)
                st.caption('Monthly coverage is clipped to the first and last observed timestamps. Missing months inside that span remain explicit; outside-span completeness is unknown.')
            else:
                st.info('Monthly visualization and replay support at most 366 days per series. Split longer exports into explicit analysis windows.')
            show_df([stats]); dl('price_summary',[stats])
            with st.expander('Hourly data and source hashes'):
                show_df(selected); dl('price_hourly_with_source_hash',selected)
            st.subheader('Reported price components')
            st.caption('LMP = MEC (energy) + MCC (congestion) + MLC (loss). Components absent from the source are not inferred. Full reported components must reconcile within an internal $0.031/MWh rounding tolerance.')
            threshold=st.number_input('Absolute MCC screening threshold (USD/MWh; illustrative)',min_value=0.0,value=10.0,step=1.0)
            components=prices.component_summary(selected,threshold)
            show_df(components); dl('price_component_summary',components)
            known_components=[k for k in prices.COMPONENTS if frame[k].notna().any()]
            if known_components and len(selected)<=744 and not stats['missing_hours'] and frame[known_components].notna().all().all():
                import altair as alt
                comp_frame=frame[['UTC hour ending','period_utc']+known_components].melt(id_vars=['UTC hour ending','period_utc'],var_name='component',value_name='USD per MWh')
                st.altair_chart(alt.Chart(comp_frame).mark_line().encode(
                    x=alt.X('UTC hour ending:T',scale=alt.Scale(type='utc'),title='UTC hour ending'),
                    y=alt.Y('USD per MWh:Q',title='Reported component (USD/MWh)'),
                    color='component:N',tooltip=['period_utc:N','component:N','USD per MWh:Q']),width='stretch')
            if not known_components: st.info('No reported MEC/MCC/MLC data. Congestion and losses cannot be quantified from LMP alone.')
            st.caption('MCC is a pricing component, not proof of constraint loading, curtailment or POI transfer capacity. The screening threshold is not a MISO requirement.')
            spread=prices.compare_da_rt(rows,node)
            st.subheader('Matched day-ahead / final real-time comparison')
            st.caption('RT final minus DA ex-post at the same node and UTC publisher hour; not a trading strategy or double-counted settlement.')
            if spread:
                st.metric('Matched hours',len(spread)); show_df(spread); dl('price_da_rt_matched',spread)
            else: st.info('Upload both DA_EX_POST and RT_FINAL hourly observations for this node to compare exact matched hours.')
            st.subheader('Illustrative grid-connected BESS energy replay')
            st.caption('Single-market price-taking threshold replay; defaults are illustrative, not project requirements. No ancillary revenues, DA/RT co-optimization, network charges, CAPEX, taxes, availability, auxiliary demand or degradation model. Replay uses realized same-hour prices, which may not be known before actual dispatch. It is not an executable trading backtest or dispatch recommendation.')
            with st.form('price_replay_config'):
                c1,c2,c3=st.columns(3)
                e=c1.number_input('Nominal DC energy (MWh)',min_value=0.1,value=200.0)
                ch=c2.number_input('Charge rating at POI (MW)',min_value=0.0,value=100.0)
                dis=c3.number_input('Discharge rating at POI (MW)',min_value=0.0,value=100.0)
                imp=c1.number_input('Import limit (MW)',min_value=0.0,value=100.0)
                exp=c2.number_input('Export limit (MW)',min_value=0.0,value=100.0)
                sm=c1.number_input('Minimum SOC (%)',min_value=0.0,max_value=100.0,value=10.0)
                sx=c2.number_input('Maximum SOC (%)',min_value=0.0,max_value=100.0,value=90.0)
                si=c3.number_input('Initial / terminal SOC (%)',min_value=0.0,max_value=100.0,value=10.0)
                ec=c1.number_input('Charge efficiency (%)',min_value=0.1,max_value=100.0,value=95.0)
                ed=c2.number_input('Discharge efficiency (%)',min_value=0.1,max_value=100.0,value=95.0)
                buy=c1.number_input('Charge threshold (USD/MWh)',value=15.0)
                sell=c2.number_input('Discharge threshold (USD/MWh)',value=55.0)
                fee=c1.number_input('Illustrative fee ($/MWh AC throughput)',min_value=0.0,value=0.0)
                wear=c2.number_input('Illustrative wear proxy ($/MWh discharged AC)',min_value=0.0,value=0.0)
                st.caption('Replay enforces equal initial and final SOC; terminal feasibility can force charge/discharge regardless of thresholds. It does not optimize thresholds or inspect subsequent prices; realized same-hour prices are retrospective.')
                go=st.form_submit_button('Run illustrative replay')
            if go:
                cfg=ReplayConfig(e,ch,dis,imp,exp,sm/100,sx/100,si/100,ec/100,ed/100,buy,sell,fee,wear)
                result,trace=replay(selected,cfg)
                st.success('Replay energy balance, SOC and import/export constraint checks passed.')
                a,b,c=st.columns(3)
                a.metric('Energy-only gross margin (USD)',f"{result['gross_energy_margin_usd']:,.2f}")
                b.metric('Margin after entered proxies (USD)',f"{result['net_screening_margin_usd']:,.2f}")
                c.metric('AC discharged energy (MWh)',f"{result['discharged_ac_mwh']:,.2f}")
                show_df([result])
                st.line_chart(pd.DataFrame(trace[:168]).set_index('period_utc')[['soc_pct']])
                st.caption('SOC preview: first 168 hours (or all if shorter). Download every interval for full-year verification.')
                st.download_button('Download price BESS replay intervals',csv_bytes(trace),'price_bess_replay_intervals.csv','text/csv',key='price_bess_replay_intervals',on_click='ignore')
                report_payload={'version':__version__,'source_mode':mode,'declared_reference':reference,
                                'source_sha256':sorted({r['source_sha256'] for r in selected}),
                                'node':node,'market':market,'first_hour_utc':selected[0]['period_utc'],
                                'last_hour_utc':selected[-1]['period_utc'],'config':asdict(cfg),'summary':result,
                                'limitations':'Illustrative retrospective single-market threshold replay using realized same-hour prices; not investment guidance, market settlement or actual profit.'}
                st.download_button('Download replay assumptions and QA (JSON)',json.dumps(report_payload,indent=2,allow_nan=False),'srii_replay_screening.json','application/json',on_click='ignore')
    except (ValueError,TypeError,KeyError,OSError) as exc:
        st.error(str(exc))
elif page=='Knowledge & review':
    st.header('Controlled knowledge & review'); book,rules=read_rules(); st.write(book['status']); st.write('Revision:',book['revision']); st.markdown('[Official BPM-033 source]('+book['url']+')'); show_df(rules)
    st.subheader('US research catalog — not regulatory requirements')
    catalog=read(DATA/'research_catalog.json',[]); evidence=read(DATA/'research_evidence.json',[])
    region=st.selectbox('Research jurisdiction',['All']+sorted({c['region'] for c in catalog}))
    sources=read(DATA/'sources.json',[]); topics=catalog_rows(catalog,sources,evidence,region)
    show_df(topics); dl('research_catalog',topics)
    for c in catalog:
        if c['id'] not in {t['topic_id'] for t in topics}: continue
        with st.expander(c['id']+' · '+c['topic']):
            st.write(c['task'])
            for ref in c['references']: st.markdown(f"[{ref['title']}]({ref['url']}) — link researched {ref['checked']}; not a verified requirement")
            for source in sources:
                if source['id'] in c['source_ids']: st.markdown(f"[{source['id']}]({source['url']})")
    st.subheader('Candidate evidence register')
    if not evidence: st.info('No candidate findings registered. Add public evidence locally using the documented research CLI.')
    else: show_df(evidence); dl('research_evidence',evidence)
    st.caption('Evidence checked is a maintainer disposition, not activation. Never commit confidential documents or project information.')
    st.subheader('Maintainer review workflow'); st.write('Review candidate changes in source documents. Record a disposition locally, then commit the review register. Changes never overwrite rules automatically. For an approved rule change, edit the controlled JSON, bump revision, rebuild SQLite, run tests, and submit a reviewed Git commit.')
    st.code('python -m srii.review EVENT_ID --reviewer "Engineer" --decision "Rule change required" --note "Verified source; assess applicability"\npython -m srii.knowledge\npython -m pytest -q',language='bash')
    st.json(read(DATA/'reviews.json',{}))
else:
    st.header('Deployment & limitations'); st.markdown((Path(__file__).parent/'README.md').read_text(encoding='utf-8'))
