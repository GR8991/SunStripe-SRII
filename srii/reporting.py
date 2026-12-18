from dataclasses import asdict
import json, hashlib, csv, io
from . import __version__
from .engineering import electrical,battery,ramp_step
from .knowledge import assessment,rulebook

def report(p):
    rules,classification=assessment(p); book=rulebook(); e=electrical(p); b=battery(p)
    gaps=['Transmission capacity and short-circuit duty not demonstrated','OEM P-Q, load profile and dynamic models not validated','No interconnection approval or simulation evidence','Constant net PF and coincident generation/nameplate assumed; transformer screening is aggregate only']
    if not p.utility: gaps.append('Transmission owner/utility unknown')
    if not p.service_date: gaps.append('Service commencement date unknown')
    if p.it_mw is None and 'Data Center' in p.technology: gaps.append('IT demand not provided; computational load classification unresolved')
    if any(not r['poi_limit_ok'] for r in e): gaps.append('One or more coincident operating cases exceed proposed import/export bounds')
    if any(not r['n1_capacity_ok'] for r in e): gaps.append('One or more cases exceed aggregate N-1 transformer capacity')
    study=['Load flow / reactive capability','N-1 contingency','Short circuit and protection','Harmonics and resonance','RMS dynamic stability','EMT and ride-through','Model quality and validation']
    if 'Data Center' in p.technology: study+=['Load acceptance/rejection','Ramp mitigation and BESS trip','UPS and cooling response']
    payload={'version':__version__,'rule_revision':book['revision'],'project':asdict(p),'classification':classification,'regulatory_screening':rules,'electrical':e,'battery':b,'ideal_ramp_steps':[ramp_step(p,s) for s in [-150,-100,-50,50,100,150]],'study_candidates':study,'risks_and_limitations':gaps,'verdict':'Preliminary screening only; compliance and interconnection not demonstrated'}
    payload['assessment_sha256']=hashlib.sha256(json.dumps(payload,sort_keys=True,allow_nan=False).encode()).hexdigest(); return payload

def markdown(r):
    out=['# SunStripe SRII — Preliminary project assessment','',r['verdict'],'',f"Rule revision: {r['rule_revision']}",f"Assessment SHA-256: {r['assessment_sha256']}",'','## Project inputs and assumptions']
    out.extend(f'- {k}: {v}' for k,v in r['project'].items()); out.extend(['','## Regulatory screening',r['classification']]); out.extend(f"- {x['id']} | {x['clause']} | {x['screening']} | {x['summary']} | {x['url']}" for x in r['regulatory_screening']); out.extend(['','## Electrical scenarios','|Mode|Net MW|MVA|HV A|N-1 capacity OK|POI bound OK|','|---|---:|---:|---:|---|---|']); out.extend(f"|{x['mode']}|{x['net_mw']:.2f}|{x['mva']:.2f}|{x['hv_a']:.2f}|{x['n1_capacity_ok']}|{x['poi_limit_ok']}|" for x in r['electrical']); out+=['','## BESS']; out.extend(f'- {k}: {v}' for k,v in r['battery'].items()); out+=['','## Study candidates (not universal mandates)']; out.extend('- '+s for s in r['study_candidates']); out+=['','## Risks and limitations']; out.extend('- '+s for s in r['risks_and_limitations']); return '\n'.join(out)+'\n'

def csv_bytes(rows):
    if not rows: return b''
    buf=io.StringIO(); w=csv.DictWriter(buf,fieldnames=list(dict.fromkeys(k for row in rows for k in row))); w.writeheader(); w.writerows(rows); return buf.getvalue().encode()
