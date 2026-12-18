"""Deterministic chronological candidate screening and portable evidence pack.

The engine is a screening tool, not an optimizer, utility approval or EMT model.
No network requests, AI, shared persistence, or inferred regulatory limits.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from math import isfinite, fsum
import csv
import io
import json
import zipfile

from . import __version__
from .engineering import Project, battery, electrical, dispatch, renewable_dispatch
from .reporting import report, markdown, csv_bytes
from .market_history import metrics, hour, window

MAX_ROWS = 20_000
MAX_BYTES = 5_000_000
MAX_EXTRA = 4
GRID = "Grid support and ramp screening"
RENEWABLE = "Renewable curtailment capture"
MODES = (GRID, RENEWABLE)
PROFILE_FIELDS = ("timestamp_utc", "load_mw", "generation_mw")
REGION_CODES = {"MISO":"MISO","ERCOT":"ERCO","PJM":"PJM","SPP":"SWPP",
                "CAISO":"CISO","NYISO":"NYIS","ISO-NE":"ISNE"}
TOL = 1e-7

LIMITATIONS = (
    "Preliminary engineering screening only; no project approval or compliance certificate.",
    "Project inputs, ratings, SOC and targets are user-entered assumptions; published seed rules are not proof of enforceability.",
    "Profile values represent AC interval averages at a common accounting boundary; not instantaneous ramp, frequency, voltage or EMT response.",
    "Deterministic existing greedy controllers, not optimized sizes or dispatch. Initial energy is included; no terminal SOC equality or automatic SOC recovery.",
    "Grid mode includes entered fixed losses, prioritizes POI bounds over ramp, and flags unavoidable violations. It does not curtail generation.",
    "Renewable mode captures surplus only, never grid-charges, does not implement ramp control, and excludes facility load and fixed losses.",
    "No independent reactive power dispatch, transformer thermal/network model, N-1 power flow, protection, degradation trajectory, auxiliaries or economic model.",
    "Regional EIA demand is context only; it cannot demonstrate POI capacity, approval, congestion or price.",
    "User-supplied source declaration is not independently authenticated. Synthetic profiles are not actual market or customer evidence."
)


def _number(value, name):
    try:
        x = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{name} must be a numeric MW or MWh value.") from None
    if not isfinite(x) or not 0 <= x <= 1_000_000:
        raise ValueError(f"{name} must be finite and between 0 and 1,000,000.")
    return x


def _time(value):
    try:
        s = str(value)
        if not (s.endswith("Z") or s.endswith("+00:00")) or "T" not in s:
            raise ValueError
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if t.utcoffset() != timedelta(0) or t.microsecond:
            raise ValueError
        return t
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Use explicit UTC interval-start timestamps, for example 2025-01-01T00:00:00Z.") from None


def _label(t):
    return t.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")


@dataclass(frozen=True)
class Profile:
    timestamps: tuple
    load: tuple
    generation: tuple
    step_seconds: int
    source_mode: str
    source_sha256: str
    declared_reference: str

    def validate(self):
        n = len(self.timestamps)
        if not 2 <= n <= MAX_ROWS or len(self.load) != n or len(self.generation) != n:
            raise ValueError(f"A profile requires 2–{MAX_ROWS:,} complete rows.")
        if self.source_mode not in ("Synthetic demonstration", "User-supplied authorized CSV"):
            raise ValueError("Unsupported profile source type.")
        if not isinstance(self.step_seconds,int) or not 1 <= self.step_seconds <= 3600:
            raise ValueError("Interval spacing must be 1 second to 1 hour.")
        if not isinstance(self.source_sha256,str) or len(self.source_sha256)!=64 or any(c not in "0123456789abcdef" for c in self.source_sha256):
            raise ValueError("Invalid source SHA-256.")
        if not isinstance(self.declared_reference,str) or not self.declared_reference.strip() or len(self.declared_reference)>300:
            raise ValueError("Enter a short nonconfidential source declaration (1–300 characters).")
        times = [_time(x) for x in self.timestamps]
        if any(_label(t)!=v for t,v in zip(times,self.timestamps)):
            raise ValueError("Profile timestamps must use canonical UTC labels.")
        if any((b-a).total_seconds()!=self.step_seconds for a,b in zip(times,times[1:])):
            raise ValueError("Timestamps must be strictly increasing and uniformly spaced; no gaps or duplicates.")
        for value in self.load+self.generation:
            if isinstance(value,bool) or not isinstance(value,(int,float)):
                raise ValueError("Profile must contain numeric values.")
            _number(value,"Profile power")
        return self

    @property
    def hours(self):
        return self.step_seconds/3600

    def rows(self):
        return [dict(timestamp_utc=t,load_mw=l,generation_mw=g)
                for t,l,g in zip(self.timestamps,self.load,self.generation)]


def parse_profile(raw, reference, source_mode="User-supplied authorized CSV"):
    """Accept exactly three columns, UTC interval starts, no guessing or gap filling."""
    if not isinstance(raw,bytes) or not raw or len(raw)>MAX_BYTES:
        raise ValueError("Upload a nonempty CSV up to 5 MB.")
    try:
        reader=csv.DictReader(io.StringIO(raw.decode("utf-8-sig"),newline=""))
        if tuple(reader.fieldnames or ())!=PROFILE_FIELDS:
            raise ValueError("Required exact CSV header: "+",".join(PROFILE_FIELDS))
        timestamps=[]; load=[]; gen=[]
        for r in reader:
            if len(timestamps)>=MAX_ROWS:
                raise ValueError(f"Maximum {MAX_ROWS:,} profile rows.")
            if None in r or any(r[k] is None or not r[k].strip() for k in PROFILE_FIELDS):
                raise ValueError("Every profile row must contain exactly three nonblank fields.")
            timestamps.append(_label(_time(r["timestamp_utc"])))
            load.append(_number(r["load_mw"],"Facility load"))
            gen.append(_number(r["generation_mw"],"Generation"))
    except (UnicodeError,csv.Error):
        raise ValueError("CSV must be well-formed UTF-8.") from None
    if len(timestamps)<2:
        raise ValueError("Provide at least two consecutive intervals.")
    seconds=(_time(timestamps[1])-_time(timestamps[0])).total_seconds()
    if not 1<=seconds<=3600 or int(seconds)!=seconds:
        raise ValueError("Interval spacing must be 1 second to 1 hour.")
    return Profile(tuple(timestamps),tuple(load),tuple(gen),int(seconds),source_mode,
                   sha256(raw).hexdigest(),reference).validate()


def synthetic_profile(p,mode):
    p.validate()
    if mode not in MODES: raise ValueError("Unknown screening mode.")
    start=datetime(2025,1,1,tzinfo=timezone.utc)
    if mode==GRID:
        # Explicit stepped illustrative stress: not an actual data center waveform.
        load_factors=[.6]*5+[.8]*5+[1.0]*5+[1.1]*5+[.7]*5+[.95]*5+[.6]*5
        gen_factors=[1.0]*len(load_factors)
        sec=60
    else:
        # A repeated illustrative 24-hour profile; not an observed PV/wind resource.
        load_factors=[0]*48
        gen_factors=([0]*5+[.2,.5,.8,1.,1.1,1.1,1.,.9,.8,.6,.4,.2]+[0]*7)*2
        sec=3600
    rows=[dict(timestamp_utc=_label(start+timedelta(seconds=i*sec)),
               load_mw=float(p.load_mw*l),generation_mw=float(p.generation_mw*g))
          for i,(l,g) in enumerate(zip(load_factors,gen_factors))]
    return parse_profile(csv_bytes(rows),
        "Artificial stepped grid load or illustrative renewable profile scaled to the entered project; no measured data.",
        "Synthetic demonstration")


@dataclass(frozen=True)
class Candidate:
    name: str
    power_mw: float
    energy_mwh: float
    pcs_mva: float

    def project(self,p):
        return replace(p,bess_mw=_number(self.power_mw,"Candidate BESS MW"),
                       bess_mwh=_number(self.energy_mwh,"Candidate BESS MWh"),
                       pcs_mva=_number(self.pcs_mva,"Candidate PCS MVA")).validate()


def candidates(p,extra=""):
    """Always include no-BESS and configured project, plus up to four explicit alternatives."""
    p.validate()
    if not isinstance(extra,str) or len(extra)>1000:
        raise ValueError("Alternative entries must be short MW,MWh,MVA rows.")
    result=[Candidate("No BESS",0,0,0),Candidate("Configured BESS",p.bess_mw,p.bess_mwh,p.pcs_mva)]
    lines=[s.strip() for s in extra.splitlines() if s.strip()]
    if len(lines)>MAX_EXTRA:
        raise ValueError(f"At most {MAX_EXTRA} additional candidates.")
    for i,line in enumerate(lines,1):
        parts=line.split(",")
        if len(parts)!=3: raise ValueError("Each alternative requires MW,MWh,PCS MVA (three comma-separated numbers).")
        result.append(Candidate(f"Alternative {i}",*[_number(x,"Candidate rating") for x in parts]))
    for c in result: c.project(p)
    return result


def _check_and_summarize(p, profile, rows, mode):
    """Independent interval accounting checks, not simply the controller's status flags."""
    h=profile.hours; capacity=p.bess_mwh*p.soh
    initial=capacity*p.soc_initial; lo=capacity*p.soc_min; hi=capacity*p.soc_max
    energy=initial; previous=None
    imports=[]; exports=[]; import_excess=[]; export_excess=[]; ramp_excess=[]
    charging=[]; discharging=[]; curtailed=[]
    max_ac=max_dc=0.0
    for i,(r,l,g) in enumerate(zip(rows,profile.load,profile.generation)):
        if mode==GRID:
            b=r["bess_mw"]; net=r["grid_mw"]; c=max(0,-b); d=max(0,b); spill=0.
            ac=l-g+p.loss_mw+c-d-net
        else:
            c=r["charge_mw"]; d=r["discharge_mw"]; spill=r["curtailed_mw"]
            net=-r["export_mw"]
            ac=g-c+d-spill+net
        next_energy=r["stored_mwh"]
        dc=next_energy-energy-h*(c*p.eta_charge-d/p.eta_discharge)
        if not all(isfinite(v) for v in (net,c,d,spill,next_energy,ac,dc)):
            raise ValueError("Nonfinite value in controller result.")
        if (min(c,d,spill)<-TOL or max(c,d)>p.bess_mw+TOL or
            min(c,d)>TOL or not lo-TOL<=next_energy<=hi+TOL or
            abs(ac)>TOL or abs(dc)>TOL):
            raise ValueError(f"Independent BESS/energy balance QA failed at interval {i+1}.")
        if mode==RENEWABLE and (net>TOL or -net>p.export_limit_mw+TOL or c>max(0,g-p.export_limit_mw)+TOL):
            raise ValueError(f"Renewable export/capture QA failed at interval {i+1}.")
        imports.append(max(0,net)); exports.append(max(0,-net))
        import_excess.append(max(0,net-p.import_limit_mw)); export_excess.append(max(0,-net-p.export_limit_mw))
        if previous is not None and mode==GRID:
            ramp_excess.append(max(0,abs(net-previous)/(h*60)-p.ramp_target))
        charging.append(c*h); discharging.append(d*h); curtailed.append(spill*h)
        max_ac=max(max_ac,abs(ac)); max_dc=max(max_dc,abs(dc))
        r["timestamp_utc"]=profile.timestamps[i]
        r["net_import_mw"]=net
        r["independent_ac_balance_error_mw"]=ac
        r["independent_dc_balance_error_mwh"]=dc
        previous=net; energy=next_energy
    if len(rows)!=len(profile.timestamps): raise ValueError("Incomplete controller output.")
    charged=fsum(charging); discharged=fsum(discharging)
    expected_loss=charged*(1-p.eta_charge)+discharged*(1/p.eta_discharge-1)
    residual=charged-discharged-(energy-initial)-expected_loss
    if abs(residual)>TOL*max(1,len(rows)):
        raise ValueError("Whole-profile battery energy balance QA failed.")
    static=electrical(p)
    result=dict(
        intervals=len(rows),duration_h=len(rows)*h,bess_power_mw=p.bess_mw,
        nominal_dc_mwh=p.bess_mwh,pcs_mva=p.pcs_mva,
        usable_ac_mwh=battery(p)["usable_ac_mwh"],
        usable_duration_h=battery(p)["usable_duration_h"],
        peak_import_mw=max(imports),peak_export_mw=max(exports),
        import_mwh=fsum(imports)*h,export_mwh=fsum(exports)*h,
        import_exceedance_intervals=sum(v>TOL for v in import_excess),
        export_exceedance_intervals=sum(v>TOL for v in export_excess),
        import_excess_mwh=fsum(import_excess)*h,export_excess_mwh=fsum(export_excess)*h,
        max_import_excess_mw=max(import_excess),max_export_excess_mw=max(export_excess),
        ramp_exceedance_intervals=sum(v>TOL for v in ramp_excess) if mode==GRID else None,
        max_ramp_excess_mw_min=max(ramp_excess,default=0) if mode==GRID else None,
        curtailed_mwh=fsum(curtailed) if mode==RENEWABLE else None,
        charged_ac_mwh=charged,discharged_ac_mwh=discharged,
        initial_stored_dc_mwh=initial,final_stored_dc_mwh=energy,
        delta_stored_dc_mwh=energy-initial,conversion_loss_mwh=expected_loss,
        equivalent_usable_discharge_cycles=discharged/p.eta_discharge/(hi-lo) if hi>lo else None,
        static_poi_flag=any(not x['poi_limit_ok'] for x in static),
        static_normal_transformer_flag=any(not x['normal_capacity_ok'] for x in static),
        static_n1_transformer_flag=any(not x['n1_capacity_ok'] for x in static),
        chronological_normal_capacity_flag=max(max(imports),max(exports))/p.pf>p.transformers*p.transformer_mva+TOL,
        chronological_n1_capacity_flag=max(max(imports),max(exports))/p.pf>(p.transformers-1)*p.transformer_mva+TOL,
        max_ac_residual_mw=max_ac,max_dc_residual_mwh=max_dc,
        whole_profile_residual_mwh=residual,qa="Passed — numerical checks only")
    return result


