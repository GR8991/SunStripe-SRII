"""SRII V0.7.0: dedicated BESS annual energy-delivery screening.
No empirical degradation model: a user-declared absolute retention curve is
evaluated independently for each commissioning cohort. No price/cost or dispatch.
"""
from dataclasses import dataclass, asdict
from math import isfinite, ceil
from numbers import Real
import csv
import io
import json
import hashlib
import zipfile
from . import __version__

TOL = 1e-8  # relative numerical tolerance for comparing MWh or MW

def _finite(x, name, low=0, high=1e9, strict=False):
    if isinstance(x, bool) or not isinstance(x, Real) or not isfinite(x) or not low <= x <= high or (strict and x == low):
        raise ValueError(f"{name} must be finite and within {'(' if strict else '['}{low}, {high}]")
    return float(x)

def _year(x, name, low, high):
    if isinstance(x, bool) or not isinstance(x, int) or not low <= x <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")
    return x

def _ge(a,b):
    return a >= b - TOL * max(1.,abs(a),abs(b))

@dataclass(frozen=True)
class LifecycleConfig:
    years: int
    target_poi_mw: float
    duration_h: float
    initial_dc_mwh: float
    pcs_ac_mw: float
    export_cap_mw: float
    soc_min: float
    soc_max: float
    eta_discharge: float
    eta_path: float
    aux_ac_mw: float
    retention: tuple[float,...]  # absolute effective DC / nameplate at each cohort age
    augmentation_cap_mwh: float
    block_mwh: float = 0.0   # 0 = continuous, else augmentation multiples; not OEM approval

    def validate(self):
        _year(self.years, "Service years", 1, 40)
        for name in ("target_poi_mw","duration_h","initial_dc_mwh","pcs_ac_mw","export_cap_mw"):
            _finite(getattr(self,name),name,0.001,24 if name=="duration_h" else 1e6)
        for name in ("aux_ac_mw","augmentation_cap_mwh","block_mwh"):
            _finite(getattr(self,name),name,0,1e6)
        for name in ("eta_discharge","eta_path"):
            _finite(getattr(self,name),name,0.01,1)
        for name in ("soc_min","soc_max"):
            _finite(getattr(self,name),name,0,1)
        if self.soc_max-self.soc_min<0.0001:
            raise ValueError("SOC window must span at least 0.01 percentage point")
        if 0 < self.block_mwh < 0.001:
            raise ValueError("Positive nominal augmentation block must be at least 0.001 MWh")
        if len(self.retention)!=self.years+1:
            raise ValueError("Enter exactly service years + 1 retention values (ages 0 through service years)")
        last=1.
        for age,r in enumerate(self.retention):
            _finite(r,f"Retention at age {age}",0.01,1)
            if r>last:
                raise ValueError("Retention must be nonincreasing; no recovery or interpolation is assumed")
            last=r
        return self

def parse_curve(text, years):
    """Strict two-column CSV; ages exact, no missing/duplicate/guessed values."""
    _year(years,"Service years",1,40)
    if not isinstance(text,str) or len(text)>20000:
        raise ValueError("Retention CSV must be text of at most 20,000 characters")
    rows=list(csv.reader(io.StringIO(text.strip())))
    if not rows or rows[0]!=["age_year","retention_pct"]:
        raise ValueError("Exact CSV header required: age_year,retention_pct")
    if len(rows)!=years+2:
        raise ValueError("Include one row for every age 0 through service years")
    out=[]
    for age,row in enumerate(rows[1:]):
        if len(row)!=2 or row[0]!=str(age):
            raise ValueError(f"Expected age {age}, with exactly two columns")
        try:
            val=float(row[1])
        except (TypeError,ValueError):
            raise ValueError(f"Invalid retention percentage at age {age}") from None
        _finite(val, "Retention percent",1,100)
        if out and val/100>out[-1]:
            raise ValueError("Retention must be nonincreasing")
        out.append(val/100)
    return tuple(out)

def demo_curve(years):
    _year(years,"Service years",1,40)
    return "age_year,retention_pct\n"+"\n".join(f"{y},{99-1.5*y:.3f}" for y in range(years+1))

