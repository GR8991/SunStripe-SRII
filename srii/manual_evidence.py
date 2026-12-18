"""Local manual source evidence intake; never updates scanner status or rules."""
import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone, date
from pathlib import Path
from urllib.parse import urlsplit
from .knowledge import DATA
from .scanner import read, atomic_json

ALLOWED = {'.pdf', '.xlsx', '.csv', '.txt', '.json', '.html'}
LIMIT = 100 * 1024 * 1024


def register(source_id, file, url, title, publication_date=None, *, data_dir=DATA, root=None):
    data_dir = Path(data_dir)
    root = Path(root) if root is not None else data_dir.parent / 'private' / 'manual_evidence'
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', source_id) or source_id not in {s['id'] for s in read(data_dir/'sources.json', [])}:
        raise ValueError('Unknown source ID; use the existing source registry')
    u = urlsplit(url)
    if u.scheme != 'https' or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ValueError('Provide a public HTTPS source URL without credentials, query or fragment')
    if not title.strip(): raise ValueError('Document title required')
    if publication_date: date.fromisoformat(publication_date)
    file = Path(file)
    if not file.is_file() or file.suffix.lower() not in ALLOWED: raise ValueError('Supported local document required: PDF, XLSX, CSV, TXT, JSON, HTML')
    if not 0 < file.stat().st_size <= LIMIT: raise ValueError('Document must be nonempty and at most 100 MiB')
    raw = file.read_bytes()
    if file.suffix.lower()=='.pdf' and not raw.startswith(b'%PDF-'): raise ValueError('Invalid PDF signature')
    if file.suffix.lower()=='.xlsx' and not raw.startswith(b'PK'): raise ValueError('Invalid XLSX signature')
    sha = hashlib.sha256(raw).hexdigest()
    root.mkdir(parents=True, exist_ok=True)
    path = root/'register.json'; rows = read(path, [])
    for row in rows:
        if (row['source_id'], row['sha256'], row['url']) == (source_id, sha, url):
            stored = root/row['stored_file']
            if not stored.is_file() or hashlib.sha256(stored.read_bytes()).hexdigest()!=sha: raise ValueError('Stored evidence missing or corrupt; manual repair required')
            return row, False
    dest = root / (sha + file.suffix.lower())
    if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest()!=sha: raise ValueError('Stored evidence hash mismatch')
    if not dest.exists():
        tmp = dest.with_suffix(dest.suffix+'.tmp'); tmp.write_bytes(raw); os.replace(tmp,dest)
    row = {'source_id':source_id,'title':title.strip(),'url':url,'publication_date':publication_date,'ingested_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),'sha256':sha,'bytes':len(raw),'stored_file':dest.name,'status':'Manual evidence - pending engineering review','provenance':'User supplied; publisher authenticity not independently verified'}
    atomic_json(path, rows+[row]); return row, True


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('add'); p.add_argument('--source',required=True); p.add_argument('--file',required=True,type=Path); p.add_argument('--url',required=True); p.add_argument('--title',required=True); p.add_argument('--publication-date')
    sub.add_parser('list')
    a=ap.parse_args()
    try:
        if a.cmd=='list': print(json.dumps(read(DATA.parent/'private'/'manual_evidence'/'register.json',[]),indent=2,ensure_ascii=False))
        else:
            row,created=register(a.source,a.file,a.url,a.title,a.publication_date)
            print('Registered' if created else 'Already registered'); print(json.dumps(row,indent=2,ensure_ascii=False))
    except (ValueError,OSError) as e: ap.exit(1,f'ERROR: {e}\n')

if __name__=='__main__': main()
