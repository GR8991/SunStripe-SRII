"""Pure deterministic source health and market summaries; no I/O, no AI."""
from datetime import datetime, timezone
from math import isfinite
from statistics import mean

def utcnow():
    return datetime.now(timezone.utc)

def age_hours(stamp, current):
    try:
        t = datetime.fromisoformat(stamp)
        if t.tzinfo is None:
            return None
        hours = (current - t).total_seconds() / 3600
        return hours if hours >= 0 else None
    except (TypeError, ValueError):
        return None

def select_sources(sources, requested=None, scheduled=False):
    ids = [s['id'] for s in sources]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate source IDs')
    if scheduled and requested:
        raise ValueError('Use --scheduled or explicit --source, not both')
    if scheduled:
        return [s for s in sources if s.get('scheduled_enabled') is True]
    if requested:
        unknown = set(requested) - set(ids)
        if unknown:
            raise ValueError('Unknown source IDs: ' + ', '.join(sorted(unknown)))
        return [s for s in sources if s['id'] in requested]
    return sources

def classify_error(error, code=None):
    e = str(error).lower()
    if code in (401, 403) or '403 client' in e or '401 client' in e or 'access restricted' in e:
        return 'Access restricted'
    if code == 429 or '429 client' in e:
        return 'Rate limited'
    if 'redirect' in e:
        return 'Redirect review'
    if 'nonextractable' in e or 'unsupported response' in e or 'size limit' in e or 'page cap' in e:
        return 'Extraction review'
    return 'Fetch error'

ACTIONS = {
    'Not scanned':'Run an approved scan or collect evidence manually.',
    'Endpoint changed':'Review URL; establish a new baseline.',
    'Legacy baseline':'Rescan approved URL; previous fingerprint has no URL provenance.',
    'Current observation':'Review any pending changes; content is not a validated regulation.',
    'Stale observation':'Refresh approved endpoint or collect manual evidence.',
    'Timestamp invalid':'Review local scan metadata.',
    'Access restricted':'Use permitted manual access, licensed API or publisher support; no bypass.',
    'Rate limited':'Pause scans; review published limits.',
    'Redirect review':'Check and approve replacement URL before scanning.',
    'Extraction review':'Collect authoritative document manually; do not assume coverage.',
    'Fetch error':'Check network and endpoint; retain last successful observation.'
}

def source_health(sources, state, events=(), reviews=None, current=None, stale_hours=48):
    current = current or utcnow()
    reviews = reviews or {}
    result = []
    for s in sources:
        a = state.get(s['id'], {})
        age = age_hours(a.get('last_success'), current)
        same_url = a.get('url') == s['url']
        if not a:
            health = 'Not scanned'
        elif a.get('url') and not same_url:
            health = 'Endpoint changed'
        elif a.get('status') == 'Error':
            health = a.get('error_class') or classify_error(a.get('error',''))
        elif not same_url:
            health = 'Legacy baseline'
        elif age is None:
            health = 'Timestamp invalid'
        else:
            health = 'Current observation' if age <= stale_hours else 'Stale observation'
        pending = sum(e.get('source_id') == s['id'] and e.get('event_id') not in reviews for e in events)
        result.append(dict(source_id=s['id'], region=s['region'], category=s['category'],
                           health=health, last_attempt=a.get('last_attempt'), last_success=a.get('last_success'),
                           age_hours=round(age,1) if age is not None else None, pending_reviews=pending,
                           scheduled=s.get('scheduled_enabled') is True, action=ACTIONS.get(health,ACTIONS['Fetch error']),
                           url=s['url'], error=a.get('error','')))
    return result

def market_summary(region, entry, current=None, stale_hours=24):
    """Report retrieval freshness, not source-period freshness; never fill gaps."""
    current = current or utcnow()
    rows = entry.get('rows') or []
    age = age_hours(entry.get('last_success') or (entry.get('checked_at') if entry.get('status')=='Success' else None), current)
    result = dict(region=region, status='Not collected', latest_period=None, count=0, missing_hours=None,
                  latest_mwh=None, peak_mwh=None, mean_mwh=None, observation_sum_mwh=None,
                  last_success=entry.get('last_success') or (entry.get('checked_at') if entry.get('status')=='Success' else None),
                  age_hours=round(age,1) if age is not None else None)
    if not rows:
        if entry.get('status')=='Error':
            result['status']='Fetch failed; no data'
        return result
    try:
        observations = {}
        for r in rows:
            if r['region'] != region or r['unit'] != 'MWh per hour':
                raise ValueError('Unexpected region or unit')
            t = datetime.fromisoformat(r['period'])
            if 'T' not in r['period'] or t.minute or t.second or t.microsecond:
                raise ValueError('Not hourly')
            value = float(r['demand_mwh'])
            if value < 0 or not isfinite(value):
                raise ValueError('Invalid demand')
            if t in observations and observations[t][0] != value:
                raise ValueError('Conflicting duplicate period')
            observations[t]=(value,r['period'])
        times=sorted(observations)
        vals=[observations[t][0] for t in times]
        span=(times[-1]-times[0]).total_seconds()/3600
        if span != int(span):
            raise ValueError('Non-hourly period spacing')
        status = ('Fetch failed; retained observations' if entry.get('status')=='Error' else
                  'Retrieval time unverified' if age is None else
                  'Recently retrieved' if age<=stale_hours else 'Retrieval stale')
        result.update(status=status, latest_period=observations[times[-1]][1], count=len(vals),
                      missing_hours=int(span)+1-len(vals), latest_mwh=vals[-1], peak_mwh=max(vals),
                      mean_mwh=mean(vals), observation_sum_mwh=sum(vals))
    except (KeyError, TypeError, ValueError, OverflowError):
        result['status']='Invalid observations; review data'
    return result