def evaluate(p,profile,mode,extra=""):
    """Compare identical chronology, project parameters and initial SOC fraction."""
    p.validate(); profile.validate()
    if mode not in MODES: raise ValueError("Unknown screening mode.")
    if mode==RENEWABLE and (p.load_mw!=0 or p.loss_mw!=0 or any(profile.load)):
        raise ValueError("Renewable capture requires zero project facility load, zero fixed losses and zero profile load. Use grid support for mixed load/generation.")
    comparison=[]; traces={}; statics={}
    for candidate in candidates(p,extra):
        cp=candidate.project(p)
        if mode==GRID:
            rows=dispatch(cp,profile.load,profile.generation,profile.step_seconds/60)
        else:
            rows=renewable_dispatch(cp,profile.generation,profile.step_seconds/60)
        summary=_check_and_summarize(cp,profile,rows,mode)
        comparison.append({"candidate":candidate.name,**summary})
        traces[candidate.name]=rows
        statics[candidate.name]=electrical(cp)
    baseline=comparison[0]
    for row in comparison:
        row["peak_import_reduction_mw"]=baseline["peak_import_mw"]-row["peak_import_mw"]
        row["curtailment_reduction_mwh"]=baseline["curtailed_mwh"]-row["curtailed_mwh"] if mode==RENEWABLE else None
        row["export_change_mwh"]=row["export_mwh"]-baseline["export_mwh"]
    return comparison,traces,statics


