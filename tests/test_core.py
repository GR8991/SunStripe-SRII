import math,json,csv,io
from dataclasses import replace
import pytest
from srii.engineering import Project, electrical,battery,ramp_step,dispatch,renewable_dispatch
from srii.knowledge import read_rules,assessment,initialize
from srii.reporting import report,markdown,csv_bytes
from srii.scanner import scan,extract,digest
from srii.review import record

def test_benchmark():
    p=Project(); e=electrical(p); b=battery(p)
    assert [x['net_mw'] for x in e]==[400,500,600]
    assert e[1]['mva']==pytest.approx(526.315789)
    assert e[1]['hv_a']==pytest.approx(880.767,rel=.001)
    assert e[2]['n1_loading_pct']==pytest.approx(93.56725)
    assert not e[2]['poi_limit_ok']; assert b['usable_ac_mwh']==pytest.approx(171)
    assert b['usable_duration_h']==pytest.approx(1.71)
    assert b['full_power_q_mvar']==pytest.approx(32.8684,rel=.001)
@pytest.mark.parametrize('step,expected,ok',[(100,2.77777778,True),(-100,2.77777778,True),(150,6.25,False),(0,0,True)])
def test_ramp(step,expected,ok):
    r=ramp_step(Project(),step,30); assert r['required_ac_mwh']==pytest.approx(expected); assert r['ideal_feasible']==ok
@pytest.mark.parametrize('kwargs',[{'pf':0},{'soc_min':.8},{'eta_charge':0},{'bess_mw':200},{'bess_mwh':0},{'poi_kv':0},{'it_mw':501},{'load_mw':float('nan')},{'transformers':0}])
def test_invalid(kwargs):
    with pytest.raises(ValueError): replace(Project(),**kwargs).validate()
def test_classification():
    p=replace(Project(),coordinated='Yes',it_mw=350)
    rows,_=assessment(p); assert all(r['screening']=='Candidate applicable' for r in rows)
    assert all('unverified' in r['authority_status'] for r in rows)
    rows,_=assessment(replace(p,load_mw=49,it_mw=25)); assert all(r['screening']=='Threshold/scope not met' for r in rows)
    rows,_=assessment(replace(p,load_mw=50,it_mw=25)); assert all(r['screening']=='Candidate applicable' for r in rows)
    rows,_=assessment(replace(p,it_mw=None)); assert rows[1]['screening']=='Insufficient classification data'
    assert assessment(replace(p,region='ERCOT'))[0]==[]
def test_zero_bess():
    p=replace(Project(),bess_mw=0,bess_mwh=0,pcs_mva=0)
    assert battery(p)['usable_duration_h'] is None
    assert dispatch(p,[600],[0],1)[0]['import_excess_mw']==100

def test_chronological_invariants():
    p=Project(); load=[300,400,250,500,650,0]*100; gen=[0]*len(load)
    rows=dispatch(p,load,gen,1)
    for r in rows:
        assert 5-1e-8<=r['soc_pct']<=95+1e-8; assert abs(r['bess_mw'])<=100+1e-8; assert abs(r['energy_balance_error_mwh'])<1e-8
        assert r['grid_mw']==pytest.approx(r['load_mw']-r['bess_mw'])
    assert any(r['import_excess_mw']>0 for r in rows); assert any((r['ramp_excess_mw_min'] or 0)>0 for r in rows)
def test_soc_limits():
    p=replace(Project(),soc_initial=.05)
    r=dispatch(p,[600],[0],60)[0]; assert r['bess_mw']==0; assert r['grid_mw']==600
    p=replace(Project(),soc_initial=.95); assert not ramp_step(p,-10,30)['energy_ok']
def test_renewable():
    p=replace(Project(),export_limit_mw=100,soc_initial=.05)
    rows=renewable_dispatch(p,[150,150,25,0,200]*10,1)
    assert all(-1e-8<=r['export_mw']<=100+1e-8 for r in rows)
    assert all(abs(r['energy_balance_error_mwh'])<1e-8 for r in rows)
    assert all(abs(r['ac_balance_error_mw'])<1e-8 for r in rows)
    assert all(5-1e-8<=r['soc_pct']<=95+1e-8 for r in rows)
    assert sum(r['curtailed_mw'] for r in rows)<=sum(r['baseline_curtailed_mw'] for r in rows)
def test_report_deterministic():
    r=report(Project()); assert r==report(Project()); assert len(r['assessment_sha256'])==64; assert 'not demonstrated' in markdown(r); assert csv_bytes(r['electrical']).startswith(b'mode,')
    rows=r['regulatory_screening']; exported=list(csv.DictReader(io.StringIO(csv_bytes(rows).decode())))
    assert len(exported)==len(rows)
    assert all(record['timing']==str(row.get('timing','')) for record,row in zip(exported,rows))
    assert csv_bytes([])==b''
def test_database():
    book,rules=read_rules(); assert len(rules)==10; assert book['revision']=='2026-12-16-p0'
def test_scanner_change_error():
    s={'id':'demo','region':'MISO','category':'Test','url':'https://example.com'}
    def f(t): return lambda _: (digest(t),t,[])
    a,e=scan([s],{},[],f('baseline'),0); assert len(e)==1 and a['demo']['status']=='Baseline'
    a,e=scan([s],a,e,f('baseline'),0); assert len(e)==1 and a['demo']['status']=='Unchanged'
    a,e=scan([s],a,e,f('changed'),0); assert len(e)==2 and e[-1]['kind']=='Changed'
    def bad(_): raise TimeoutError('offline')
    a,e=scan([s],a,e,bad,0); assert a['demo']['status']=='Error' and a['demo']['sha256']==digest('changed') and len(e)==2

def test_extract():
    raw=b'<html><main>Market data and battery storage interconnection reliability requirements for public analysis. <a href="/ramp.pdf">Ramp requirement</a></main></html>'
    sha,text,links=extract(raw,'https://example.com','text/html'); assert len(sha)==64; assert links==[('https://example.com/ramp.pdf','Ramp requirement')]
def test_review(tmp_path):
    path=tmp_path/'reviews.json'; record('abc','Engineer','Rule change required','Check tariff',path); assert json.loads(path.read_text())['abc']['decision']=='Rule change required'
    with pytest.raises(ValueError): record('abc','','Dismissed','',path)

def test_market_parse():
    from srii.market import parse
    row={'respondent':'MISO','type':'D','period':'2026-12-15T12','value':'95000','value-units':'megawatthours'}
    assert parse({'response':{'data':[row,row]}},'MISO')==[{'period':'2026-12-15T12','region':'MISO','demand_mwh':95000.,'unit':'MWh per hour'}]
    with pytest.raises(ValueError): parse({'response':{'data':[{**row,'value-units':'USD'}]}},'MISO')

def test_scanner_endpoint_change_and_legacy_baseline():
    s={'id':'demo','region':'MISO','category':'Test','url':'https://example.com/new'}
    f=lambda _: (digest('same'),'same',[])
    for old in ({'sha256':digest('same')},{'sha256':digest('same'),'url':'https://example.com/old'}):
        a,e=scan([s],{'demo':old},[],f,0)
        assert a['demo']['status']=='Baseline' and a['demo']['url']==s['url']
        assert e[0]['old_sha256'] is None
        a,e=scan([s],a,e,f,0)
        assert a['demo']['status']=='Unchanged' and len(e)==1


def test_extract_access_challenge():
    raw=b'<html><main>Access Denied. You do not have permission to access this website. Please contact your administrator or network provider.</main></html>'
    with pytest.raises(ValueError,match='Access restricted'): extract(raw,'https://example.com','text/html')
