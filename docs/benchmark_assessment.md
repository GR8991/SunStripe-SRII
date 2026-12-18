# SunStripe SRII — Preliminary project assessment

Preliminary screening only; compliance and interconnection not demonstrated

Rule revision: 2026-12-16-p0
Assessment SHA-256: e625e9a16e558e1b4c55b1641bcfc2a879b9495c768c5dd405fa955eeeb7f98f

## Project inputs and assumptions
- region: MISO
- technology: AI Data Center + BESS
- load_mw: 500
- it_mw: None
- generation_mw: 0
- poi_kv: 345
- mv_kv: 34.5
- bess_mw: 100
- bess_mwh: 200
- pf: 0.95
- soc_min: 0.05
- soc_max: 0.95
- soc_initial: 0.5
- eta_charge: 0.95
- eta_discharge: 0.95
- soh: 1
- import_limit_mw: 500
- export_limit_mw: 0
- transformers: 4
- transformer_mva: 225
- pcs_mva: 105.2631578947
- loss_mw: 0
- ramp_target: 25
- coordinated: Unknown
- utility: 
- service_date: 
- tariff_review: Not verified

## Regulatory screening
Large load screening: undetermined; computational load: undetermined. Not a compliance determination.
- MISO-LL-001 | 2.3, p9 | Insufficient classification data | Threshold for coordinated transmission-withdrawal facility demand; exclusive storage charging excluded. | https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf
- MISO-LL-002 | 5.2.3, p32 | Insufficient classification data | IT demand threshold within a qualifying large load. | https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf
- MISO-LL-003 | 10.4–10.5, pp65–66 | Insufficient classification data | Normal aggregate POW upward and downward one-minute endpoint ramp criterion; stricter local criteria and exceptions may apply. | https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf
- MISO-LL-004 | 3.2–3.4 | Insufficient classification data | Facility data, planning models and model quality review; confirm detailed submission scope. | https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf
- MISO-LL-005 | 3.3.4 | Insufficient classification data | Review EMT model submission and qualification requirements. | https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf
- MISO-LL-006 | 4 | Insufficient classification data | Operational readiness review before service commencement. | https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf
- MISO-LL-007 | 6; 2.10 | Insufficient classification data | Telemetry implementation timing must be checked. | https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf
- MISO-LL-008 | 7; 2.10 | Insufficient classification data | Operational forecasting requirements. | https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf
- MISO-LL-009 | 8.4; 2.10 | Insufficient classification data | Transmission owner PMU at applicable POW; confirm responsibility and timing. | https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf
- MISO-LL-010 | 9 | Insufficient classification data | Voltage and frequency disturbance ride-through and recovery; retrieve applicable detailed test envelope. | https://cdn.misoenergy.org/BPM-033%20Large%20Loads800387.pdf

## Electrical scenarios
|Mode|Net MW|MVA|HV A|N-1 capacity OK|POI bound OK|
|---|---:|---:|---:|---|---|
|Discharge|400.00|421.05|704.62|True|True|
|Idle|500.00|526.32|880.78|True|True|
|Charge|600.00|631.58|1056.93|True|False|

## BESS
- effective_dc_mwh: 200
- usable_ac_mwh: 170.99999999999997
- nominal_duration_h: 2.0
- usable_duration_h: 1.7099999999999997
- discharge_headroom_ac_mwh: 85.5
- charge_headroom_ac_mwh: 94.73684210526315
- full_power_q_mvar: 32.868410517768325
- campus_q_mvar: 164.3420525894316

## Study candidates (not universal mandates)
- Load flow / reactive capability
- N-1 contingency
- Short circuit and protection
- Harmonics and resonance
- RMS dynamic stability
- EMT and ride-through
- Model quality and validation
- Load acceptance/rejection
- Ramp mitigation and BESS trip
- UPS and cooling response

## Risks and limitations
- Transmission capacity and short-circuit duty not demonstrated
- OEM P-Q, load profile and dynamic models not validated
- No interconnection approval or simulation evidence
- Constant net PF and coincident generation/nameplate assumed; transformer screening is aggregate only
- Transmission owner/utility unknown
- Service commencement date unknown
- IT demand not provided; computational load classification unresolved
- One or more coincident operating cases exceed proposed import/export bounds
