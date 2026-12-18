"""Synthetic EIA archive tests: no external calls or private data."""
import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from srii.market_history import archive, read_history, metrics, weekly_growth, check, REGIONS


class MarketHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)

    def snapshot(self, periods, stamp='2026-02-02T00:00:00+00:00', status='Success', regions=('MISO',)):
        state = {r: {'status':status, 'last_success':stamp, 'checked_at':stamp,
                     'rows':[{'period':p, 'region':r, 'demand_mwh':v, 'unit':'MWh per hour'}
                             for p,v in periods]} for r in regions}
        (self.data/'market.json').write_text(json.dumps(state))

    def test_empty(self):
        self.assertEqual(archive(self.data),0)
        self.assertTrue(all(not v for v in read_history(self.data).values()))

    def test_overlapping_runs_and_month_boundary(self):
        self.snapshot([('2026-01-31T23',100),('2026-02-01T00',101)])
        self.assertEqual(archive(self.data),2)
        self.assertEqual(archive(self.data),0)
        self.snapshot([('2026-02-01T00',101),('2026-02-01T01',102)],'2026-02-02T01:00:00+00:00')
        self.assertEqual(archive(self.data),1)
        self.assertEqual(len(read_history(self.data)['MISO']),3)
        self.assertEqual(len(list((self.data/'eia_history/MISO').glob('*.csv'))),2)

    def test_revision_and_stale_retrieval(self):
        self.snapshot([('2026-02-01T00',100)])
        archive(self.data)
        self.snapshot([('2026-02-01T00',105)],'2026-02-02T01:00:00+00:00')
        self.assertEqual(archive(self.data),1)
        row=read_history(self.data)['MISO'][0]
        self.assertEqual((row['revision'],row['demand_mwh']),(2,105))
        with (self.data/'eia_history/MISO/2026-02.csv').open() as f:
            self.assertEqual(len(list(csv.DictReader(f))),2)
        self.snapshot([('2026-02-01T00',100)])
        self.assertEqual(archive(self.data),0)
        self.assertEqual(read_history(self.data)['MISO'][0]['demand_mwh'],105)

    def test_same_timestamp_conflict(self):
        self.snapshot([('2026-02-01T00',100)])
        archive(self.data)
        self.snapshot([('2026-02-01T00',110)])
        with self.assertRaises(ValueError): archive(self.data)
        self.assertEqual(read_history(self.data)['MISO'][0]['demand_mwh'],100)

    def test_failed_retrieval_retains_confirmed_data(self):
        self.snapshot([('2026-02-01T00',100)],status='Error')
        self.assertEqual(archive(self.data),1)
        self.assertFalse(check(self.data))

    def test_bad_input_no_writes(self):
        for periods in [[('2026-02-01T00',-1)], [('2026-02-01T00:00',100)],
                        [('2026-02-01T00',100),('2026-02-01T00',101)],
                        [('2026-02-03T00',100)], [('2026-02-01T00',float('nan'))]]:
            with self.subTest(periods=periods):
                self.snapshot(periods)
                with self.assertRaises(ValueError): archive(self.data)
                self.assertFalse((self.data/'eia_history').exists())

    def test_corrupt_partition_not_overwritten(self):
        self.snapshot([('2026-02-01T00',100)])
        archive(self.data)
        path=self.data/'eia_history/MISO/2026-02.csv'
        path.write_text('broken\n')
        with self.assertRaises(ValueError): archive(self.data)
        self.assertEqual(path.read_text(),'broken\n')

    def test_observed_metrics_and_gap(self):
        self.snapshot([('2026-02-01T00',100),('2026-02-01T01',120),('2026-02-01T03',10)])
        archive(self.data)
        result=metrics(read_history(self.data)['MISO'],datetime(2026,2,1,3,tzinfo=timezone.utc),1)
        self.assertEqual(result['Observed hours'],3)
        self.assertEqual(result['Missing hours'],21)
        self.assertEqual(result['Observed MWh'],230)
        self.assertEqual(result['Peak MW'],120)
        self.assertAlmostEqual(result['Mean MW'],230/3)
        self.assertAlmostEqual(result['Load factor %'],100*(230/3)/120)
        self.assertEqual(result['Max increase MW/h'],20)
        self.assertEqual(result['Max decrease MW/h'],0)
        self.assertEqual(result['Coverage %'],12.5)

    def test_weekly_growth(self):
        start=datetime(2026,1,1,tzinfo=timezone.utc)
        pairs=[((start+timedelta(hours=i)).strftime('%Y-%m-%dT%H'),100 if i<168 else 120) for i in range(336)]
        self.snapshot(pairs)
        archive(self.data)
        rows=read_history(self.data)['MISO']
        end=start+timedelta(hours=335)
        self.assertAlmostEqual(weekly_growth(rows,end),20)
        self.assertIsNone(weekly_growth(rows[:-1],end))

    def test_check_all_regions(self):
        self.snapshot([('2026-02-01T00',100)],regions=REGIONS)
        self.assertEqual(archive(self.data),7)
        self.assertTrue(check(self.data))
        self.snapshot([('2026-02-01T00',100)],regions=('MISO',))
        self.assertFalse(check(self.data))

    def test_no_observations(self):
        result=metrics([],datetime(2026,2,1,tzinfo=timezone.utc),7)
        self.assertEqual(result['Missing hours'],168)
        self.assertIsNone(result['Mean MW'])
        self.assertIsNone(result['Observed MWh'])
        self.assertIsNone(result['Load factor %'])


if __name__=='__main__':
    unittest.main()
