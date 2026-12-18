from dataclasses import dataclass, asdict
from math import sqrt, isfinite

@dataclass(frozen=True)
class Project:
    region: str = 'MISO'
    technology: str = 'AI Data Center + BESS'
    load_mw: float = 500
    it_mw: float | None = None
    generation_mw: float = 0
    poi_kv: float = 345
    mv_kv: float = 34.5
    bess_mw: float = 100
    bess_mwh: float = 200
    pf: float = .95
    soc_min: float = .05
    soc_max: float = .95
    soc_initial: float = .5
    eta_charge: float = .95
    eta_discharge: float = .95
    soh: float = 1
    import_limit_mw: float = 500
    export_limit_mw: float = 0
    transformers: int = 4
    transformer_mva: float = 225
    pcs_mva: float = 105.2631578947
    loss_mw: float = 0
    ramp_target: float = 25
    coordinated: str = 'Unknown'
    utility: str = ''
    service_date: str = ''
    tariff_review: str = 'Not verified'

    def validate(self):
        for k,v in asdict(self).items():
            if isinstance(v,(int,float)) and (not isfinite(v) or v < 0):
                raise ValueError(f'{k} must be finite and nonnegative')
        if self.it_mw is not None and not 0 <= self.it_mw <= self.load_mw: raise ValueError('IT demand must be within facility demand')
        if not (0 < self.pf <= 1 and self.poi_kv > 0 and self.mv_kv > 0 and self.ramp_target > 0): raise ValueError('Voltage, PF and ramp target must be positive; PF <= 1')
        if not (0 <= self.soc_min <= self.soc_initial <= self.soc_max <= 1 and self.soc_min < self.soc_max): raise ValueError('Invalid SOC window')
        if not (0 < self.eta_charge <= 1 and 0 < self.eta_discharge <= 1 and 0 < self.soh <= 1): raise ValueError('Efficiency and SOH must be in (0,1]')
        if self.transformers < 1 or int(self.transformers) != self.transformers or self.transformer_mva <= 0: raise ValueError('Invalid transformer configuration')
        if self.bess_mw > self.pcs_mva or (self.bess_mw > 0) != (self.bess_mwh > 0): raise ValueError('PCS MVA must cover BESS MW; energy and power must both be positive or zero')
        return self

def current(p_mw,kv,pf): return abs(p_mw)*1000/(sqrt(3)*kv*pf)

def electrical(p):
    p.validate(); results=[]
    cap=p.transformers*p.transformer_mva; n1=(p.transformers-1)*p.transformer_mva
    for label, b in [('Discharge',p.bess_mw),('Idle',0),('Charge',-p.bess_mw)]:
        net=p.load_mw-p.generation_mw-b+p.loss_mw
        s=abs(net)/p.pf
        results.append(dict(mode=label,net_mw=net,mva=s,hv_a=current(net,p.poi_kv,p.pf),mv_a=current(net,p.mv_kv,p.pf),normal_loading_pct=100*s/cap,n1_loading_pct=100*s/n1 if n1 else None,normal_capacity_ok=s<=cap,n1_capacity_ok=s<=n1,poi_limit_ok=-p.export_limit_mw<=net<=p.import_limit_mw))
    return results

def battery(p):
    p.validate(); cap=p.bess_mwh*p.soh; usable=cap*(p.soc_max-p.soc_min)*p.eta_discharge
    return dict(effective_dc_mwh=cap,usable_ac_mwh=usable,nominal_duration_h=p.bess_mwh/p.bess_mw if p.bess_mw else None,usable_duration_h=usable/p.bess_mw if p.bess_mw else None,discharge_headroom_ac_mwh=cap*(p.soc_initial-p.soc_min)*p.eta_discharge,charge_headroom_ac_mwh=cap*(p.soc_max-p.soc_initial)/p.eta_charge,full_power_q_mvar=sqrt(max(0,p.pcs_mva**2-p.bess_mw**2)),campus_q_mvar=p.load_mw*sqrt(1/p.pf**2-1))

