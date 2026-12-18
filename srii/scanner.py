"""Bounded, source-allowlisted public document monitor. No automatic rule changes."""
import argparse, difflib, hashlib, io, json, re, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader
from .knowledge import DATA
from .intelligence import select_sources, classify_error
MAX_BYTES=15*1024*1024
MAX_TEXT=180000
WORDS=('large load','computational','ramp','interconnection','storage','battery','tariff','reliability','ride-through','market','generation','transmission')

def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def digest(text): return hashlib.sha256(text.encode()).hexdigest()
def atomic_json(path,obj):
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n',encoding='utf-8'); tmp.replace(path)
def read(path,default): return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default

def extract(raw,url,ctype):
    if raw.startswith(b'%PDF-'):
        pdf=PdfReader(io.BytesIO(raw))
        if len(pdf.pages)>150: raise ValueError('PDF exceeds extraction page cap; manual review required')
        text='\n'.join(p.extract_text() or '' for p in pdf.pages[:150]); links=[]
    elif 'html' in ctype or raw.lstrip().startswith(b'<'):
        soup=BeautifulSoup(raw,'html.parser')
        for tag in soup(['script','style','noscript','header','footer','nav']): tag.decompose()
        main=soup.find('main') or soup.find('article') or soup
        text=main.get_text(' ',strip=True)
        links=sorted(set((urljoin(url,a['href']).split('#')[0], ' '.join(a.get_text(' ',strip=True).split())[:160]) for a in main.find_all('a',href=True) if urlsplit(urljoin(url,a['href'])).scheme=='https' and any(w in (a.get_text(' ',strip=True)+' '+a['href']).lower() for w in WORDS)))[:200]
    else: raise ValueError('Unsupported response type')
    text=' '.join(text.split())
    if ('html' in ctype or raw.lstrip().startswith(b'<')) and any(marker in text.lower()[:500] for marker in ('access denied','verify you are human','attention required! | cloudflare','checking your browser','request blocked')):
        raise ValueError('Access restricted response; manual review required')
    if len(text)<80: raise ValueError('Empty or nonextractable document; manual review required')
    # Hash entire extracted content (within page cap), retain bounded excerpts only.
    fingerprint=digest(text+'\n'+json.dumps(links,ensure_ascii=False))
    return fingerprint,text[:MAX_TEXT],links

def fetch(source):
    url=source['url']; host=urlsplit(url).hostname
    if urlsplit(url).scheme!='https' or not host: raise ValueError('HTTPS sources only')
    with requests.get(url,headers={'User-Agent':'SRII-public-source-monitor/0.2 (low-frequency research; contact site owner if needed)'},timeout=(8,20),stream=True,allow_redirects=False) as r:
        if 300<=r.status_code<400: raise ValueError('Redirect: review and update approved URL manually')
        r.raise_for_status(); raw=bytearray()
        for chunk in r.iter_content(65536):
            raw.extend(chunk)
            if len(raw)>MAX_BYTES: raise ValueError('Document exceeds size limit')
        return extract(bytes(raw),url,r.headers.get('Content-Type',''))

def scan(sources, state, events, fetcher=fetch, pause=1):
    updated=dict(state); events=list(events); stamp=now()
    for src in sources:
        key=src['id']; old=updated.get(key,{})
        try:
            sha,text,links=fetcher(src)
            previous = old if old.get('url') == src['url'] else {}
            changed=previous.get('sha256')!=sha; kind='Baseline' if not previous.get('sha256') else 'Changed' if changed else 'Unchanged'
            if changed:
                oldlinks={x[0] for x in previous.get('links',[])}; newlinks=[list(x) for x in links if x[0] not in oldlinks][:25]
                # bounded changed excerpts for review; no full publisher text committed
                old_tokens=previous.get('sample','').split(); new_tokens=text.split()[:25]; diff=list(difflib.unified_diff([' '.join(old_tokens[i:i+20]) for i in range(0,len(old_tokens),20)],[' '.join(new_tokens[i:i+20]) for i in range(0,len(new_tokens),20)],lineterm='',n=1))
                event_id=digest(key+str(previous.get('sha256'))+sha+stamp)[:20]
                events.append({'event_id':event_id,'source_id':key,'region':src['region'],'category':src['category'],'url':src['url'],'detected_at':stamp,'kind':kind,'old_sha256':previous.get('sha256'),'new_sha256':sha,'candidate_links':newlinks,'keywords':[w for w in WORDS if w in text.lower()],'diff_preview':'\n'.join(diff)[:500] if kind=='Changed' else '', 'review_status':'Pending'})
            updated[key]={'url':src['url'],'sha256':sha,'sample':' '.join(text.split()[:25]),'links':links,'last_attempt':stamp,'last_success':stamp,'status':kind,'error':''}
        except Exception as exc:
            response=getattr(exc,'response',None); code=getattr(response,'status_code',None)
            # Keep baseline URL and evidence on error; do not attach an old hash to a replacement endpoint.
            updated[key]={**old,'attempt_url':src['url'],'last_attempt':stamp,'status':'Error','error_class':classify_error(exc,code),'error':f'{type(exc).__name__}: {str(exc)[:250]}'}
        if pause: time.sleep(pause)
    return updated,events[-1000:]

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--source',action='append'); ap.add_argument('--scheduled',action='store_true',help='Scan only explicitly approved registry entries'); ap.add_argument('--data-dir',type=Path,default=DATA); a=ap.parse_args(); d=a.data_dir
    try: sources=select_sources(read(d/'sources.json',[]),a.source,a.scheduled)
    except ValueError as exc: ap.error(str(exc))
    if not sources:
        print('No approved sources selected; no network requests made.'); return
    state,events=scan(sources,read(d/'scan_state.json',{}),read(d/'events.json',[])); atomic_json(d/'scan_state.json',state); atomic_json(d/'events.json',events)
    for s in sources: print(s['id'],state[s['id']]['status'],state[s['id']].get('error',''))
    if all(state[s['id']]['status']=='Error' for s in sources): print('WARNING: all source fetches failed; no fresh market data.')
if __name__=='__main__': main()
