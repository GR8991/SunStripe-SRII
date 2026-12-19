"""Chronological technical BESS sizing / dispatch using sparse HiGHS MILP/LP.

Perfect profile knowledge, no price/finance, no inferred grid approval.
All sizing is bounded by explicit engineering inputs. No simultaneous AC charge/discharge.
"""
from dataclasses import asdict
from math import fsum,isfinite
from hashlib import sha256
import io
import json
import zipfile
import numpy as np
from scipy import __version__ as scipy_version
from scipy.optimize import milp, Bounds, LinearConstraint
from scipy.sparse import coo_matrix
from . import __version__
from .screening import GRID, RENEWABLE, MODES, Profile, Candidate, candidates
from .reporting import csv_bytes

MAX_PROFILE_INTERVALS=20_000
MAX_RATING=1_000_000
REL_GAP=1e-6
LIMITATIONS=(
    "Technical deterministic optimization with perfect knowledge of the supplied profile; not a predictive controller, dispatch recommendation, or market revenue model.",
    "AC power at a common accounting boundary; stored energy is DC. Constant user-entered efficiency and SOH; equal initial/terminal SOC; no degradation trajectory, auxiliary/control power, or battery availability model.",
    "No simultaneous charging and discharging. Grid mode includes fixed entered losses, hard import/export limits and optional hard adjacent-interval ramp; no load shedding or generation curtailment.",
    "Renewable mode permits charging only from generation above the export limit and discharging only into unused export headroom; excess not captured is curtailed; no grid charging or facility load/fixed losses.",
    "Power and energy ratings are independent continuous nominal design variables, not actual OEM equipment blocks or orders. PCS active-only rating at unity PCS power factor is a lower bound on required MVA. No reactive/network, transformer or N-1 constraints, thermal/degradation model, dynamic/EMT validation.",
    "The ramp constraint refers to adjacent interval-average values; the first ramp and transitions outside the horizon are not evaluated. No claim about instantaneous ramps or control response.",
    "Sizing objective is an explicitly selected normalized technical preference, not capital cost or a financial recommendation. Entered minimum nominal DC MWh / AC MW duration is not an OEM C-rate approval. Multiple optimal solutions may exist; optimized dispatch is not necessarily minimum cycling.",
    "Source profiles are user-declared or explicitly synthetic; no source authentication. Regional EIA data are not used as a plant profile or POI availability estimate.",
    "Solver optimality is within numerical/MIP tolerance. A time-limited feasible incumbent is not proven optimal; failed/infeasible/no-incumbent cases do not produce a sizing result or trace.",
)


def finite(value,label,low=0.0,high=MAX_RATING):
    if isinstance(value,bool):
        raise ValueError(label+" must be finite numeric")
    x=float(value)
    if not isfinite(x) or not low<=x<=high:
        raise ValueError(f"{label} must be between {low:g} and {high:g}")
    return x


def inputs(p,profile,mode,enforce_ramp):
    p.validate()
    profile.validate()
    if mode not in MODES or type(enforce_ramp) is not bool:
        raise ValueError("Invalid optimization mode or ramp setting")
    if len(profile.timestamps)>MAX_PROFILE_INTERVALS:
        raise ValueError("Profile exceeds optimization interval budget")
    for name in ("import_limit_mw","export_limit_mw","loss_mw","ramp_target"):
        finite(getattr(p,name),name)
    if mode==RENEWABLE:
        if any(v!=0 for v in profile.load) or p.load_mw!=0 or p.loss_mw!=0:
            raise ValueError("Renewable optimization requires zero configured and profile facility load and zero fixed losses")
    return np.asarray(profile.load,dtype=float),np.asarray(profile.generation,dtype=float)


def boundaries(p,load,gen,mode):
    if mode==GRID:
        base=load-gen+p.loss_mw
        surplus=np.zeros(len(gen))
        headroom=np.zeros(len(gen))
    else:
        base=-np.minimum(gen,p.export_limit_mw)
        surplus=np.maximum(gen-p.export_limit_mw,0)
        headroom=np.maximum(p.export_limit_mw-gen,0)
    return base,surplus,headroom


