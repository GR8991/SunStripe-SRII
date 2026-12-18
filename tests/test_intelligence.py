"""Dependency-free regression tests (also collected by pytest)."""
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from srii.intelligence import select_sources, source_health, market_summary, classify_error
from srii.research import catalog_rows, add, decide
from srii.knowledge import DATA, read_rules
from srii.engineering import Project
from srii.reporting import report

NOW=datetime(2026,12,18,12,tzinfo=timezone.utc)
S={'id':'s1','region':'MISO','category':'Regulatory','url':'https://example.com/doc','scheduled_enabled':False}
BASE={'url':S['url'],'status':'Unchanged','last_success':'2026-12-18T10:00:00+00:00'}

class IntelligenceTests(unittest.TestCase):
    def test_scheduled_requires_boolean_opt_in(self):
        self.assertEqual(select_sources([S],scheduled=True),[])
        self.assertEqual(select_sources([{**S,'scheduled_enabled':'true'}],scheduled=True),[])
        self.assertEqual(select_sources([{**S,'scheduled_enabled':True}],scheduled=True)[0]['id'],'s1')
    def test_unknown_and_conflicting_source_selection(self):
        with self.assertRaises(ValueError): select_sources([S],['missing'])
        with self.assertRaises(ValueError): select_sources([S],['s1'],True)
        with self.assertRaises(ValueError): select_sources([S,S])
    def test_health_current_and_stale(self):
        self.assertEqual(source_health([S],{'s1':BASE},current=NOW)[0]['health'],'Current observation')
        self.assertEqual(source_health([S],{'s1':{**BASE,'last_success':'2026-12-15T00:00:00+00:00'}},current=NOW)[0]['health'],'Stale observation')
    def test_health_legacy_changed_and_never(self):
        self.assertEqual(source_health([S],{},current=NOW)[0]['health'],'Not scanned')
        self.assertEqual(source_health([S],{'s1':{**BASE,'url':None}},current=NOW)[0]['health'],'Legacy baseline')
        self.assertEqual(source_health([S],{'s1':{**BASE,'url':'https://example.com/old'}},current=NOW)[0]['health'],'Endpoint changed')
        self.assertEqual(source_health([S],{'s1':{**BASE,'last_success':'2026-12-19T00:00:00+00:00'}},current=NOW)[0]['health'],'Timestamp invalid')
    def test_failure_retains_last_success(self):
        r=source_health([S],{'s1':{**BASE,'status':'Error','error':'403 Client Error'}},current=NOW)[0]
        self.assertEqual(r['health'],'Access restricted')
        self.assertEqual(r['age_hours'],2)
        self.assertEqual(r['last_success'],BASE['last_success'])
        self.assertEqual(classify_error('Redirect'), 'Redirect review')
        self.assertEqual(classify_error('no',429), 'Rate limited')
        self.assertEqual(classify_error('Empty or nonextractable document'), 'Extraction review')
    def test_review_count(self):
        events=[{'source_id':'s1','event_id':'a'},{'source_id':'s1','event_id':'b'}]
        self.assertEqual(source_health([S],{},events,{'a':{}},NOW)[0]['pending_reviews'],1)
    def test_market_gap_and_stale(self):
        rows=[{'period':'2026-12-18T08','region':'MISO','demand_mwh':50000,'unit':'MWh per hour'},
              {'period':'2026-12-18T10','region':'MISO','demand_mwh':60000,'unit':'MWh per hour'}]
        entry={'status':'Success','last_success':BASE['last_success'],'rows':rows}
        m=market_summary('MISO',entry,NOW)
        self.assertEqual((m['count'],m['missing_hours'],m['mean_mwh'],m['peak_mwh'],m['observation_sum_mwh']),(2,1,55000,60000,110000))
        self.assertEqual(m['status'],'Recently retrieved')
        self.assertEqual(market_summary('MISO',{**entry,'status':'Error'},NOW)['status'],'Fetch failed; retained observations')
        self.assertEqual(market_summary('MISO',{**entry,'last_success':'2026-12-15T01:00:00+00:00'},NOW)['status'],'Retrieval stale')
    def test_market_empty_and_bad_rows(self):
        self.assertIsNone(market_summary('MISO',{},NOW)['latest_mwh'])
        r={'period':'2026-12-18T08','region':'MISO','unit':'MWh per hour','demand_mwh':5}
        for rows in ([{**r,'demand_mwh':float('nan')}],[r,{**r,'demand_mwh':6}],[{**r,'unit':'USD'}]):
            self.assertEqual(market_summary('MISO',{'rows':rows},NOW)['status'],'Invalid observations; review data')
    def test_catalog_integrity(self):
        catalog=json.loads((DATA/'research_catalog.json').read_text())
        sources=json.loads((DATA/'sources.json').read_text())
        rows=catalog_rows(catalog,sources,[])
        self.assertEqual(len(rows),15)
        self.assertEqual(len({r['topic_id'] for r in rows}),len(rows))
        self.assertTrue(all('never an encoded requirement' in r['authority'] for r in rows))
        self.assertTrue(all(r['region'] in ('MISO','USA') for r in catalog_rows(catalog,sources,[],'MISO')))
        self.assertFalse(select_sources(sources,scheduled=True))
    def test_candidate_review_isolated_from_rulebook(self):
        with tempfile.TemporaryDirectory() as root:
            d=Path(root)
            (d/'research_catalog.json').write_text('[{"id":"topic"}]')
            (d/'research_evidence.json').write_text('[]')
            (d/'rules.json').write_text('unchanged')
            args=('topic','https://example.com/doc','Title','Rev 0','p. 1','2020-12-01','Paraphrased observation')
            r=add(*args,data_dir=d)
            self.assertEqual(r['status'],'Pending review')
            self.assertEqual(add(*args,data_dir=d),r)
            self.assertEqual(decide(r['id'],'Engineer','Evidence checked','Reviewed document',data_dir=d)['status'],'Evidence checked')
            with self.assertRaises(ValueError): decide(r['id'],'Engineer','Rejected','Again',data_dir=d)
            with self.assertRaises(ValueError): add(*('wrong',)+args[1:],data_dir=d)
            self.assertEqual((d/'rules.json').read_text(),'unchanged')
    def test_baseline_engine(self):
        r=report(Project())
        self.assertEqual(len(read_rules()[1]),10)
        self.assertAlmostEqual(r['battery']['usable_ac_mwh'],171)
        self.assertEqual([x['net_mw'] for x in r['electrical']],[400,500,600])
        self.assertFalse(r['electrical'][2]['poi_limit_ok'])
        self.assertEqual(r,report(Project()))

if __name__=='__main__': unittest.main()
