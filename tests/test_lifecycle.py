import csv
import hashlib
import io
import json
import unittest
import zipfile
from dataclasses import replace
from srii.lifecycle import LifecycleConfig, demo_config, demo_curve, parse_curve, requirements, evaluate, plan, evidence
from srii import __version__

class LifecycleTests(unittest.TestCase):
    def ideal(self, **kwargs):
        return replace(LifecycleConfig(3,10.,2.,25.,10.,10.,0.,1.,1.,1.,0.,
                           (1.,.9,.8,.7),10.),**kwargs)

    def test_requirements_ideal(self):
        r=requirements(self.ideal())
        self.assertEqual(r["required_effective_dc_mwh"],20.)
        self.assertEqual(r["target_poi_mwh"],20.)
        self.assertAlmostEqual(r["no_aug_initial_dc_mwh"],20/.7)

    def test_demo_calculation(self):
        c=demo_config();r=plan(c)
        self.assertAlmostEqual(r["requirements"]["required_effective_dc_mwh"],482.0622986036521)
        self.assertAlmostEqual(r["requirements"]["required_gross_ac_mw"],103.04081632653062)
        self.assertEqual(r["baseline_first_failed_year"],9)
        self.assertEqual(r["selected"]["augmentation_year"],8)
        self.assertAlmostEqual(r["selected"]["block_adjusted_addition_mwh"],60.63536565384414)
        self.assertAlmostEqual(r["selected_trace"][-1]["net_poi_mwh_over_target_duration"],400.)
        self.assertTrue(all(v["meets_target"] for v in r["selected_trace"]))

    def test_analytic_one_augmentation(self):
        r=plan(self.ideal())
        self.assertEqual(r["selected"]["augmentation_year"],2)
        self.assertAlmostEqual(r["selected"]["block_adjusted_addition_mwh"],(20-25*.7)/.9)
        self.assertAlmostEqual(r["selected_trace"][-1]["effective_dc_mwh"],20.)

    def test_cohort_own_age(self):
        rows=evaluate(self.ideal(),1,5.)
        end=rows[-1]
        self.assertAlmostEqual(end["original_effective_dc_mwh"],17.5)
        self.assertAlmostEqual(end["addition_effective_dc_mwh"],4.)
        self.assertEqual(end["addition_age_years"],2)
        self.assertAlmostEqual(end["effective_dc_mwh"],21.5)

    def test_before_and_after(self):
        rows=evaluate(self.ideal(),2,5.)
        pre,post=[x for x in rows if x["year"]==2]
        self.assertEqual(pre["addition_effective_dc_mwh"],0)
        self.assertEqual(post["addition_effective_dc_mwh"],5)
        self.assertEqual(len(rows),5)
        self.assertEqual(pre["stage"],"Before augmentation")

    def test_no_retroactive_cure(self):
        c=self.ideal(initial_dc_mwh=20.)
        result=plan(c)
        self.assertIsNone(result["selected"])
        self.assertIsNone(result["selected_trace"])
        self.assertEqual(result["baseline_first_failed_year"],1)
        self.assertFalse(all(x["meets_target"] for x in evaluate(c,1,10.)))

    def test_power_cap_separate(self):
        for c in (self.ideal(pcs_ac_mw=9.),self.ideal(export_cap_mw=9.),self.ideal(aux_ac_mw=1.)):
            with self.subTest(c=c):
                result=plan(c)
                self.assertFalse(result["requirements"]["power_ok"])
                self.assertIsNone(result["selected_trace"])

    def test_no_augmentation(self):
        r=plan(self.ideal(initial_dc_mwh=40.))
        self.assertEqual(r["status"],"No augmentation required")
        self.assertIsNone(r["selected"])
        self.assertTrue(all(x["meets_target"] for x in r["selected_trace"]))

    def test_cap_rejects(self):
        r=plan(self.ideal(augmentation_cap_mwh=2.))
        self.assertIsNone(r["selected_trace"])

    def test_block_rounds_up(self):
        r=plan(self.ideal(block_mwh=2.))
        self.assertEqual(r["selected"]["block_adjusted_addition_mwh"],4.)
        self.assertEqual(r["selected"]["augmentation_year"],2)
        with self.assertRaises(ValueError):evaluate(self.ideal(block_mwh=2.),2,3.)

    def test_block_can_make_cap_infeasible(self):
        self.assertIsNone(plan(self.ideal(block_mwh=2.,augmentation_cap_mwh=3.))["selected_trace"])

    def test_one_year_no_intermediate_augmentation(self):
        c=self.ideal(years=1,retention=(1.,.7))
        r=plan(c)
        self.assertEqual(r["candidates"],[])
        self.assertIsNone(r["selected_trace"])

    def test_manual_validation(self):
        for year,size in [(None,1),(0,1),(3,1),(1,0),(1,11),(1,float("nan"))]:
            with self.subTest(year=year,size=size),self.assertRaises(ValueError):
                evaluate(self.ideal(),year,size)

    def test_curve_parser(self):
        self.assertEqual(parse_curve("age_year,retention_pct\n0,99\n1,95",1),(.99,.95))
        for bad in ["age_year,retention_pct\n0,99","age_year,retention_pct\n0,95\n1,99",
                    "age_year,retention_pct\n0,99\n0,95","age_year,retention_pct\n0,nan\n1,95",
                    "age_year,retention_pct\n0,101\n1,95","age_year,retention_pct\n0,99\n2,95",
                    "age,retention_pct\n0,99\n1,95","age_year,retention_pct\n0,99,hi\n1,95"]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):parse_curve(bad,1)

    def test_validation(self):
        for changes in [{"years":0},{"retention":(1.,.9)},{"soc_max":0.},{"soc_min":.99999},
                        {"eta_discharge":0},{"eta_path":float("nan")},{"pcs_ac_mw":True},
                        {"block_mwh":1e-9},{"target_poi_mw":0},{"duration_h":25},
                        {"retention":(1.,.9,.91,.8)},{"augmentation_cap_mwh":-1}]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.ideal(**changes).validate()

    def test_energy_accounting_each_boundary(self):
        c=demo_config();r=plan(c)
        for row in r["selected_trace"]:
            effective=row["original_effective_dc_mwh"]+row["addition_effective_dc_mwh"]
            self.assertAlmostEqual(effective,row["effective_dc_mwh"])
            usable=effective*.9*.95
            self.assertAlmostEqual(usable,row["usable_pcs_ac_mwh"])
            expected=min(100,max(0,(min(110,usable/4)-1)*.98))*4
            self.assertAlmostEqual(expected,row["net_poi_mwh_over_target_duration"])

    def test_evidence_hashes(self):
        c=demo_config();r=plan(c)
        with zipfile.ZipFile(io.BytesIO(evidence(c,r,"Synthetic demonstration","test"))) as z:
            self.assertIsNone(z.testzip())
            manifest=json.loads(z.read("sha256_manifest.json"))
            self.assertEqual(set(manifest),set(z.namelist())-{"sha256_manifest.json"})
            for k,v in manifest.items():self.assertEqual(v,hashlib.sha256(z.read(k)).hexdigest())
            self.assertEqual(json.loads(z.read("lifecycle_summary.json"))["version"],__version__)
            self.assertEqual(len(list(csv.DictReader(io.StringIO(z.read("selected_trace.csv").decode())))),17)

    def test_evidence_does_not_mislabel_infeasible(self):
        c=self.ideal(initial_dc_mwh=15.)
        with zipfile.ZipFile(io.BytesIO(evidence(c,plan(c),"Synthetic demonstration","test"))) as z:
            self.assertNotIn("selected_trace.csv",z.namelist())

    def test_augmentation_uses_absolute_retention_at_installation(self):
        c=demo_config()
        row=[x for x in evaluate(c,8,70.) if x["stage"]=="After augmentation"][0]
        self.assertAlmostEqual(row["addition_effective_dc_mwh"],69.3)

    def test_earliest_and_latest_boundaries(self):
        c=self.ideal()
        r=plan(c)
        self.assertEqual([v["augmentation_year"] for v in r["candidates"]],[1,2])
        self.assertGreater(r["candidates"][0]["min_continuous_addition_mwh"],r["candidates"][1]["min_continuous_addition_mwh"])

    def test_full_40_year_curve(self):
        c=demo_config()
        r=plan(replace(c,years=40,retention=parse_curve(demo_curve(40),40)))
        self.assertEqual(len(r["baseline"]),41)
        self.assertEqual(len(r["candidates"]),39)