def ramp_step(p,step_mw,ramp=None):
    p.validate(); rate=p.ramp_target if ramp is None else ramp
    if not isfinite(step_mw) or not isfinite(rate) or rate<=0: raise ValueError('Finite step and positive ramp required')
    a=abs(step_mw); e=a*a/(120*rate); b=battery(p)
    head=b['discharge_headroom_ac_mwh'] if step_mw>=0 else b['charge_headroom_ac_mwh']
    return dict(step_mw=step_mw,target_mw_min=rate,required_mw=a,required_ac_mwh=e,transition_min=a/rate,headroom_ac_mwh=head,power_ok=a<=p.bess_mw,energy_ok=e<=head+1e-9,ideal_feasible=a<=p.bess_mw and e<=head+1e-9)

def dispatch(p,load,gen,dt_minutes):
    """Piecewise-constant interval averages. Greedy ramp following, no forecast; hard SOC/power bounds.
    POI bounds prioritized over ramp when jointly possible. Unavoidable violations flagged, not hidden.
    """
    p.validate()
    if not isfinite(dt_minutes) or dt_minutes<=0 or len(load)!=len(gen) or not len(load): raise ValueError('Valid nonempty equal-length profiles and positive interval required')
    if any(not isfinite(x) or x<0 for x in list(load)+list(gen)): raise ValueError('Profiles must be finite and nonnegative')
    h=dt_minutes/60; cap=p.bess_mwh*p.soh; e=cap*p.soc_initial; lo=cap*p.soc_min; hi=cap*p.soc_max; prev=None; rows=[]
    for i,(l,g) in enumerate(zip(load,gen)):
        raw=l-g+p.loss_mw
        minb=-min(p.bess_mw,max(0,hi-e)/(h*p.eta_charge)); maxb=min(p.bess_mw,max(0,e-lo)*p.eta_discharge/h)
        desired=raw if prev is None else min(max(raw,prev-p.ramp_target*dt_minutes),prev+p.ramp_target*dt_minutes)
        desired=min(max(desired,-p.export_limit_mw),p.import_limit_mw)
        b=min(max(raw-desired,minb),maxb); net=raw-b
        old=e; e=e-h*b/p.eta_discharge if b>=0 else e-h*b*p.eta_charge
        e=min(max(e,lo),hi); delta=e-old
        ramp=None if prev is None else (net-prev)/dt_minutes
        rows.append(dict(interval=i,load_mw=l,generation_mw=g,bess_mw=b,grid_mw=net,soc_pct=e/cap*100 if cap else None,stored_mwh=e,delta_stored_mwh=delta,energy_balance_error_mwh=delta+(h*b/p.eta_discharge if b>=0 else h*b*p.eta_charge),ramp_mw_min=ramp,import_excess_mw=max(0,net-p.import_limit_mw),export_excess_mw=max(0,-p.export_limit_mw-net),ramp_excess_mw_min=max(0,abs(ramp)-p.ramp_target) if ramp is not None else None))
        prev=net
    return rows

def renewable_dispatch(p,generation,dt_minutes):
    """Export-only curtailment recovery: charge from surplus, discharge into headroom.
    No grid charging; no forecast or price optimization. Loss MW excluded; generation measured at AC bus."""
    p.validate()
    if not isfinite(dt_minutes) or dt_minutes<=0 or not len(generation) or any(not isfinite(x) or x<0 for x in generation): raise ValueError('Invalid generation profile or interval')
    h=dt_minutes/60; cap=p.bess_mwh*p.soh; e=cap*p.soc_initial; lo=cap*p.soc_min; hi=cap*p.soc_max; out=[]
    for i,g in enumerate(generation):
        surplus=max(0,g-p.export_limit_mw); c=min(surplus,p.bess_mw,max(0,hi-e)/(h*p.eta_charge)); d=min(max(0,p.export_limit_mw-g),p.bess_mw,max(0,e-lo)*p.eta_discharge/h); spill=surplus-c; old=e; e+=h*(c*p.eta_charge-d/p.eta_discharge); e=min(max(e,lo),hi)
        export=g-c+d-spill
        out.append(dict(interval=i,generation_mw=g,charge_mw=c,discharge_mw=d,export_mw=export,curtailed_mw=spill,baseline_curtailed_mw=surplus,soc_pct=100*e/cap if cap else None,stored_mwh=e,energy_balance_error_mwh=(e-old)-h*(c*p.eta_charge-d/p.eta_discharge),ac_balance_error_mw=g-c+d-spill-export))
    return out