class Matrix:
    def __init__(self,n):
        self.n=n;self.rr=[];self.cc=[];self.vv=[];self.lo=[];self.hi=[]
    def row(self,terms,low=-np.inf,high=np.inf):
        j=len(self.lo)
        for k,v in terms:
            if v:
                self.rr.append(j);self.cc.append(k);self.vv.append(v)
        self.lo.append(low);self.hi.append(high)
    def constraint(self):
        arr=coo_matrix((self.vv,(self.rr,self.cc)),shape=(len(self.lo),self.n)).tocsc()
        return LinearConstraint(arr,np.asarray(self.lo),np.asarray(self.hi))


def model(p,profile,mode,load,gen,power_limit,energy_limit,variable,
          enforce_ramp,power_weight,capture_target,min_duration_h):
    n=len(load);h=profile.hours
    C=np.arange(n);D=C+n;S=np.arange(n+1)+2*n
    k=3*n+1
    Z=np.arange(n)+k if mode==GRID else np.array([],dtype=int)
    k+=len(Z)
    P,E=k,k+1;nv=k+2
    mat=Matrix(nv)
    lo=np.zeros(nv);hi=np.full(nv,np.inf);integrality=np.zeros(nv,dtype=np.uint8)
    hi[C]=hi[D]=power_limit
    hi[S]=energy_limit*p.soh*p.soc_max
    hi[P]=power_limit;hi[E]=energy_limit
    if not variable:
        lo[P]=power_limit;lo[E]=energy_limit
    hi[Z]=1;integrality[Z]=1
    base,surplus,headroom=boundaries(p,load,gen,mode)
    ac_charge_coeff=1 if mode==GRID else 0
    if mode==RENEWABLE:
        hi[C]=np.minimum(hi[C],surplus)
        hi[D]=np.minimum(hi[D],headroom)
    mat.row([(E,1),(P,-min_duration_h)],low=0)
    # Capacity bounds and cyclic energy. Fraction is applied to effective DC energy.
    for s in S:
        mat.row([(s,1),(E,-p.soh*p.soc_min)],0)
        mat.row([(s,1),(E,-p.soh*p.soc_max)],high=0)
    for s in (S[0],S[-1]):
        mat.row([(s,1),(E,-p.soh*p.soc_initial)],0,0)
    for i in range(n):
        mat.row([(C[i],1),(P,-1)],high=0)
        mat.row([(D[i],1),(P,-1)],high=0)
        if mode==GRID:
            mat.row([(C[i],1),(Z[i],-power_limit)],high=0)
            mat.row([(D[i],1),(Z[i],power_limit)],high=power_limit)
        mat.row([(S[i+1],1),(S[i],-1),(C[i],-h*p.eta_charge),
                 (D[i],h/p.eta_discharge)],0,0)
        # Net grid import: baseline + c − d in grid mode; renewable baseline − d.
        mat.row([(C[i],ac_charge_coeff),(D[i],-1)],
                -p.export_limit_mw-base[i],p.import_limit_mw-base[i])
        if enforce_ramp and i:
            diff=base[i]-base[i-1];cap=p.ramp_target*profile.step_seconds/60
            mat.row([(C[i],ac_charge_coeff),(D[i],-1),(C[i-1],-ac_charge_coeff),(D[i-1],1)],
                    -cap-diff,cap-diff)
    if variable and mode==RENEWABLE:
        mat.row([(i,h) for i in C],low=capture_target*h*float(np.sum(surplus)))
    obj=np.zeros(nv)
    if variable:
        obj[P]=power_weight/power_limit
        obj[E]=(1-power_weight)/energy_limit
    elif mode==GRID:
        obj[C]=obj[D]=h  # minimum AC throughput among feasible dispatches
    else:
        obj[C]=-h  # maximize captured energy; equal final SOC also fixes delivered energy
    return obj,integrality,Bounds(lo,hi),mat.constraint(),(C,D,S,P,E),base,surplus,headroom


