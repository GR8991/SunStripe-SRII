"""Local maintainer review. Reviewed source changes never modify rules automatically."""
import argparse
from .scanner import read, atomic_json, now
from .knowledge import DATA

def record(event_id, reviewer, decision, note, path=DATA/'reviews.json'):
    if not reviewer.strip() or not note.strip() or decision not in ('Reviewed - no rule change','Rule change required','Dismissed'): raise ValueError('Reviewer, decision and rationale required')
    entries=read(path,{}); entries[event_id]={'reviewer':reviewer,'decision':decision,'note':note,'reviewed_at':now()}; atomic_json(path,entries)

def main():
    p=argparse.ArgumentParser(); p.add_argument('event_id'); p.add_argument('--reviewer',required=True); p.add_argument('--decision',required=True,choices=['Reviewed - no rule change','Rule change required','Dismissed']); p.add_argument('--note',required=True); a=p.parse_args()
    if not any(e['event_id']==a.event_id for e in read(DATA/'events.json',[])): raise SystemExit('Unknown event ID')
    record(a.event_id,a.reviewer,a.decision,a.note); print('Recorded. Rulebook unchanged; controlled revision required for rule edits.')
if __name__=='__main__': main()
