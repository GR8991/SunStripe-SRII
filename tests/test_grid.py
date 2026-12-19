import gzip
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from srii import __version__
from srii.grid_data import (Client, FetchError, CORE, REGIONS, check, cutoffs, hours, ingest,
                            parse_response, read_window, read_status, partition, write_observations)
from srii.grid_analytics import analyze, demo

P="2025-01-01T01"
Q="2025-01-01T02"
R="2025-01-01T03"
T="2025-01-03T00:00:00+00:00"
T2="2025-01-04T00:00:00+00:00"


def payload(rows,total=None):
    return {"response":{"data":rows,"total":str(len(rows) if total is None else total)}}


def row(p=P,s="NG",v=10,region="MISO",fuel=False,unit="megawatthours"):
    return {"period":p,"respondent":region,"fueltype" if fuel else "type":s,
            "value":v,"value-units":unit}


class Response:
    def __init__(self,body,status=200):
        self.body=body
        self.status_code=status
    def json(self):
        return self.body


class GridDataTests(unittest.TestCase):
    def test_release_version(self):
        self.assertEqual(__version__,"0.5.0")

    def test_windows(self):
        a,b=cutoffs(365,datetime(2026,1,1,17,50,tzinfo=timezone.utc))
        self.assertEqual(b,"2025-12-30T17")
        self.assertEqual(len(hours(a,b)),8760)
        with self.assertRaises(ValueError):
            cutoffs(5)

    def test_signed_values_and_missing(self):
        result,n=parse_response(payload([row(s="TI",v=-3),row(s="D",v=0),row(s="NG",v=None)]),"region-data","MISO",P,Q)
        self.assertEqual(result,{(P,"TI"):-3,(P,"D"):0})
        self.assertEqual(n,1)

    def test_unknown_fuel_retained(self):
        result,_=parse_response(payload([row(s="BAT",v=-10,fuel=True),row(s="FUTURE",v=4,fuel=True)]),"fuel-type-data","MISO",P,Q)
        self.assertEqual(result,{(P,"F:BAT"):-10,(P,"F:FUTURE"):4})

    def test_bad_rows_rejected(self):
        for invalid in [row(region="ERCO"),row(unit="MW"),row(s="D",v=-1),row(s="D",v="NaN"),
                        row(p=R),row(s="unknown"),row(v=True)]:
            with self.subTest(invalid=invalid),self.assertRaises(FetchError):
                parse_response(payload([invalid]),"region-data","MISO",P,Q)

    def test_duplicate_conflict_and_truncation(self):
        with self.assertRaises(FetchError):
            parse_response(payload([row(v=1),row(v=2)]),"region-data","MISO",P,Q)
        self.assertEqual(parse_response(payload([row()],2),"region-data","MISO",P,Q),(None,0))

    def test_client_split_and_parameters(self):
        calls=[]
        def get(url,**kw):
            p=kw["params"]
            calls.append((url,p))
            if p["start"]!=p["end"]:
                return Response(payload([row()],10000))
            return Response(payload([row(p=p["start"])]))
        c=Client(" test-secret ",get)
        result,_=c.fetch("region-data","MISO",P,Q)
        self.assertEqual(len(result),2)
        self.assertEqual(len(calls),3)
        self.assertEqual(calls[0][1]["api_key"],"test-secret")
        self.assertEqual(calls[0][1]["facets[type][]"],["D","NG","TI"])

    def test_http_failure_is_safe(self):
        c=Client("test-secret",lambda *a,**k:Response({},403))
        with self.assertRaises(FetchError) as err:
            c.fetch("region-data","MISO",P,Q)
        self.assertTrue(err.exception.stop)
        self.assertNotIn("test-secret",str(err.exception))

    def test_no_key(self):
        with self.assertRaises(FetchError):
            Client("  ")

    def test_persistent_revisions_and_no_erasure(self):
        with tempfile.TemporaryDirectory() as td:
            data=Path(td)
            self.assertEqual(write_observations(data,"MISO",{(P,"D"):10,(P,"F:BAT"):-3},T),2)
            path=partition(data,"MISO","2025-01")
            before=path.read_bytes()
            self.assertEqual(write_observations(data,"MISO",{(P,"D"):10},T2),0)
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(write_observations(data,"MISO",{(P,"D"):11},T2),1)
            result=read_window(data,"MISO",P,Q)
            self.assertEqual(result[P,"D"]["revision"],2)
            self.assertEqual(result[P,"F:BAT"]["value_mwh"],-3)
            self.assertEqual(len(gzip.decompress(path.read_bytes()).splitlines()),4)
            with self.assertRaises(ValueError):
                write_observations(data,"MISO",{(P,"D"):12},T)

    def test_failed_scan_preserves_observations(self):
        with tempfile.TemporaryDirectory() as td:
            data=Path(td)
            now=datetime(2025,1,4,3,tzinfo=timezone.utc)
            a,b=cutoffs(7,now)
            write_observations(data,"MISO",{(b,"D"):100},T2)
            c=Client("secret",lambda *a,**k:Response({},403))
            status=ingest(c,data,7,now,pause=0)
            self.assertEqual(c.calls,1)
            self.assertEqual(status["regions"]["MISO"]["status"],"Incomplete")
            self.assertEqual(read_window(data,"MISO",a,b)[b,"D"]["value_mwh"],100)
            self.assertFalse(check(data))
            self.assertNotIn("secret",json.dumps(read_status(data)))

    def test_full_mock_ingestion(self):
        def get(url,**kw):
            p=kw["params"]
            fuel="fuel-type-data" in url
            values={"SUN":1,"WND":2} if fuel else {"D":10,"NG":11,"TI":1}
            return Response(payload([row(p=h,s=s,v=v,region=p["facets[respondent][]"],fuel=fuel)
                         for h in hours(p["start"],p["end"]) for s,v in values.items()]))
        with tempfile.TemporaryDirectory() as td:
            c=Client("secret",get)
            status=ingest(c,Path(td),7,datetime(2025,1,10,tzinfo=timezone.utc),pause=0)
            self.assertEqual(c.calls,14)
            self.assertEqual(set(status["regions"]),set(REGIONS))
            self.assertTrue(check(Path(td)))


