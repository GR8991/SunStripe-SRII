"""Optional EIA-930 hourly demand adapter. Free non-AI API key required."""
import os, math
from datetime import datetime
import requests
from .scanner import atomic_json,read,now
from .knowledge import DATA
URL='https://api.eia.gov/v2/electricity/rto/region-data/data/'
REGIONS=['MISO','ERCO','PJM','SWPP','CISO','NYIS','ISNE']

def parse(payload,region):
    records=payload['response']['data']; out={}
    for r in records:
        if r.get('respondent')!=region or r.get('type')!='D' or r.get('value') is None: continue
        value=float(r['value']); period=r['period']; t=datetime.fromisoformat(period)
        if 'T' not in period or t.minute or t.second or t.microsecond: raise ValueError('Unexpected EIA period format')
        if not math.isfinite(value) or value<0: continue
        unit=r.get('value-units','')
        if unit.lower() not in ('megawatthours','megawatt hours','mwh'): raise ValueError('Unexpected EIA units')
        if period in out and out[period]['demand_mwh']!=value: raise ValueError('Conflicting duplicate EIA period')
        out[period]={'period':period,'region':region,'demand_mwh':value,'unit':'MWh per hour'}
    if not out: raise ValueError('No validated demand observations')
    return sorted(out.values(),key=lambda x:x['period'])

def fetch(region,key):
    params={'api_key':key,'frequency':'hourly','data[0]':'value','facets[respondent][]':region,'facets[type][]':'D','sort[0][column]':'period','sort[0][direction]':'desc','length':168}
    try:
        response=requests.get(URL,params=params,timeout=25)
        if response.status_code!=200: raise ValueError('EIA HTTP '+str(response.status_code))
        return parse(response.json(),region)
    except requests.RequestException: raise ValueError('EIA network error') from None

def main():
    key=os.getenv('EIA_API_KEY'); path=DATA/'market.json'; state=read(path,{})
    if not key: print('EIA API key not configured; market demand ingestion skipped.'); return
    for region in REGIONS:
        try:
            rows=fetch(region,key); stamp=now(); state[region]={'status':'Success','checked_at':stamp,'last_success':stamp,'rows':rows}
        except Exception as exc:
            old=state.get(region,{}); state[region]={**old,'last_success':old.get('last_success') or (old.get('checked_at') if old.get('status')=='Success' else None),'status':'Error','checked_at':now(),'error':type(exc).__name__}
    atomic_json(path,state); print('EIA demand status:',{k:v['status'] for k,v in state.items()})
if __name__=='__main__': main()