def regional_context(p, history, days=365):
    """Observed EIA-930 demand context, never an input to project sizing."""
    if days not in (7,30,90,365): raise ValueError("Unsupported demand context window.")
    region=REGION_CODES.get(p.region)
    rows=history.get(region,[]) if region else []
    base={"region":region,"window_days":days,
          "source":"https://www.eia.gov/electricity/930-content/about.html",
          "interpretation":"Regional demand observations only; no local capacity or interconnection inference."}
    if not rows: return {**base,"status":"Not available"}
    end=max(hour(r["period"]) for r in rows)
    selected=window(rows,end,days)
    selected=sorted(selected,key=lambda r:r["period"])
    return {**base,"status":"Observed archive; not a live availability claim",
            "window_first_hour_utc":(end-timedelta(hours=days*24-1)).isoformat(),
            "window_last_hour_utc":end.isoformat(),
            "observation_sha256":sha256(csv_bytes(selected)).hexdigest(),
            "metrics":metrics(selected,end,days)}


def decision_register(p,assessment,rows,profile,mode):
    """Do not turn a numerical check or manual assertion into a compliance pass."""
    configured=rows[1]
    flags=(configured["static_poi_flag"],configured["static_normal_transformer_flag"],
           configured["static_n1_transformer_flag"],configured["chronological_normal_capacity_flag"],
           configured["chronological_n1_capacity_flag"],configured["import_exceedance_intervals"]>0,
           configured["export_exceedance_intervals"]>0, (configured["ramp_exceedance_intervals"] or 0)>0)
    rules=assessment["regulatory_screening"]
    unknown=sum(r["screening"]=="Insufficient classification data" for r in rules)
    output=[
        ("Numerical balance","Checked",configured["qa"],"Inspect interval and whole-profile QA."),
        ("Configured candidate electrical / chronological flags","Flags found" if any(flags) else "No modeled flags",
         "Static coincident nameplate cases and selected chronological profile; not all possible operating states.",
         "Review flag columns separately. Confirm limits against utility and OEM evidence."),
        ("Profile provenance","Synthetic only" if profile.source_mode=="Synthetic demonstration" else "User declared; unverified",
         profile.source_mode,"Independent measured/contractual profile validation."),
        ("Terminal SOC","Open",
         f"Configured candidate end minus start DC energy: {configured['delta_stored_dc_mwh']:.6g} MWh; equal terminal SOC not imposed.",
         "Evaluate repeated duty cycles and recharge; no sustainable-duty conclusion."),
        ("Regulatory applicability","Open",
         f"{len(rules)} published seed entries; {unknown} classification-unknown entries. "+assessment["classification"],
         "Confirm current tariff, enforceability, applicability, exemptions and TO/utility criteria."),
        ("Utility / TO","Open",p.utility or "Unknown","Confirm utility, transmission owner, POI and contractual import/export limits."),
        ("Electrical model / interconnection","Open","Aggregate constant-PF rating screen only.",
         "Perform utility-approved studies, short circuit, protection, P-Q and N-1 network validation."),
        ("RMS / EMT / ride-through","Open","No validated dynamic model or simulation integrated.",
         "Validate PSCAD / RMS OEM models, dynamic behavior and applicable study cases."),
        ("Market / commercial","Open","No price or settlement forecast used in candidate sizing.",
         "Use authorized data, tariffs, commercial model and qualified review separately."),
        ("Engineering release","Not approved","Screening is not sign-off.",
         "Independent engineering review, approvals, controlled project data and production hosting required.")
    ]
    return [dict(item=a,status=b,evidence=c,next_action=d) for a,b,c,d in output]


