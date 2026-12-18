import json, sqlite3, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; DATA=ROOT/'data'

def rulebook():
    return json.loads((DATA/'rules.json').read_text(encoding='utf-8'))

def initialize(path=DATA/'knowledge.sqlite'):
    book=rulebook(); sources=json.loads((DATA/'sources.json').read_text(encoding='utf-8'))
    with sqlite3.connect(path) as db:
        db.executescript('CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT); CREATE TABLE IF NOT EXISTS rules(id TEXT PRIMARY KEY,record TEXT NOT NULL); CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY,record TEXT NOT NULL);')
        db.execute('DELETE FROM rules'); db.execute('DELETE FROM sources')
        db.executemany('INSERT INTO rules VALUES (?,?)',[(r['id'],json.dumps(r,sort_keys=True)) for r in book['rules']]); db.executemany('INSERT INTO sources VALUES (?,?)',[(r['id'],json.dumps(r,sort_keys=True)) for r in sources]); db.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)',('revision',book['revision'])); db.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)',('rulebook_sha256',hashlib.sha256((DATA/'rules.json').read_bytes()).hexdigest()))

def read_rules():
    path=DATA/'knowledge.sqlite'; book=rulebook()
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
        revision=db.execute("SELECT value FROM metadata WHERE key='revision'").fetchone()[0]; digest=db.execute("SELECT value FROM metadata WHERE key='rulebook_sha256'").fetchone()[0]
        if revision!=book['revision'] or digest!=hashlib.sha256((DATA/'rules.json').read_bytes()).hexdigest(): raise ValueError('Rule database mismatch; rebuild using python -m srii.knowledge')
        records=[json.loads(x[0]) for x in db.execute('SELECT record FROM rules ORDER BY id')]
    if records!=sorted(book['rules'],key=lambda x:x['id']): raise ValueError('SQLite rules differ from controlled source')
    return book,records

def assessment(p):
    p.validate(); book,rules=read_rules()
    if p.region!='MISO': return [],'No verified rules encoded for this jurisdiction.'
    values={r['scope']:r.get('value') for r in rules if r['scope'] in ('large_threshold','it_threshold')}
    large=False if p.load_mw<values['large_threshold'] or p.coordinated=='No' else True if p.coordinated=='Yes' else None
    comp=False if large is False or (p.it_mw is not None and p.it_mw<values['it_threshold']) else True if large and p.it_mw is not None else None
    out=[]
    for r in rules:
        scope=r['scope']; applies=large if scope in ('large','large_threshold') else comp
        label='Candidate applicable' if applies is True else 'Threshold/scope not met' if applies is False else 'Insufficient classification data'
        out.append({**r,'url':book['url'],'screening':label,'authority_status':'Published; project enforceability unverified','review':'Check tariff, exemptions, SCD and TO criteria'})
    return out, f'Large load screening: {large if large is not None else "undetermined"}; computational load: {comp if comp is not None else "undetermined"}. Not a compliance determination.'
if __name__=='__main__': initialize()
