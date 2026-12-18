"""Deterministic hourly threshold replay, not an optimizer or financial forecast."""
from dataclasses import dataclass
import math
from .prices import coverage, utc_hour, HOUR, MAX_HOURS


@dataclass(frozen=True)
class ReplayConfig:
    energy_mwh: float
    charge_mw: float
    discharge_mw: float
    import_limit_mw: float
    export_limit_mw: float
    soc_min: float
    soc_max: float
    soc_initial: float
    eta_charge: float
    eta_discharge: float
    buy_at_or_below: float
    sell_at_or_above: float
    fee_usd_mwh: float
    wear_usd_mwh_discharged: float

    def validate(self):
        if not all(math.isfinite(v) for v in vars(self).values()):
            raise ValueError("All replay assumptions must be finite.")
        if not 0 < self.energy_mwh <= 1_000_000:
            raise ValueError("Nominal DC storage energy must be positive and bounded.")
        if not all(0<=x<=1_000_000 for x in (self.charge_mw,self.discharge_mw,self.import_limit_mw,self.export_limit_mw)):
            raise ValueError("AC MW ratings and limits must be nonnegative and bounded.")
        if not 0<=self.soc_min<=self.soc_initial<=self.soc_max<=1 or self.soc_min>=self.soc_max:
            raise ValueError("Confirm SOC minimum, maximum and initial fractions.")
        if not .001 <= self.eta_charge <= 1 or not .001 <= self.eta_discharge <= 1:
            raise ValueError("Efficiencies must lie in [0.001, 1].")
        if self.buy_at_or_below>=self.sell_at_or_above:
            raise ValueError("Charge threshold must be below discharge threshold.")
        if not 0<=self.fee_usd_mwh<=1_000_000 or not 0<=self.wear_usd_mwh_discharged<=1_000_000:
            raise ValueError("Fees and wear costs must be nonnegative and bounded.")
        return self


def replay(rows,cfg):
    cfg.validate()
    rows=sorted(rows,key=lambda r:r["period_utc"])
    if not rows or len(rows)>MAX_HOURS:
        raise ValueError("Replay requires 1–8784 consecutive hourly prices.")
    if len({(r["node"],r["market"]) for r in rows})!=1:
        raise ValueError("Replay only one node and market series at a time.")
    if coverage(rows)["missing_hours"]:
        raise ValueError("Replay blocked: missing hourly prices. No gap filling.")
    lo=cfg.energy_mwh*cfg.soc_min; hi=cfg.energy_mwh*cfg.soc_max
    target=soc=cfg.energy_mwh*cfg.soc_initial
    ch_cap=min(cfg.charge_mw,cfg.import_limit_mw)*cfg.eta_charge
    dis_cap=min(cfg.discharge_mw,cfg.export_limit_mw)/cfg.eta_discharge
    results=[]
    for i,row in enumerate(rows):
        price=row["lmp_usd_mwh"]
        if not math.isfinite(price): raise ValueError("Invalid replay price.")
        before=soc
        if price<=cfg.buy_at_or_below:
            desired=min(hi,soc+ch_cap)
        elif price>=cfg.sell_at_or_above:
            desired=max(lo,soc-dis_cap)
        else:
            desired=soc
        # Make terminal SOC feasible using only remaining interval count, not future prices.
        left=len(rows)-i-1
        lower=max(lo,target-left*ch_cap,soc-dis_cap)
        upper=min(hi,target+left*dis_cap,soc+ch_cap)
        if lower>upper+1e-8:
            raise ValueError("Terminal SOC reachability failed.")
        soc=min(upper,max(lower,desired))
        delta=soc-before
        charge=max(0,delta)/cfg.eta_charge
        discharge=max(0,-delta)*cfg.eta_discharge
        purchase=price*charge
        sales=price*discharge
        fees=cfg.fee_usd_mwh*(charge+discharge)
        wear=cfg.wear_usd_mwh_discharged*discharge
        residual=soc-before-(charge*cfg.eta_charge-discharge/cfg.eta_discharge)
        results.append(dict(period_utc=row["period_utc"],lmp_usd_mwh=price,
            charge_ac_mwh=charge,discharge_ac_mwh=discharge,soc_dc_mwh=soc,
            soc_pct=100*soc/cfg.energy_mwh,charge_cost_usd=purchase,discharge_value_usd=sales,
            fees_usd=fees,wear_proxy_usd=wear,net_screening_margin_usd=sales-purchase-fees-wear,
            terminal_adjustment=abs(soc-desired)>1e-7,balance_residual_mwh=residual))
    def total(key): return math.fsum(r[key] for r in results)
    c=total("charge_ac_mwh"); d=total("discharge_ac_mwh")
    tol=1e-7*max(1,cfg.energy_mwh)
    if abs(soc-target)>tol or any(abs(r["balance_residual_mwh"])>tol or
            not lo-tol<=r["soc_dc_mwh"]<=hi+tol or
            r["charge_ac_mwh"]>min(cfg.charge_mw,cfg.import_limit_mw)+tol or
            r["discharge_ac_mwh"]>min(cfg.discharge_mw,cfg.export_limit_mw)+tol or
            (r["charge_ac_mwh"]>tol and r["discharge_ac_mwh"]>tol) for r in results):
        raise ValueError("Internal replay constraint check failed.")
    summary=dict(intervals=len(results),charged_ac_mwh=c,discharged_ac_mwh=d,
        conversion_loss_mwh=c-d-(soc-target),initial_dc_mwh=target,final_dc_mwh=soc,
        equivalent_usable_discharge_cycles=(d/cfg.eta_discharge)/(hi-lo),
        charge_cost_usd=total("charge_cost_usd"),discharge_value_usd=total("discharge_value_usd"),
        gross_energy_margin_usd=total("discharge_value_usd")-total("charge_cost_usd"),
        fees_usd=total("fees_usd"),wear_proxy_usd=total("wear_proxy_usd"),
        net_screening_margin_usd=total("net_screening_margin_usd"),
        terminal_adjustment_hours=sum(r["terminal_adjustment"] for r in results),
        maximum_balance_residual_mwh=max(abs(r["balance_residual_mwh"]) for r in results))
    return summary,results