def independent_qa(p,profile,mode,load,gen,power,energy,c,d,s,
                   enforce_ramp,power_limit,energy_limit,variable,capture_target,
                   hard=True,min_duration_h=0):
    """Recheck every interval without reliance on matrix or solver status."""
    n=len(load);h=profile.hours
    if len(c)!=n or len(d)!=n or len(s)!=n+1:
        raise ValueError("Invalid solver vector dimensions")
    if not all(np.isfinite(x).all() for x in [c,d,s]) or not all(isfinite(v) for v in [power,energy]):
        raise ValueError("Nonfinite solution")
    tol_p=1e-5+1e-8*max(1,power_limit,p.import_limit_mw,p.export_limit_mw,float(max(load)),float(max(gen)))
    tol_e=1e-5+1e-8*max(1,energy_limit)
    if not -tol_p<=power<=power_limit+tol_p or not -tol_e<=energy<=energy_limit+tol_e:
        raise ValueError("Rating bounds violated")
    if energy+tol_e < min_duration_h*power:
        raise ValueError("Minimum nominal duration violated")
    if not variable and (abs(power-power_limit)>tol_p or abs(energy-energy_limit)>tol_e):
        raise ValueError("Fixed ratings altered")
    eff=energy*p.soh; initial=p.soc_initial*eff
    if min(c)<-tol_p or min(d)<-tol_p or max(c)>power+tol_p or max(d)>power+tol_p:
        raise ValueError("AC power bound violated")
    if np.any(np.minimum(c,d)>tol_p):
        raise ValueError("Simultaneous charge/discharge")
    if min(s)<eff*p.soc_min-tol_e or max(s)>eff*p.soc_max+tol_e:
        raise ValueError("SOC bound violated")
    if abs(s[0]-initial)>tol_e or abs(s[-1]-initial)>tol_e:
        raise ValueError("Initial/terminal SOC violated")
    dc_res=s[1:]-s[:-1]-h*(c*p.eta_charge-d/p.eta_discharge)
    if np.max(np.abs(dc_res))>tol_e:
        raise ValueError("DC interval energy balance violated")
    # Independently calculate AC accounting with actual load, generation and curtailment.
    if mode==GRID:
        spill=np.zeros(n)
        net=load-gen+p.loss_mw+c-d
        base=load-gen+p.loss_mw
        baseline_spill=np.zeros(n)
    else:
        baseline_spill=np.maximum(0,gen-p.export_limit_mw)
        spill=baseline_spill-c
        if np.any(spill<-tol_p) or np.any(d>np.maximum(0,p.export_limit_mw-gen)+tol_p):
            raise ValueError("Renewable surplus/headroom bound violated")
        net=-gen+c-d+spill
        base=-np.minimum(gen,p.export_limit_mw)
        if np.any(net>tol_p):
            raise ValueError("Renewable-only solution imports grid energy")
    imp_ex=np.maximum(net-p.import_limit_mw,0)
    exp_ex=np.maximum(-p.export_limit_mw-net,0)
    ramps=np.diff(net)/(profile.step_seconds/60)
    ramp_ex=np.maximum(np.abs(ramps)-p.ramp_target,0)
    feasible=(float(max(imp_ex))<=tol_p and float(max(exp_ex))<=tol_p and
              (not enforce_ramp or float(max(ramp_ex))<=tol_p/(profile.step_seconds/60)))
    ch=fsum(float(x)*h for x in c);dis=fsum(float(x)*h for x in d)
    loss=ch*(1-p.eta_charge)+dis*(1/p.eta_discharge-1)
    whole=ch-dis-loss-(float(s[-1])-float(s[0]))
    if abs(whole)>tol_e+1e-8*max(1,ch,dis):
        raise ValueError("Whole-horizon energy balance violated")
    baseline_curtailed=fsum(float(x)*h for x in baseline_spill)
    curtailed=fsum(float(x)*h for x in spill)
    captured=baseline_curtailed-curtailed
    target_ok=None if mode==GRID else captured>=baseline_curtailed*capture_target-(tol_e+1e-8*max(1,baseline_curtailed))
    if hard and not feasible:
        raise ValueError("Hard POI or ramp constraints violated")
    if variable and mode==RENEWABLE and not target_ok:
        raise ValueError("Curtailment capture target violated")
    summary={
        "bess_power_mw":float(power),"nominal_dc_mwh":float(energy),"min_pcs_mva_at_unity_pf":float(power),
        "nominal_duration_h":float(energy/power) if power>tol_p else None,
        "usable_ac_mwh":float(eff*(p.soc_max-p.soc_min)*p.eta_discharge),
        "intervals":n,"duration_h":n*h,"peak_import_mw":float(max(0,max(net))),
        "peak_export_mw":float(max(0,-min(net))),
        "import_mwh":fsum(float(max(0,x))*h for x in net),
        "export_mwh":fsum(float(max(0,-x))*h for x in net),
        "peak_abs_ramp_mw_min":float(max(abs(ramps))),
        "import_violation_intervals":int(np.sum(imp_ex>tol_p)),
        "export_violation_intervals":int(np.sum(exp_ex>tol_p)),
        "ramp_violation_intervals":int(np.sum(ramp_ex>tol_p/(profile.step_seconds/60))),
        "ramp_is_enforced":enforce_ramp,"hard_constraints_feasible":bool(feasible),
        "charged_ac_mwh":ch,"discharged_ac_mwh":dis,"conversion_loss_mwh":loss,
        "initial_dc_mwh":float(s[0]),"final_dc_mwh":float(s[-1]),
        "equivalent_usable_discharge_cycles":dis/p.eta_discharge/(eff*(p.soc_max-p.soc_min)) if eff>tol_e else None,
        "baseline_curtailed_mwh":baseline_curtailed if mode==RENEWABLE else None,
        "curtailed_mwh":curtailed if mode==RENEWABLE else None,
        "curtailment_recovered_mwh":captured if mode==RENEWABLE else None,
        "capture_target_met":target_ok,
        "max_dc_residual_mwh":float(max(abs(dc_res))),"whole_energy_residual_mwh":whole,
        "qa_power_tolerance_mw":tol_p,"qa_energy_tolerance_mwh":tol_e,
    }
    trace=[dict(timestamp_utc=t,load_mw=float(load[i]),generation_mw=float(gen[i]),
                baseline_net_import_mw=float(base[i]),net_import_mw=float(net[i]),
                charge_ac_mw=float(c[i]),discharge_ac_mw=float(d[i]),curtailed_mw=float(spill[i]),
                stored_dc_start_mwh=float(s[i]),stored_dc_end_mwh=float(s[i+1]),
                soc_end_pct=float(100*s[i+1]/eff) if eff>tol_e else None,
                ramp_mw_min=float(ramps[i-1]) if i else None,
                dc_balance_residual_mwh=float(dc_res[i]))
           for i,t in enumerate(profile.timestamps)]
    return summary,trace