def _safe_csv(rows):
    # Spreadsheet-friendly export: neutralize user-entered formula-like text.
    def cell(v):
        if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")):
            return "'"+v
        return v
    return csv_bytes([{k:cell(v) for k,v in row.items()} for row in rows])


def _json(obj):
    return (json.dumps(obj,indent=2,sort_keys=True,allow_nan=False)+"\n").encode("utf-8")


def make_pack(p,profile,mode,rows,traces,statics,context):
    """Deterministic ZIP of the exact study result; no disk writes or network."""
    assessment=report(p)
    register=decision_register(p,assessment,rows,profile,mode)
    summary={"version":__version__,"mode":mode,"profile":{"source_mode":profile.source_mode,
        "declared_reference":profile.declared_reference,"original_sha256":profile.source_sha256,
        "normalized_sha256":sha256(csv_bytes(profile.rows())).hexdigest(),
        "interval_start_first":profile.timestamps[0],"interval_start_last":profile.timestamps[-1],
        "interval_seconds":profile.step_seconds,"row_count":len(profile.timestamps)},
        "project_input_status":"User-entered or illustrative benchmark assumptions; not independently approved.",
        "assessment_sha256":assessment["assessment_sha256"],"candidate_summary":rows,
        "regional_context":context,"decision_register":register,"limitations":list(LIMITATIONS)}
    notes=["# SRII integrated project screening","",
           "**PRELIMINARY ONLY — not engineering approval or an investment decision.**","",
           f"Release: {__version__}",f"Mode: {mode}",f"Profile: {profile.source_mode}",
           f"Interval: {profile.step_seconds} seconds; {len(profile.timestamps)} intervals",
           "","## Scope and limitations",*["- "+x for x in LIMITATIONS],
           "","## Readiness register",*[f"- {x['item']}: **{x['status']}** — {x['evidence']}" for x in register],
           "","## Files","- study.json: complete assumptions, summary and decision register",
           "- project_assessment.json / .md: controlled rule reference and preliminary project screen",
           "- candidates.csv and static_cases.csv: comparative rating and chronological screening",
           "- normalized_profile.csv and trace files: full interval data and audit columns",
           "- manifest.json: SHA-256 for each other file; integrity only, not publisher authentication",
           ""]
    files={"study.json":_json(summary),"project_assessment.json":_json(assessment),
           "project_assessment.md":markdown(assessment).encode("utf-8"),
           "decision_register.csv":_safe_csv(register),"candidates.csv":csv_bytes(rows),
           "normalized_profile.csv":csv_bytes(profile.rows()),
           "static_cases.csv":csv_bytes([{"candidate":name,**r} for name,cases in statics.items() for r in cases]),
           "README.md":"\n".join(notes).encode("utf-8")}
    for i,(name,trace) in enumerate(traces.items()):
        files[f"trace_{i:02d}.csv"]=csv_bytes([{"candidate":name,**r} for r in trace])
    manifest={"algorithm":"SHA-256","files":{name:{"sha256":sha256(data).hexdigest(),"bytes":len(data)}
                                for name,data in sorted(files.items())}}
    files["manifest.json"]=_json(manifest)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=0o600<<16
            z.writestr(info,data)
    return buf.getvalue(),summary
