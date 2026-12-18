"""Analytical and randomized checks for deterministic BESS price replay."""
import random
import unittest
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from srii.arbitrage import ReplayConfig,replay
from srii.prices import label

BASE=ReplayConfig(1,1,1,1,1,0,1,0,1,1,15,40,0,0)


def series(values):
    t=datetime(2025,1,1,1,tzinfo=timezone.utc)
    return [dict(period_utc=label(t+timedelta(hours=i)),node="SYNTHETIC",
                 market="DA_EX_POST",lmp_usd_mwh=p) for i,p in enumerate(values)]


class ReplayTests(unittest.TestCase):
    def test_known_energy_margin(self):
        s,r=replay(series([10,50]),BASE)
        self.assertAlmostEqual(s["charged_ac_mwh"],1)
        self.assertAlmostEqual(s["discharged_ac_mwh"],1)
        self.assertAlmostEqual(s["gross_energy_margin_usd"],40)
        self.assertEqual(s["final_dc_mwh"],0)
        self.assertEqual(s["equivalent_usable_discharge_cycles"],1)

    def test_negative_price_and_fees(self):
        c=replace(BASE,fee_usd_mwh=2,wear_usd_mwh_discharged=3)
        s,r=replay(series([-10,50]),c)
        self.assertEqual(s["charge_cost_usd"],-10)
        self.assertEqual(s["gross_energy_margin_usd"],60)
        self.assertEqual(s["fees_usd"],4)
        self.assertEqual(s["net_screening_margin_usd"],53)

    def test_forced_terminal_action_can_lose_money(self):
        c=replace(BASE,buy_at_or_below=15,sell_at_or_above=80)
        s,r=replay(series([10,5]),c)
        self.assertTrue(r[-1]["terminal_adjustment"])
        self.assertEqual(s["terminal_adjustment_hours"],1)
        self.assertEqual(s["net_screening_margin_usd"],-5)
        self.assertEqual(s["initial_dc_mwh"],s["final_dc_mwh"])

    def test_efficiency_and_poi(self):
        c=replace(BASE,energy_mwh=1,charge_mw=4,discharge_mw=3,import_limit_mw=.5,
                  export_limit_mw=.2,eta_charge=.8,eta_discharge=.9)
        s,r=replay(series([10,10,50,50,50,50]),c)
        self.assertTrue(all(x["charge_ac_mwh"]<=.5+1e-10 for x in r))
        self.assertTrue(all(x["discharge_ac_mwh"]<=.2+1e-10 for x in r))
        self.assertAlmostEqual(s["discharged_ac_mwh"],s["charged_ac_mwh"]*.72)
        self.assertGreaterEqual(s["conversion_loss_mwh"],0)

    def test_gaps_and_mixed_series_blocked(self):
        r=series([1,2,3])
        with self.assertRaisesRegex(ValueError,"missing"):
            replay([r[0],r[2]],BASE)
        r[1]["market"]="RT_FINAL"
        with self.assertRaisesRegex(ValueError,"one node"):
            replay(r,BASE)

    def test_invalid_config(self):
        for c in [replace(BASE,soc_initial=2),replace(BASE,eta_charge=0),
                  replace(BASE,buy_at_or_below=40),replace(BASE,fee_usd_mwh=-1),
                  replace(BASE,import_limit_mw=float("nan")),replace(BASE,energy_mwh=0)]:
            with self.subTest(c=c),self.assertRaises(ValueError):
                replay(series([10,50]),c)

    def test_zero_throughput_and_initial_energy_no_free_sale(self):
        s,r=replay(series([100]),replace(BASE,soc_initial=.5))
        self.assertEqual(s["gross_energy_margin_usd"],0)
        self.assertEqual(s["final_dc_mwh"],.5)
        s,r=replay(series([-10,50]),replace(BASE,import_limit_mw=0))
        self.assertEqual(s["discharged_ac_mwh"],0)

    def test_randomized_constraints(self):
        rng=random.Random(42)
        for _ in range(50):
            c=replace(BASE,energy_mwh=rng.uniform(1,100),charge_mw=rng.uniform(0,20),
                      discharge_mw=rng.uniform(0,20),import_limit_mw=rng.uniform(0,20),
                      export_limit_mw=rng.uniform(0,20),soc_min=.1,soc_max=.9,
                      soc_initial=rng.uniform(.1,.9),eta_charge=rng.uniform(.7,1),
                      eta_discharge=rng.uniform(.7,1))
            s,r=replay(series([rng.uniform(-40,100) for i in range(24)]),c)
            self.assertAlmostEqual(s["initial_dc_mwh"],s["final_dc_mwh"],places=7)
            self.assertTrue(all(.1*c.energy_mwh-1e-7<=x["soc_dc_mwh"]<=.9*c.energy_mwh+1e-7 for x in r))
            self.assertTrue(all(min(x["charge_ac_mwh"],x["discharge_ac_mwh"])==0 for x in r))
            self.assertTrue(all(x["charge_ac_mwh"]<=min(c.charge_mw,c.import_limit_mw)+1e-7 for x in r))
            self.assertTrue(all(x["discharge_ac_mwh"]<=min(c.discharge_mw,c.export_limit_mw)+1e-7 for x in r))
            self.assertLessEqual(s["maximum_balance_residual_mwh"],1e-7)

    def test_full_year_replay(self):
        s,r=replay(series(([-5]*6+[30]*10+[70]*5+[25]*3)*365),replace(BASE,energy_mwh=200,charge_mw=100,discharge_mw=100,import_limit_mw=100,export_limit_mw=100,eta_charge=.95,eta_discharge=.95))
        self.assertEqual(s["intervals"],8760)
        self.assertAlmostEqual(s["initial_dc_mwh"],s["final_dc_mwh"])
        self.assertGreater(s["gross_energy_margin_usd"],0)
