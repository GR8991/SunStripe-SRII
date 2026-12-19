import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime,timezone
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from srii.grid_data import CORE,REGIONS,cutoffs,hours,coverage,write_observations,status_path
from srii.grid_quality import evaluate, evaluate_region, missing_rows, verdict, render_summary, main


def fixture(days=7):
    a,b=cutoffs(days,datetime(2026,12,19,9,tzinfo=timezone.utc))
    periods=hours(a,b)
    rows={(p,s):{"value_mwh":1} for p in periods for s in CORE}
    return a,b,periods,rows


def receipt(rows,periods,fetched=None,errors=None):
    counts=coverage(rows,periods)
    fresh=counts.copy() if fetched is None else fetched
    errors=[] if errors is None else errors
    return dict(status="Success" if not errors and all(v==len(periods) for v in fresh.values()) else "Incomplete",
                archived_core_hours=counts,fetched_core_hours=fresh,errors=errors)


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.a,self.b,self.p,self.rows=fixture()

    def assess(self,item=None):
        return evaluate_region(self.rows,self.p,receipt(self.rows,self.p) if item is None else item)

    def test_complete(self):
        self.assertEqual(self.assess()["status"],"PASS")

    def test_minor_gap(self):
        del self.rows[self.p[0],"TI"]
        r=self.assess()
        self.assertEqual(r["status"],"WARNING")
        self.assertEqual(r["archived_missing_observations"],1)
        self.assertEqual(r["matched_hours"],167)
        self.assertEqual(r["longest_missing_hours"]["TI"],1)
        self.assertEqual(list(missing_rows(self.rows,self.p,"MISO")),
                         [{"region":"MISO","period":self.p[0],"missing_series":"TI"}])

    def test_per_series_floor(self):
        for p in self.p[:4]:
            del self.rows[p,"TI"]
        self.assertEqual(self.assess()["status"],"FAILED")

    def test_matched_floor_despite_individual_pass(self):
        for p,s in zip(self.p,CORE):
            del self.rows[p,s]
        r=self.assess()
        self.assertGreater(r["lowest_series_coverage_pct"],98)
        self.assertEqual(r["status"],"FAILED")

    def test_failed_requests_never_masked_by_full_archive(self):
        item=receipt(self.rows,self.p,errors=["EIA HTTP 403"])
        self.assertEqual(self.assess(item)["status"],"FAILED")

    def test_significant_latest_fetch_loss_not_masked(self):
        f={s:len(self.p) for s in CORE}
        f["TI"]-=4
        self.assertEqual(self.assess(receipt(self.rows,self.p,fetched=f))["status"],"FAILED")

    def test_minor_fetch_gap_existing_archive_full(self):
        f={s:len(self.p) for s in CORE}
        f["TI"]-=1
        self.assertEqual(self.assess(receipt(self.rows,self.p,fetched=f))["status"],"WARNING")

    def test_false_receipt(self):
        item=receipt(self.rows,self.p)
        item["archived_core_hours"]["TI"]-=1
        self.assertEqual(self.assess(item)["status"],"FAILED")

    def test_fetched_over_archive(self):
        del self.rows[self.p[0],"TI"]
        item=receipt(self.rows,self.p,fetched={s:len(self.p) for s in CORE})
        self.assertEqual(self.assess(item)["status"],"FAILED")

    def test_invalid_schema(self):
        item=receipt(self.rows,self.p)
        item["fetched_core_hours"]["D"]=True
        self.assertEqual(self.assess(item)["status"],"FAILED")
        item=receipt(self.rows,self.p)
        del item["errors"]
        self.assertEqual(self.assess(item)["status"],"FAILED")

    def test_status_inconsistent(self):
        item=receipt(self.rows,self.p)
        item["status"]="Incomplete"
        self.assertEqual(self.assess(item)["status"],"FAILED")

    def test_annual_reported_counts_replay(self):
        a,b,periods,full=fixture(365)
        missing=[{"TI":72},{"TI":96},{"NG":1,"TI":47,"F:SUN":1,"F:WND":1},{"TI":24},
                 {"TI":52},{"TI":96},{"TI":5}]
        total=0
        for region,miss in zip(REGIONS,missing):
            rows=full.copy()
            for s,count in miss.items():
                for p in periods[:count]:
                    rows.pop((p,s))
            v=evaluate_region(rows,periods,receipt(rows,periods))
            self.assertEqual(v["status"],"WARNING")
            total+=v["archived_missing_observations"]
        self.assertEqual(total,395)

    def test_real_archive_and_cli(self):
        with tempfile.TemporaryDirectory() as td:
            data=Path(td)
            statuses={}
            for r in REGIONS:
                rows=self.rows.copy()
                if r=="ISNE":
                    del rows[self.p[0],"TI"]
                write_observations(data,r,{k:v["value_mwh"] for k,v in rows.items()},"2026-12-19T09:00:00+00:00")
                statuses[r]=receipt(rows,self.p)
            body=dict(first=self.a,last=self.b,requested_hours=len(self.p),
                      checked_at_utc="2026-12-19T09:00:00+00:00",regions=statuses)
            status_path(data).write_text(json.dumps(body))
            report=evaluate(data)
            self.assertEqual(verdict(report),"WARNING")
            self.assertIn("WARNING",render_summary(report))
            with patch("srii.grid_quality.evaluate",return_value=report),redirect_stdout(StringIO()):
                self.assertEqual(main([]),0)
                self.assertEqual(main(["--strict"]),1)
            broken=json.loads(status_path(data).read_text())
            broken["requested_hours"]+=1
            status_path(data).write_text(json.dumps(broken))
            with self.assertRaises(ValueError):
                evaluate(data)
            with patch("srii.grid_quality.evaluate",side_effect=ValueError),redirect_stdout(StringIO()):
                self.assertEqual(main([]),1)


if __name__=="__main__":
    unittest.main()