def requirements(c):
    c.validate()
    # Aux at AC battery bus, before downstream one-way efficiency.
    gross = c.target_poi_mw / c.eta_path + c.aux_ac_mw
    usable_fraction = (c.soc_max-c.soc_min)*c.eta_discharge
    req_dc = gross*c.duration_h/usable_fraction   # effective DC capacity incl. full SOC window
    pcs_net = max(0.,(c.pcs_ac_mw-c.aux_ac_mw)*c.eta_path)
    return dict(target_poi_mwh=c.target_poi_mw*c.duration_h,
                required_gross_ac_mw=gross, required_effective_dc_mwh=req_dc,
                max_poi_power_mw=min(c.export_cap_mw,pcs_net),
                power_ok=_ge(pcs_net,c.target_poi_mw) and _ge(c.export_cap_mw,c.target_poi_mw),
                no_aug_initial_dc_mwh=req_dc/c.retention[-1])

def evaluate(c, augmentation_year=None, augmentation_dc_mwh=0.):
    """Annual checkpoint traces. Year y installation is AFTER pre-y observation.
    At year 0 the initial battery is commissioned. End at year N before any
    augmentation. Test pre/post at every modeled installation boundary.
    """
    c.validate()
    a=_finite(augmentation_dc_mwh,"Augmentation nominal DC MWh",0,1e6)
    if augmentation_year is None:
        if a != 0: raise ValueError("Nonzero augmentation requires an installation year")
    else:
        _year(augmentation_year,"Augmentation year",1,c.years-1)
        if a<=0: raise ValueError("Installation requires positive augmentation MWh")
        if not _ge(c.augmentation_cap_mwh,a): raise ValueError("Augmentation exceeds entered ceiling")
        if c.block_mwh:
            k=a/c.block_mwh
            if abs(k-round(k))>1e-7: raise ValueError("Augmentation must be an integer multiple of the entered nominal block")
    req=requirements(c)
    rows=[]
    for y in range(c.years+1):
        # Before installing the new cohort the original must still meet the requirement.
        stages=("Before augmentation","After augmentation") if y==augmentation_year else (("Commissioning",) if y==0 else ("Year end",))
        for stage in stages:
            online=augmentation_year is not None and (y>augmentation_year or (y==augmentation_year and stage=="After augmentation"))
            orig=c.initial_dc_mwh*c.retention[y]
            added=a*c.retention[y-augmentation_year] if online else 0.
            eff=orig+added
            ac=eff*(c.soc_max-c.soc_min)*c.eta_discharge
            # Maximum constant net POI MW over the target duration, not a profile simulation.
            gross_sustainable=min(c.pcs_ac_mw,ac/c.duration_h)
            net=max(0.,(gross_sustainable-c.aux_ac_mw)*c.eta_path)
            poi_mw=min(net,c.export_cap_mw)
            poi_mwh=poi_mw*c.duration_h
            energy_ok=_ge(eff,req["required_effective_dc_mwh"])
            ok=energy_ok and req["power_ok"]
            # QA independently checks the net-power formula by converting POI MW back to DC.
            required_for_output=(poi_mw/c.eta_path+c.aux_ac_mw)*c.duration_h/c.eta_discharge if poi_mw>0 else 0.
            if not _ge(eff*(c.soc_max-c.soc_min),required_for_output) or not _ge(c.pcs_ac_mw,gross_sustainable) or not _ge(c.export_cap_mw,poi_mw):
                raise ArithmeticError("Internal energy/power accounting check failed")
            rows.append(dict(year=y,stage=stage,original_retention_pct=100*c.retention[y],
                addition_age_years=(y-augmentation_year) if online else None,
                addition_retention_pct=100*c.retention[y-augmentation_year] if online else None,
                installed_nominal_dc_mwh=c.initial_dc_mwh+(a if online else 0.),
                original_effective_dc_mwh=orig,addition_effective_dc_mwh=added,effective_dc_mwh=eff,
                usable_pcs_ac_mwh=ac,net_poi_sustainable_mw=poi_mw,net_poi_mwh_over_target_duration=poi_mwh,
                target_poi_mwh=req["target_poi_mwh"],poi_shortfall_mwh=max(0.,req["target_poi_mwh"]-poi_mwh),
                effective_dc_margin_mwh=eff-req["required_effective_dc_mwh"],
                energy_ok=energy_ok,power_ok=req["power_ok"],meets_target=ok))
    return rows