class GridAnalyticsTests(unittest.TestCase):
    def test_known_balance_and_ramp(self):
        values={}
        for p,d,n,t,w,s in [(P,100,110,10,20,10),(Q,120,115,-5,30,10),(R,80,80,0,20,0)]:
            for k,v in zip(CORE,(d,n,t,s,w)):
                values[p,k]={"value_mwh":v}
        result,cov,rows=analyze(values,P,R)
        self.assertEqual(result["core_complete_hours"],3)
        self.assertEqual(result["max_absolute_balance_residual_mw"],0)
        self.assertEqual([r["wind_solar_adjusted_demand_mw"] for r in rows],[70,80,60])
        self.assertEqual(result["max_up_ramp_mw_per_hour"],10)
        self.assertEqual(result["max_down_ramp_mw_per_hour"],20)
        self.assertEqual(result["observed_net_import_mwh"],5)
        self.assertEqual(result["observed_net_export_mwh"],10)
        self.assertAlmostEqual(result["reported_wind_solar_share_pct"],90/305*100)

    def test_no_gap_bridging_or_imputation(self):
        vals={(p,s):{"value_mwh":v} for p in (P,R) for s,v in zip(CORE,(100,100,0,10,20))}
        del vals[P,"F:SUN"]
        result,_,rows=analyze(vals,P,R)
        self.assertEqual(result["core_complete_hours"],1)
        self.assertEqual(result["adjacent_ramp_pairs"],0)
        self.assertIsNone(result["max_up_ramp_mw_per_hour"])
        self.assertIsNone(rows[0]["wind_solar_adjusted_demand_mw"])
        self.assertIsNone(rows[1]["wind_solar_adjusted_demand_mw"])

    def test_empty(self):
        s,cov,rows=analyze({},P,Q)
        self.assertEqual(s["core_coverage_pct"],0)
        self.assertIsNone(s["reported_wind_solar_share_pct"])
        self.assertTrue(all(x["observed_signed_mwh"] is None for x in cov))

    def test_demo_energy(self):
        a,b,data=demo()
        s,cov,rows=analyze(data,a,b)
        self.assertEqual(s["core_complete_hours"],168)
        self.assertLess(s["max_absolute_balance_residual_mw"],.0003)
        self.assertTrue(any(r["F:BAT"]<0 for r in rows))

if __name__=="__main__":
    unittest.main()
