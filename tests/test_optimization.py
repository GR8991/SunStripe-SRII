import io
import json
import unittest
import zipfile
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from srii.engineering import Project
from srii.screening import GRID,RENEWABLE,parse_profile,synthetic_profile
from srii.reporting import csv_bytes
from srii.optimization import baseline,solve,independent_qa,inputs,make_pack
from srii import optimization as opt


def profile(load,gen=None,sec=3600):
    gen=[0]*len(load) if gen is None else gen
    start=datetime(2025,1,1,tzinfo=timezone.utc)
    raw=csv_bytes([dict(timestamp_utc=(start+timedelta(seconds=i*sec)).isoformat().replace("+00:00","Z"),
                        load_mw=l,generation_mw=g) for i,(l,g) in enumerate(zip(load,gen))])
    return parse_profile(raw,"Synthetic unit test","Synthetic demonstration")


def project(**kw):
    defaults=dict(load_mw=10,generation_mw=0,import_limit_mw=5,export_limit_mw=0,
                  soc_min=0,soc_max=1,soc_initial=0,eta_charge=1,eta_discharge=1,soh=1)
    return replace(Project(),**{**defaults,**kw})


class OptimizationTests(unittest.TestCase):
    def test_analytical_grid_sizing(self):
        p=project();pr=profile([0,10])
        s,t=solve(p,pr,GRID,20,20)
        self.assertEqual(s["status"],"Optimal within solver tolerance")
        self.assertAlmostEqual(s["bess_power_mw"],5,places=6)
        self.assertAlmostEqual(s["nominal_dc_mwh"],5,places=6)
        self.assertAlmostEqual(t[0]["charge_ac_mw"],5)
        self.assertAlmostEqual(t[1]["discharge_ac_mw"],5)
        self.assertAlmostEqual(s["final_dc_mwh"],s["initial_dc_mwh"])

    def test_minimum_duration(self):
        s,t=solve(project(),profile([0,10]),GRID,20,20,min_duration_h=4)
        self.assertAlmostEqual(s["bess_power_mw"],5)
        self.assertAlmostEqual(s["nominal_dc_mwh"],20)
        s,t=solve(project(),profile([0,10]),GRID,5,10,min_duration_h=4,variable=False)
        self.assertIn("Infeasible",s["status"])
        self.assertIsNone(t)

    def test_insufficient_power(self):
        s,t=solve(project(),profile([0,10]),GRID,4,20)
        self.assertIn("Infeasible",s["status"])
        self.assertIsNone(t)

    def test_cyclic_infeasibility(self):
        s,t=solve(project(),profile([10,10]),GRID,20,40)
        self.assertIn("Infeasible",s["status"])
        self.assertIsNone(t)

    def test_fixed_case_efficiency_and_soc(self):
        p=project(eta_charge=.9,eta_discharge=.9,soh=.8,import_limit_mw=6,soc_min=.1,soc_max=.9,soc_initial=.1)
        s,t=solve(p,profile([0,10]),GRID,10,20,variable=False)
        self.assertAlmostEqual(s["discharged_ac_mwh"],4)
        self.assertAlmostEqual(s["charged_ac_mwh"],4/.81)
        self.assertAlmostEqual(s["conversion_loss_mwh"],4/.81-4)
        self.assertAlmostEqual(s["initial_dc_mwh"],1.6)
        self.assertAlmostEqual(s["whole_energy_residual_mwh"],0,places=6)

    def test_no_bess_baseline(self):
        s,t=baseline(project(),profile([0,10]),GRID)
        self.assertEqual(s["import_violation_intervals"],1)
        self.assertFalse(s["hard_constraints_feasible"])
        self.assertEqual(s["charged_ac_mwh"],0)

    def test_ramp_hard_bound(self):
        p=project(import_limit_mw=20,ramp_target=.001)
        s,t=solve(p,profile([0,10]),GRID,20,20)
        self.assertTrue(s["hard_constraints_feasible"])
        self.assertLessEqual(s["peak_abs_ramp_mw_min"],p.ramp_target+1e-8)

    def test_optional_ramp(self):
        p=project(import_limit_mw=20,ramp_target=.001)
        s,t=solve(p,profile([0,10]),GRID,20,20,enforce_ramp=False)
        self.assertAlmostEqual(s["bess_power_mw"],0)
        self.assertAlmostEqual(s["nominal_dc_mwh"],0)
        self.assertEqual(s["ramp_violation_intervals"],1)

    def test_renewable_fixed(self):
        p=project(load_mw=0,export_limit_mw=100,import_limit_mw=0,generation_mw=200)
        s,t=solve(p,profile([0,0],[200,0]),RENEWABLE,100,100,variable=False,enforce_ramp=False)
        self.assertAlmostEqual(s["curtailment_recovered_mwh"],100)
        self.assertAlmostEqual(s["discharged_ac_mwh"],100)
        self.assertEqual(s["import_mwh"],0)
        self.assertAlmostEqual(s["export_mwh"],200)
        self.assertAlmostEqual(s["curtailed_mwh"],0)

    def test_renewable_sizing_target(self):
        p=project(load_mw=0,export_limit_mw=100,import_limit_mw=0,generation_mw=200,eta_charge=.9,eta_discharge=.9)
        s,t=solve(p,profile([0,0],[200,0]),RENEWABLE,100,100,capture_target=.5,enforce_ramp=False)
        self.assertTrue(s["capture_target_met"])
        self.assertAlmostEqual(s["bess_power_mw"],50)
        self.assertAlmostEqual(s["nominal_dc_mwh"],50)
        self.assertAlmostEqual(s["curtailment_recovered_mwh"],50)
        self.assertAlmostEqual(s["discharged_ac_mwh"],40.5)

    def test_renewable_no_headroom(self):
        p=project(load_mw=0,export_limit_mw=100,import_limit_mw=0,generation_mw=200)
        s,t=solve(p,profile([0,0],[200,200]),RENEWABLE,100,100,capture_target=.5,enforce_ramp=False)
        self.assertIn("Infeasible",s["status"])
        self.assertIsNone(t)

    def test_renewable_no_load_allowed(self):
        with self.assertRaises(ValueError):
            solve(project(),profile([1,1],[2,2]),RENEWABLE,10,20)

    def test_independent_rejects_simultaneous_charge_and_discharge(self):
        p=project(import_limit_mw=20,soc_initial=.5);pr=profile([0,0])
        l,g=inputs(p,pr,GRID,False)
        with self.assertRaisesRegex(ValueError,"Simultaneous"):
            independent_qa(p,pr,GRID,l,g,10,20,np.array([1.,0.]),np.array([1.,0.]),
                           np.array([10.,10.,10.]),False,10,20,False,0)

    def test_limit_no_solution(self):
        with patch("srii.optimization.milp",return_value=SimpleNamespace(status=1,x=None,fun=None)):
            s,t=solve(project(),profile([0,10]),GRID,20,20)
            self.assertIn("No validated solution",s["status"])
            self.assertIsNone(t)
            self.assertNotIn("bess_power_mw",s)

    def test_time_limited_incumbent_not_labeled_optimal(self):
        real=opt.milp
        def mocked(*a,**kw):
            res=real(*a,**kw);res.status=1;return res
        with patch("srii.optimization.milp",side_effect=mocked):
            s,t=solve(project(),profile([0,10]),GRID,20,20)
        self.assertIn("optimality not proven",s["status"])
        self.assertIsNotNone(t)

    def test_evidence_pack_hashes(self):
        p=project();pr=profile([0,10])
        s,t=solve(p,pr,GRID,20,20)
        data=make_pack(p,pr,GRID,{},[s],{s["case"]:t})
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            manifest=json.loads(z.read("sha256_manifest.json"))
            self.assertEqual(set(manifest),set(z.namelist())-{"sha256_manifest.json"})
            for k,v in manifest.items():
                self.assertEqual(sha256(z.read(k)).hexdigest(),v)
            self.assertEqual(json.loads(z.read("optimization_summary.json"))["version"],"0.7.0")

    def test_full_year_renewable(self):
        p=project(load_mw=0,export_limit_mw=10,import_limit_mw=0,generation_mw=20)
        pr=profile([0]*8760,[20.,0.]*4380)
        s,t=solve(p,pr,RENEWABLE,10,10,variable=False,enforce_ramp=False,time_limit=20)
        self.assertEqual(s["status"],"Optimal within solver tolerance")
        self.assertEqual(len(t),8760)
        self.assertAlmostEqual(s["curtailment_recovered_mwh"],43800,places=4)
        self.assertAlmostEqual(s["final_dc_mwh"],s["initial_dc_mwh"],places=6)

    def test_default_demo(self):
        p=Project()
        s,t=solve(p,synthetic_profile(p,GRID),GRID,200,400)
        self.assertTrue(s["hard_constraints_feasible"])
        self.assertAlmostEqual(s["bess_power_mw"],87.5,places=5)
        self.assertAlmostEqual(s["nominal_dc_mwh"],87.5,places=5)


if __name__=="__main__":
    unittest.main()