def plan(c):
    """Enumerate every possible single augmentation year exactly.
    Fixed initial installation; minimize added nominal DC MWh, then latest year.
    Bounds/blocks are entered by the user, no cost optimization.
    """
    c.validate()
    req=requirements(c)
    baseline=evaluate(c)
    no_aug_ok=all(r["meets_target"] for r in baseline)
    candidates=[]
    for y in range(1,c.years):
        pre_ok=all(_ge(c.initial_dc_mwh*c.retention[t],req["required_effective_dc_mwh"]) for t in range(y+1))
        # Added cohort terms are positive and linear. Maximum deficit/retention
        # across every subsequent annual boundary gives minimum added nameplate.
        required=max(0.,max((req["required_effective_dc_mwh"]-c.initial_dc_mwh*c.retention[t])/c.retention[t-y] for t in range(y,c.years+1)))
        rounded=ceil(required/c.block_mwh)*c.block_mwh if c.block_mwh and required>0 else required
        rounded=max(0.,rounded)
        limit_ok=_ge(c.augmentation_cap_mwh,rounded)
        viable=req["power_ok"] and pre_ok and limit_ok
        # Re-evaluate explicit schedule before returning a feasible result.
        if viable and rounded>0:
            viable=all(r["meets_target"] for r in evaluate(c,y,rounded))
        candidates.append(dict(augmentation_year=y,pre_install_energy_ok=pre_ok,
             min_continuous_addition_mwh=required,block_adjusted_addition_mwh=rounded,
             within_augmentation_cap=limit_ok,power_ok=req["power_ok"],feasible=viable))
    chosen=None
    if not no_aug_ok:
        options=[r for r in candidates if r["feasible"] and r["block_adjusted_addition_mwh"]>0]
        if options: chosen=min(options,key=lambda r:(r["block_adjusted_addition_mwh"],-r["augmentation_year"]))
    if no_aug_ok:
        status="No augmentation required"; trace=baseline
    elif chosen is None:
        status="No feasible single-augmentation plan within entered constraints"; trace=None
    else:
        status="Feasible single-augmentation screening plan"
        trace=evaluate(c,chosen["augmentation_year"],chosen["block_adjusted_addition_mwh"])
    first=next((r["year"] for r in baseline if not r["meets_target"]),None)
    return dict(requirements=req,status=status,baseline_first_failed_year=first,
                selected=chosen,candidates=candidates,baseline=baseline,selected_trace=trace)

def demo_config():
    return LifecycleConfig(15,100.,4.,560.,110.,100.,.05,.95,.95,.98,1.,
                           parse_curve(demo_curve(15),15),150.,0.)

def _csv(rows):
    if not rows:return b""
    out=io.StringIO(newline="")
    w=csv.DictWriter(out,fieldnames=list(rows[0]),lineterminator="\n")
    w.writeheader(); w.writerows(rows)
    return out.getvalue().encode("utf-8")

def evidence(c, result, source_mode, reference, manual=None):
    """Bundle explicit assumptions and every annual checkpoint. No secrets."""
    if source_mode not in ("Synthetic demonstration","User-declared retention curve"):
        raise ValueError("Invalid source mode")
    if not reference or not isinstance(reference,str) or len(reference)>500:
        raise ValueError("A concise source declaration is required")
    summary={k:v for k,v in result.items() if k not in ("baseline","selected_trace","candidates")}
    meta=dict(version=__version__,module="BESS lifecycle sizing and augmentation",
              source_mode=source_mode,declared_reference=reference,config=asdict(c),
              result=summary,manual=manual["assumptions"] if manual else None,
              limitations=["Dedicated export-only BESS; no project profile or charging/recharge feasibility",
                           "Annual checkpoint screen; monotone retention is user-declared, not predicted",
                           "Same age-based absolute retention curve for each cohort; fixed efficiencies, PCS and auxiliaries",
                           "Full SOC-window start assumed; no availability, temperature, C-rate, voltage, protection, OEM, economic or compliance verification"])
    files={"lifecycle_summary.json":json.dumps(meta,indent=2,allow_nan=False).encode(),
           "no_augmentation_trace.csv":_csv(result["baseline"]),
           "augmentation_year_candidates.csv":_csv(result["candidates"]),
           "retention_curve.csv":_csv([dict(age_year=y,retention_pct=100*v) for y,v in enumerate(c.retention)])}
    if result["selected_trace"] is not None:
        files["selected_trace.csv"]=_csv(result["selected_trace"])
    if manual:files["manual_trace.csv"]=_csv(manual["rows"])
    files["sha256_manifest.json"]=json.dumps({k:hashlib.sha256(v).hexdigest() for k,v in files.items()},indent=2).encode()
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
        for k,v in files.items():z.writestr(k,v)
    return out.getvalue()
