"""Independent analytical, malformed-input, reproducibility and stress tests."""
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from io import BytesIO
import json
import random
import unittest
import zipfile

from srii.engineering import Project
from srii.reporting import csv_bytes
from srii.screening import (GRID,RENEWABLE,parse_profile,synthetic_profile,candidates,
                            evaluate,regional_context,make_pack,MAX_ROWS)


def profile(load,generation=None,sec=3600):
    if generation is None: generation=[0]*len(load)
    t=datetime(2025,1,1,tzinfo=timezone.utc)
    raw=csv_bytes([dict(timestamp_utc=(t+timedelta(seconds=i*sec)).isoformat(),
                        load_mw=l,generation_mw=g)
                   for i,(l,g) in enumerate(zip(load,generation))])
    return parse_profile(raw,"Unit test synthetic",source_mode="Synthetic demonstration")


class ScreeningTests(unittest.TestCase):
    def test_profile_parse_and_units(self):
        p=profile([100,200,300],sec=1800)
        self.assertEqual(p.step_seconds,1800)
        self.assertEqual(p.hours,.5)
        self.assertEqual(p.timestamps[0],"2025-01-01T00:00:00Z")
        self.assertEqual(p.load,(100.,200.,300.))
        self.assertEqual(len(p.source_sha256),64)

    def test_profile_rejects_invalid_timestamps_values_and_shape(self):
        head="timestamp_utc,load_mw,generation_mw\n"
        a="2025-01-01T00:00:00Z,1,0\n"
        for data in [
            head+a+"2025-01-01T00:00:00Z,2,0\n",
            head+a+"2025-01-01T02:00:00Z,2,0\n",
            head+a+"2025-01-01T01:00:00,2,0\n",
            head+a+"2025-01-01T01:00:00+05:30,2,0\n",
            head+a+"2025-01-01T01:00:00Z,NaN,0\n",
            head+a+"2025-01-01T01:00:00Z,-2,0\n",
            head+a+"2025-01-01T01:00:00Z,2,\n",
            head+a+"2025-01-01T01:00:00Z,2,0,4\n",
            head+a+"2025-01-01T01:00:00Z,2,0\n2025-01-01T03:00:00Z,2,0\n",
            "load_mw,generation_mw\n1,0\n2,0\n",
            head+a,
        ]:
            with self.subTest(data=data),self.assertRaises(ValueError):
                parse_profile(data.encode(),"Test")

    def test_source_declaration_required(self):
        raw=b"timestamp_utc,load_mw,generation_mw\n2025-01-01T00:00:00Z,1,0\n2025-01-01T01:00:00Z,2,0\n"
        with self.assertRaisesRegex(ValueError,"source declaration"):
            parse_profile(raw,"")
        p=parse_profile(raw,"Authorized nonconfidential example")
        self.assertEqual(p.source_sha256,sha256(raw).hexdigest())

    def test_alternatives_validation(self):
        c=candidates(Project(),"50,100,55\n150,300,160")
        self.assertEqual(len(c),4)
        self.assertEqual(c[0].power_mw,0)
        self.assertEqual(c[1].power_mw,100)
        for bad in ["100,200,90","100,0,100","10,20","-1,2,2","1,2,NaN","0,1,2",
                    "1,2,3\n"*5]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                candidates(Project(),bad)

    def test_benchmark_grid_known_flags(self):
        p=Project()
        pr=synthetic_profile(p,GRID)
        rows,traces,_=evaluate(p,pr,GRID)
        baseline,c=rows
        self.assertEqual(len(traces["No BESS"]),35)
        self.assertAlmostEqual(baseline["peak_import_mw"],550)
        self.assertEqual(baseline["import_exceedance_intervals"],5)
        self.assertEqual(baseline["ramp_exceedance_intervals"],6)
        self.assertAlmostEqual(c["peak_import_mw"],500)
        self.assertEqual(c["import_exceedance_intervals"],0)
        self.assertEqual(c["ramp_exceedance_intervals"],2)
        self.assertAlmostEqual(c["usable_ac_mwh"],171)
        self.assertTrue(c["static_poi_flag"])
        self.assertAlmostEqual(c["peak_import_reduction_mw"],50)
        self.assertEqual(c["qa"],"Passed — numerical checks only")
        self.assertNotEqual(c["delta_stored_dc_mwh"],0)

    def test_energy_limited_charge_and_discharge(self):
        p=replace(Project(),load_mw=50,bess_mw=100,bess_mwh=100,pcs_mva=110,
                  import_limit_mw=50,export_limit_mw=0,pf=1,soc_min=0,soc_initial=1,
                  soc_max=1,eta_charge=.8,eta_discharge=.9)
        rows,traces,_=evaluate(p,profile([150,150]),GRID)
        c=rows[1]
        self.assertAlmostEqual(c["discharged_ac_mwh"],90)
        self.assertAlmostEqual(c["final_stored_dc_mwh"],0)
        self.assertAlmostEqual(c["conversion_loss_mwh"],10)
        self.assertAlmostEqual(c["import_excess_mwh"],110)
        self.assertAlmostEqual(c["whole_profile_residual_mwh"],0)
        self.assertEqual(c["import_exceedance_intervals"],2)
        self.assertAlmostEqual(traces["Configured BESS"][0]["net_import_mw"],60)

    def test_renewable_known_capture(self):
        p=replace(Project(),load_mw=0,generation_mw=150,bess_mw=50,bess_mwh=100,
                  pcs_mva=50,export_limit_mw=100,import_limit_mw=0,soc_min=0,soc_max=1,
                  soc_initial=0,eta_charge=1,eta_discharge=1)
        rows,trace,_=evaluate(p,profile([0,0,0],[150,150,0]),RENEWABLE)
        self.assertAlmostEqual(rows[0]["curtailed_mwh"],100)
        self.assertAlmostEqual(rows[1]["curtailed_mwh"],0)
        self.assertAlmostEqual(rows[1]["curtailment_reduction_mwh"],100)
        self.assertAlmostEqual(rows[1]["charged_ac_mwh"],100)
        self.assertAlmostEqual(rows[1]["discharged_ac_mwh"],50)
        self.assertAlmostEqual(rows[1]["delta_stored_dc_mwh"],50)
        self.assertIsNone(rows[1]["ramp_exceedance_intervals"])
        self.assertTrue(all(r["export_mw"]<=100 for r in trace["Configured BESS"]))

    def test_renewable_rejects_mixed_load_or_loss(self):
        p=replace(Project(),load_mw=0,generation_mw=150,export_limit_mw=100)
        for q,pr in [(Project(),profile([0,0])),
                     (replace(p,loss_mw=1),profile([0,0])),
                     (p,profile([1,0]))]:
            with self.subTest(q=q),self.assertRaisesRegex(ValueError,"zero"):
                evaluate(q,pr,RENEWABLE)

    def test_regional_context_does_not_estimate_capacity(self):
        row={"region":"MISO","period":"2025-01-01T01","demand_mwh":1000,
             "retrieved_at_utc":"2025-01-01T02:00:00+00:00","revision":1}
        ctx=regional_context(Project(),{"MISO":[row]},days=7)
        self.assertEqual(ctx["metrics"]["Observed hours"],1)
        self.assertAlmostEqual(ctx["metrics"]["Coverage %"],100/168)
        self.assertNotIn("available_capacity_mw",ctx)
        self.assertEqual(regional_context(replace(Project(),region="Non-RTO utility"),{})["status"],"Not available")

    def test_pack_integrity_and_reproducibility(self):
        p=Project()
        pr=synthetic_profile(p,GRID)
        rows,traces,statics=evaluate(p,pr,GRID,"50,100,55")
        pack,summary=make_pack(p,pr,GRID,rows,traces,statics,regional_context(p,{}))
        pack2,_=make_pack(p,pr,GRID,rows,traces,statics,regional_context(p,{}))
        self.assertEqual(pack,pack2)
        with zipfile.ZipFile(BytesIO(pack)) as z:
            manifest=json.loads(z.read("manifest.json"))
            for name,item in manifest["files"].items():
                data=z.read(name)
                self.assertEqual(item["sha256"],sha256(data).hexdigest())
                self.assertEqual(item["bytes"],len(data))
            self.assertEqual(set(z.namelist()),set(manifest["files"])|{"manifest.json"})
            self.assertEqual(summary["profile"]["normalized_sha256"],sha256(z.read("normalized_profile.csv")).hexdigest())
            self.assertEqual(json.loads(z.read("study.json")),summary)
        self.assertEqual(summary["decision_register"][-1]["status"],"Not approved")
        self.assertEqual(summary["profile"]["source_mode"],"Synthetic demonstration")

    def test_randomized_invariants(self):
        rng=random.Random(51)
        for _ in range(40):
            p=replace(Project(),bess_mw=rng.uniform(1,100),bess_mwh=rng.uniform(1,300),
                      eta_charge=rng.uniform(.7,1),eta_discharge=rng.uniform(.7,1),
                      soc_min=.1,soc_max=.9,soc_initial=rng.uniform(.1,.9),
                      export_limit_mw=100)
            pr=profile([rng.uniform(0,700) for _ in range(50)],
                       [rng.uniform(0,200) for _ in range(50)],sec=60)
            rows,traces,_=evaluate(p,pr,GRID)
            with self.subTest(p=p):
                self.assertLess(rows[1]["max_ac_residual_mw"],1e-7)
                self.assertLess(rows[1]["max_dc_residual_mwh"],1e-7)
                self.assertGreaterEqual(rows[1]["conversion_loss_mwh"],0)
                self.assertTrue(all(10-1e-8<=r["soc_pct"]<=90+1e-8 for r in traces["Configured BESS"]))

    def test_year_profile_all_candidates(self):
        p=Project()
        pr=profile(([300]*6+[480]*12+[550]*6)*365)
        rows,traces,_=evaluate(p,pr,GRID,"50,100,55\n80,160,90\n150,300,160\n200,400,220")
        self.assertEqual(len(rows),6)
        self.assertTrue(all(r["intervals"]==8760 and r["duration_h"]==8760 for r in rows))
        self.assertEqual(len(traces["Alternative 4"]),8760)
