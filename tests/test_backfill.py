"""Synthetic tests for the manual EIA backfill and group metrics."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from srii import market_backfill as bf
from srii.market_history import HOUR, read_history
from srii.seasonal import calendar_groups, percentile

END = datetime(2026,2,1,0,tzinfo=timezone.utc)
STAMP = '2026-02-02T00:00:00+00:00'


def row(t,v,region='MISO'):
    return {'period':bf.label(t),'demand_mwh':v,'region':region}


def record(t,v,region='MISO',unit='megawatthours'):
    return {'period':bf.label(t),'value':v,'respondent':region,'type':'D','value-units':unit}


class BackfillTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data=Path(temp.name)
        for r in bf.REGIONS:
            bf.fill(self.data,r,{bf.label(END):100},STAMP)
        self.original=(self.data/'market.json')
        self.original.write_text('{"preserved":true}')
        self.now_patch=patch.object(bf.time,'sleep',lambda _:None)
        self.now_patch.start()
        self.addCleanup(self.now_patch.stop)

    def test_boundaries_and_chunk_sizes(self):
        start=END-HOUR*(365*24-1)
        parts=list(bf.chunks(start,END))
        self.assertEqual(len(parts),5)
        self.assertEqual(sum(len(bf.labels(a,b)) for a,b in parts),8760)
        for a,b in parts:
            self.assertLessEqual(len(bf.labels(a,b)),2160)
            q=bf.params('MISO',a,b)
            self.assertEqual(q['start'],bf.label(a-HOUR))
            self.assertEqual(q['end'],bf.label(b+HOUR))
            self.assertNotIn('api_key',q)

    def test_decode_padded_null_and_duplicate(self):
        a=END-HOUR
        raw=[record(a-HOUR,13),record(a,100),record(a,100),record(END,None),record(END+HOUR,15)]
        self.assertEqual(bf.decode({'response':{'total':str(len(raw)),'data':raw}},'MISO',a,END),{bf.label(a):100})

    def test_decode_rejects_bad_responses(self):
        for raw,total in [([record(END,1)],2),([record(END,1,'PJM')],1),
                          ([record(END,1,unit='MW')],1),([record(END,1),record(END,2)],2),
                          ([record(END+3*HOUR,1)],1)]:
            with self.subTest(raw=raw,total=total):
                with self.assertRaises(bf.BackfillError):
                    bf.decode({'response':{'total':total,'data':raw}},'MISO',END,END)

    def test_fill_does_not_revise_or_duplicate(self):
        path=self.data/'eia_history'/'MISO'/'2026-02.csv'
        old=path.read_bytes()
        self.assertEqual(bf.fill(self.data,'MISO',{bf.label(END):999},STAMP),0)
        self.assertEqual(path.read_bytes(),old)
        self.assertEqual(bf.fill(self.data,'MISO',{bf.label(END-HOUR):50},STAMP),1)
        self.assertEqual(bf.fill(self.data,'MISO',{bf.label(END-HOUR):60},STAMP),0)
        self.assertEqual(len(read_history(self.data)['MISO']),2)

    def test_30_day_backfill_and_idempotent_retry(self):
        calls=[]
        def fake(region,a,b,key):
            calls.append((region,a,b))
            return {x:500 for x in bf.labels(a,b)}
        result=bf.run(self.data,30,'dummy-key',fake,lambda:STAMP)
        self.assertEqual(result['status'],'Success')
        self.assertEqual(len(calls),7)
        self.assertTrue(bf.verify(self.data))
        self.assertTrue(all(v['observed_hours']==720 and v['added_hours']==719 for v in result['regions'].values()))
        self.assertEqual(self.original.read_text(),'{"preserved":true}')
        self.assertNotIn('dummy-key',(self.data/bf.STATUS).read_text())
        calls.clear()
        second=bf.run(self.data,30,'dummy-key',fake,lambda:STAMP)
        self.assertTrue(all(v['added_hours']==0 for v in second['regions'].values()))
        self.assertEqual(calls,[])

    def test_full_year_all_regions(self):
        calls=[]
        def fake(region,a,b,key):
            calls.append((region,a,b))
            return {p:1000 for p in bf.labels(a,b)}
        result=bf.run(self.data,365,'dummy-key',fake,lambda:STAMP)
        self.assertEqual(len(calls),35)
        self.assertEqual(result['status'],'Success')
        self.assertTrue(bf.verify(self.data))
        history=read_history(self.data)
        self.assertEqual(sum(map(len,history.values())),61320)
        self.assertTrue(all(len(v)==8760 for v in history.values()))

    def test_partial_and_auth_stop(self):
        calls=[]
        def fake(region,a,b,key):
            calls.append(region)
            raise bf.BackfillError('EIA HTTP 403')
        result=bf.run(self.data,30,'dummy-key',fake,lambda:STAMP)
        self.assertEqual(calls,['MISO'])
        self.assertEqual(result['status'],'Incomplete')
        self.assertFalse(bf.verify(self.data))
        self.assertTrue(all(v['observed_hours']==1 for v in result['regions'].values()))

    def test_missing_key_and_empty_archive(self):
        with self.assertRaises(bf.BackfillError):
            bf.run(self.data,30,'  ')
        with self.assertRaises(bf.BackfillError):
            bf.run(self.data/'missing',30,'dummy-key')

    def test_common_end_uses_lagging_region(self):
        bf.fill(self.data,'MISO',{bf.label(END+HOUR):150},STAMP)
        state=bf.run(self.data,30,'dummy-key',lambda *args:{},lambda:STAMP)
        self.assertEqual(state['end_utc'],bf.label(END))
        self.assertEqual(state['regions']['MISO']['observed_hours'],1)

    def test_gap_repair_only(self):
        bf.fill(self.data,'MISO',{bf.label(END-HOUR):200},STAMP)
        def fake(region,a,b,key):
            return {bf.label(END-HOUR):300}
        state=bf.run(self.data,30,'dummy-key',fake,lambda:STAMP)
        self.assertEqual(state['regions']['MISO']['added_hours'],0)
        self.assertEqual(state['regions']['PJM']['added_hours'],1)
        self.assertEqual(state['regions']['MISO']['missing_hours'],718)
        self.assertEqual(read_history(self.data)['MISO'][0]['demand_mwh'],200)

    def test_conflicting_partition_not_replaced(self):
        path=self.data/'eia_history'/'MISO'/'2026-02.csv'
        path.write_text('broken\n')
        with self.assertRaises(ValueError):
            bf.fill(self.data,'MISO',{bf.label(END+HOUR):100},STAMP)
        self.assertEqual(path.read_text(),'broken\n')


class SeasonalTests(unittest.TestCase):
    def test_midnight_belongs_to_previous_interval_month(self):
        rows=[row(END,100),row(END+HOUR,120)]
        groups=calendar_groups(rows,END,END+HOUR,'month')
        self.assertEqual([g['Period'] for g in groups],['2026-01','2026-02'])
        self.assertEqual([g['Mean MW'] for g in groups],[100,120])
        self.assertEqual([g['Coverage %'] for g in groups],[100,100])

    def test_gaps_and_percentile(self):
        t=END+HOUR
        groups=calendar_groups([row(t,100),row(t+2*HOUR,200)],t,t+3*HOUR,'month')
        g=groups[0]
        self.assertEqual(g['Expected hours'],4)
        self.assertEqual(g['Coverage %'],50)
        self.assertEqual(g['Observed MWh'],300)
        self.assertEqual(g['P95 MW'],195)
        self.assertEqual(g['Load factor %'],75)
        self.assertIsNone(percentile([],0.95))

    def test_empty_day_and_duplicate(self):
        t=END+HOUR
        self.assertIsNone(calendar_groups([],t,t,'day')[0]['Mean MW'])
        with self.assertRaises(ValueError):
            calendar_groups([row(t,1),row(t,2)],t,t,'month')

    def test_season_year_and_hour(self):
        t=datetime(2025,12,31,23,tzinfo=timezone.utc)
        rows=[row(t,10),row(t+HOUR,20),row(t+2*HOUR,30)]
        groups=calendar_groups(rows,t,t+2*HOUR,'season')
        self.assertEqual(groups[0]['Period'],'2026 Winter (DJF)')
        self.assertEqual(groups[0]['Mean MW'],20)
        self.assertEqual([g['Period'] for g in calendar_groups(rows,t,t+2*HOUR,'hour')],['00:00','22:00','23:00'])

    def test_annual_calendar_coverage(self):
        start=END-HOUR*(365*24-1)
        g=calendar_groups([],start,END,'month')
        self.assertEqual(sum(x['Expected hours'] for x in g),8760)
        self.assertTrue(all(x['Coverage %']==0 for x in g))