def baseline(p,profile,mode,enforce_ramp=True,capture_target=.5):
    load,gen=inputs(p,profile,mode,enforce_ramp)
    n=len(load)
    s,tr=independent_qa(p,profile,mode,load,gen,0.,0.,np.zeros(n),np.zeros(n),np.zeros(n+1),
                       enforce_ramp,0.,0.,False,capture_target,hard=False)
    return dict(case="No BESS reference",status="Reference",**s),tr


def solve(p,profile,mode,power_limit,energy_limit,*,name="Optimized sizing",
          variable=True,enforce_ramp=True,power_weight=.5,capture_target=.5,min_duration_h=1,time_limit=10):
    load,gen=inputs(p,profile,mode,enforce_ramp)
    power_limit=finite(power_limit,"Maximum AC MW")
    energy_limit=finite(energy_limit,"Maximum nominal DC MWh")
    if not power_limit or not energy_limit:
        raise ValueError("Solve requires positive power and energy ratings; use baseline for no BESS")
    if type(variable) is not bool: raise ValueError("Invalid sizing flag")
    power_weight=finite(power_weight,"Power weight",.01,.99)
    capture_target=finite(capture_target,"Curtailment capture fraction",0,1)
    min_duration_h=finite(min_duration_h,"Minimum nominal duration in hours",0,48)
    time_limit=finite(time_limit,"Time limit in seconds",1,30)
    if mode==RENEWABLE and variable and not np.any(gen>p.export_limit_mw):
        raise ValueError("Sizing capture target requires nonzero baseline renewable surplus")
    obj,integ,bounds,constraint,idx,_,_,_=model(p,profile,mode,load,gen,power_limit,energy_limit,
                                                          variable,enforce_ramp,power_weight,capture_target,min_duration_h)
    res=milp(obj,integrality=integ,bounds=bounds,constraints=constraint,
             options={"time_limit":time_limit,"mip_rel_gap":REL_GAP,"presolve":True})
    def number(v):
        return float(v) if v is not None and isfinite(v) else None
    out=dict(case=name,solver_status=int(res.status),solver_gap=number(getattr(res,"mip_gap",None)),
             solver_dual_bound=number(getattr(res,"mip_dual_bound",None)),
             objective_value=number(getattr(res,"fun",None)),objective="Normalized technical sizing" if variable else
             ("Minimize AC throughput MWh" if mode==GRID else "Maximize capture (negative AC charge MWh)"),
             sizing_variable=variable,max_power_mw=power_limit,max_energy_mwh=energy_limit,minimum_nominal_duration_h=min_duration_h)
    if res.status==2:
        return dict(out,status="Infeasible — within entered constraints"),None
    if res.status not in (0,1) or res.x is None:
        return dict(out,status="No validated solution — solver limit or failure"),None
    c_idx,d_idx,s_idx,pi,ei=idx
    x=res.x
    try:
        summary,trace=independent_qa(p,profile,mode,load,gen,float(x[pi]),float(x[ei]),
                              x[c_idx],x[d_idx],x[s_idx],enforce_ramp,power_limit,energy_limit,
                              variable,capture_target,min_duration_h=min_duration_h)
    except ValueError as exc:
        return dict(out,status="Rejected by numerical QA",qa_reason=str(exc)),None
    out.update(summary)
    out["status"]="Optimal within solver tolerance" if res.status==0 else "Feasible incumbent — optimality not proven"
    return out,trace


def make_pack(p,profile,mode,settings,summary,traces):
    """Portable private download; no cloud persistence or network."""
    report={"version":__version__,"scipy_version":scipy_version,"profile_source":profile.source_mode,
            "profile_hash":profile.source_sha256,"declared_reference":profile.declared_reference,
            "step_seconds":profile.step_seconds,"project":asdict(p),"mode":mode,"settings":settings,
            "results":summary,"limitations":LIMITATIONS}
    files={"optimization_summary.json":json.dumps(report,indent=2,allow_nan=False).encode(),
           "candidate_summary.csv":csv_bytes(summary),"profile.csv":csv_bytes(profile.rows())}
    for i,(name,rows) in enumerate(traces.items(),1):
        files[f"trace_{i:02d}.csv"]=csv_bytes([dict(case=name,**r) for r in rows])
    manifest={k:sha256(v).hexdigest() for k,v in files.items()}
    files["sha256_manifest.json"]=json.dumps(manifest,indent=2,sort_keys=True).encode()
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        for k,v in files.items(): z.writestr(k,v)
    return buf.getvalue()
