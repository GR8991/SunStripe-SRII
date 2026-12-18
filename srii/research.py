"""Public research metadata register. It cannot approve or modify engineering rules."""
import argparse
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from .knowledge import DATA

def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def write(path, value):
    path=Path(path); tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    tmp.replace(path)

def catalog_rows(catalog, sources, evidence, region='All'):
    byid={s['id']:s['url'] for s in sources}
    result=[]
    for c in catalog:
        if region!='All' and c['region'] not in (region,'USA'):
            continue
        records=[e for e in evidence if e['topic_id']==c['id']]
        result.append({'topic_id':c['id'],'region':c['region'],'topic':c['topic'],
                       'research_task':c['task'],'source_links':'\n'.join([byid[i] for i in c['source_ids']]+[r['url'] for r in c['references']]),
                       'evidence_count':len(records),'pending_count':sum(e['status']=='Pending review' for e in records),
                       'authority':'Research only — never an encoded requirement'})
    return result

def add(topic, url, title, revision, clause, observed, finding, *, data_dir=DATA):
    d=Path(data_dir); path=d/'research_evidence.json'
    if topic not in {c['id'] for c in load(d/'research_catalog.json')}:
        raise ValueError('Unknown research topic')
    u=urlsplit(url)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ValueError('Public HTTPS document URL without credentials, query or fragment required')
    values=[title,revision,clause,finding]
    if any(not v.strip() or len(v)>1000 for v in values):
        raise ValueError('Title, revision, clause and paraphrased finding required (max 1000 characters each)')
    day=date.fromisoformat(observed)
    if day>datetime.now(timezone.utc).date():
        raise ValueError('Observation date cannot be in the future')
    row={'topic_id':topic,'url':url,'title':title.strip(),'document_revision':revision.strip(),
         'clause':clause.strip(),'observed_date':day.isoformat(),'finding':finding.strip()}
    key=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()[:20]
    entries=load(path)
    previous=next((e for e in entries if e['id']==key),None)
    if previous: return previous
    row.update(id=key,status='Pending review',registered_at=datetime.now(timezone.utc).isoformat(),
               authority='User-entered candidate; not independently authenticated or activated')
    write(path,entries+[row]); return row

def decide(key, reviewer, decision, note, *, data_dir=DATA):
    if decision not in ('Evidence checked','Rejected') or not reviewer.strip() or not note.strip():
        raise ValueError('Reviewer, decision and rationale required')
    path=Path(data_dir)/'research_evidence.json'; entries=load(path)
    row=next((e for e in entries if e['id']==key),None)
    if not row: raise ValueError('Unknown evidence ID')
    if row['status']!='Pending review': raise ValueError('Evidence already reviewed; add a revised record if necessary')
    row.update(status=decision,reviewer=reviewer.strip(),review_note=note.strip(),
               reviewed_at=datetime.now(timezone.utc).isoformat(),
               authority='Maintainer disposition only; not an encoded or enforceable requirement')
    write(path,entries); return row

def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('list')
    a=sub.add_parser('add')
    for field in ('topic','url','title','revision','clause','observed','finding'):
        a.add_argument('--'+field,required=True)
    r=sub.add_parser('review'); r.add_argument('id'); r.add_argument('--reviewer',required=True)
    r.add_argument('--decision',required=True,choices=['Evidence checked','Rejected']); r.add_argument('--note',required=True)
    args=p.parse_args()
    try:
        if args.cmd=='list': result=load(DATA/'research_evidence.json')
        elif args.cmd=='add': result=add(args.topic,args.url,args.title,args.revision,args.clause,args.observed,args.finding)
        else: result=decide(args.id,args.reviewer,args.decision,args.note)
        print(json.dumps(result,indent=2,ensure_ascii=False))
    except (ValueError,OSError) as exc: p.exit(1, f'ERROR: {exc}\n')
if __name__=='__main__': main()
