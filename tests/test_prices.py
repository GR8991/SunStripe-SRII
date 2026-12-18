"""Offline parser and chronological price QA, synthetic inputs only."""
import csv
import io
import unittest
from datetime import date, datetime, timedelta, timezone
from srii import prices as p


def blob(rows, fields=p.FIELDS):
    out=io.StringIO()
    w=csv.DictWriter(out,fieldnames=fields,lineterminator="\n")
    w.writeheader(); w.writerows(rows)
    return out.getvalue().encode()


def row(hour=1,lmp=10,node="TEST.NODE",market="DA_EX_POST",**kw):
    return dict(period_utc=f"2025-01-01T{hour:02}:00:00Z",node=node,market=market,lmp_usd_mwh=lmp,**kw)


def wide(lmp=10, mcc=-2, missing=False):
    out=io.StringIO()
    w=csv.writer(out,lineterminator="\n")
    w.writerow(["Synthetic report"])
    w.writerow(["Node","Type","Value"]+[f"HE {i}" for i in range(1,25)])
    w.writerow(["TEST.NODE","Hub","LMP"]+[lmp]*23+["" if missing else lmp])
    w.writerow(["TEST.NODE","Hub","MCC"]+[mcc]*24)
    return out.getvalue().encode()


class PriceTests(unittest.TestCase):
    def test_synthetic_demo(self):
        rows=p.parse_normalized(p.synthetic_csv())
        self.assertEqual(len(rows),336)
        self.assertEqual(len(p.compare_da_rt(rows,"SYNTHETIC_TEST_NODE")),168)
        da=p.select(rows,"SYNTHETIC_TEST_NODE","DA_EX_POST")
        self.assertEqual(p.price_summary(da)["coverage_pct"],100)
        self.assertGreater(p.price_summary(da)["negative_hours"],0)

    def test_valid_components_negative_prices(self):
        rows=p.parse_normalized(blob([row(lmp=-5,mec_usd_mwh=10,mcc_usd_mwh=-16,mlc_usd_mwh=1)]))
        self.assertEqual(rows[0]["lmp_usd_mwh"],-5)
        self.assertEqual(len(rows[0]["source_sha256"]),64)
        self.assertEqual(p.component_summary(rows,10)[1]["hours_abs_mcc_ge_threshold"],1)

    def test_component_reconciliation_rejects(self):
        with self.assertRaisesRegex(ValueError,"reconcile"):
            p.parse_normalized(blob([row(lmp=21,mec_usd_mwh=10,mcc_usd_mwh=5,mlc_usd_mwh=1)]))

    def test_missing_components_not_inferred(self):
        rows=p.parse_normalized(blob([row()]))
        self.assertIsNone(rows[0]["mec_usd_mwh"])
        self.assertEqual(p.component_summary(rows,10)[1]["missing_hours"],1)

    def test_utc_ambiguity_and_invalid_numeric(self):
        base=row()
        for v in ["2025-01-01T01:00","2025-01-01T01:00-05:00","2025-01-01T01:30Z"]:
            with self.subTest(v=v),self.assertRaises(ValueError):
                p.parse_normalized(blob([{**base,"period_utc":v}]))
        for v in ["NaN","inf","",">1","=1+2"]:
            with self.subTest(v=v),self.assertRaises(ValueError):
                p.parse_normalized(blob([{**base,"lmp_usd_mwh":v}]))

    def test_duplicates_conflict_market_separation(self):
        a=row()
        data=p.parse_normalized(blob([a,a,{**a,"market":"RT_FINAL","lmp_usd_mwh":20}]))
        self.assertEqual(len(data),2)
        with self.assertRaisesRegex(ValueError,"Conflicting"):
            p.parse_normalized(blob([a,{**a,"lmp_usd_mwh":20}]))

    def test_scope_and_header(self):
        with self.assertRaises(ValueError):
            p.parse_normalized(blob([row(market="RT_5MIN")]))
        with self.assertRaises(ValueError):
            p.parse_normalized(b"period_utc,node,market,lmp_usd_mwh,lmp_usd_mwh\n")
        with self.assertRaises(ValueError):
            p.parse_normalized(blob([row(node="=HYPERLINK")]))
        with self.assertRaises(ValueError):
            p.parse_normalized(b"\xffbad")

    def test_wide_fixed_est_and_midnight(self):
        r=p.parse_daily_wide(wide(),date(2025,7,1),"DA_EX_POST","TEST.NODE",True)
        self.assertEqual(len(r),24)
        self.assertEqual(r[0]["period_utc"],"2025-07-01T06:00:00Z")
        self.assertEqual(r[-1]["period_utc"],"2025-07-02T05:00:00Z")
        self.assertEqual(r[0]["mcc_usd_mwh"],-2)
        self.assertIsNone(r[0]["mec_usd_mwh"])
        self.assertEqual(len(p.parse_daily_wide(wide(missing=True),date(2025,7,1),"RT_FINAL","TEST.NODE",True)),23)

    def test_wide_confirmation_and_node(self):
        for node,flag in [("TEST.NODE",False),("OTHER",True)]:
            with self.assertRaises(ValueError):
                p.parse_daily_wide(wide(),date(2025,1,1),"DA_EX_POST",node,flag)

    def test_gap_and_percentile(self):
        rows=p.parse_normalized(blob([row(1,-10),row(3,90)]))
        s=p.price_summary(rows)
        self.assertEqual(s["missing_hours"],1)
        self.assertEqual(s["mean_usd_mwh"],40)
        self.assertEqual(s["p95_usd_mwh"],85)
        self.assertAlmostEqual(s["p95_p05_spread_usd_mwh"],90)
        self.assertEqual(s["negative_pct"],50)

    def test_monthly_window_includes_missing_month(self):
        a={**row(),"period_utc":"2025-02-01T00:00:00Z"}
        b={**row(),"period_utc":"2025-03-01T01:00:00Z"}
        m=p.monthly(p.parse_normalized(blob([a,b])))
        self.assertEqual([x["utc_interval_start_month"] for x in m],["2025-01","2025-02","2025-03"])
        self.assertEqual(m[1]["expected_hours"],672)
        self.assertEqual(m[1]["missing_hours"],672)
        self.assertIsNone(m[1]["mean_usd_mwh"])

    def test_da_rt_matches_only_same_node_hour_and_status(self):
        rows=p.parse_normalized(blob([row(1),row(1,20,market="RT_FINAL"),
            row(2,30,market="RT_FINAL"),row(1,30,node="OTHER",market="RT_FINAL"),
            row(1,50,market="RT_PRELIMINARY")]))
        r=p.compare_da_rt(rows,"TEST.NODE")
        self.assertEqual(len(r),1)
        self.assertEqual(r[0]["rt_minus_da_usd_mwh"],10)
