"""Offline NHL paper experiment. Standard library only. All arrays are away, home."""
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
from statistics import mean, median
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/Toronto')
MODELS = ('market', 'record', 'rest', 'vote', 'reverse')


def stamp(value):
    d = datetime.fromisoformat(value.replace('Z','+00:00'))
    if d.tzinfo is None:
        raise ValueError('timezone required')
    return d


def implied(x):
    if type(x) not in (int,float) or not math.isfinite(x) or abs(x)<100:
        raise ValueError('invalid American moneyline')
    return 100/(100+x) if x>0 else -x/(100-x)


def fair(pair):
    a,b = map(implied,pair)
    return b/(a+b)


def strength(record):
    w,l,o = map(int,record.split('-'))
    if min(w,l,o)<0:
        raise ValueError('bad team record')
    return (w+10)/(l+o+10)


def votes(rows):
    by_name,posts = {},{}
    for name,side,post in rows:
        name = name.lower().lstrip('@').strip()
        if not name or not post or side not in (0,1):
            continue
        by_name.setdefault(name,[]).append((side,post))
        posts.setdefault(post,set()).add(name)
    counts = [0,0]
    for entries in by_name.values():
        if len({s for s,_ in entries})==1 and all(len(posts[p])==1 for _,p in entries):
            counts[entries[0][0]]+=1
    return counts


def forecast(g,now,stage):
    start=stamp(g['start'])
    if stage not in ('early','pregame') or now>=start:
        raise ValueError('closed or invalid stage')
    if stage=='pregame' and not timedelta(minutes=20)<=start-now<=timedelta(minutes=90):
        raise ValueError('outside pregame window')
    if not timedelta(0)<=now-stamp(g['asof'])<=timedelta(minutes=60):
        raise ValueError('price missing, stale or future')
    if not g['books'] or len(g['teams'])!=2 or len(set(g['teams']))!=2:
        raise ValueError('need two teams and at least one paired price')
    prices=[fair(x) for x in g['books'].values()]
    market=median(prices)
    record=rest=vote=reverse=None
    if g.get('records'):
        a,b=map(strength,g['records'])
        record=b/(a+b)
    if g.get('last'):
        away,home=[datetime.fromisoformat(d).date() for d in g['last']]
        day=start.astimezone(ET).date()
        if max(away,home)>=day:
            raise ValueError('last game must precede game date')
        yesterday=day-timedelta(days=1)
        if (away==yesterday)!=(home==yesterday):
            rest=market+(.02 if away==yesterday else -.02)
    a,h=votes(g.get('calls',[]))
    if a+h>=2 and a!=h:
        shift=.03 if h>a else -.03
        vote,reverse=market+shift,market-shift
    def clean(p):
        return None if p is None else round(max(.01,min(.99,p)),6)
    return dict(g,counts=[a,h],home={k:clean(x) for k,x in zip(MODELS,[market,record,rest,vote,reverse])},
                decision='WAIT')


def capture(games,at,stage='pregame'):
    now=stamp(at)
    ids=[g['id'] for g in games]
    if len(ids)!=len(set(ids)) or not ids:
        raise ValueError('duplicate or empty slate')
    return dict(version=1,stage=stage,at=at,games=[forecast(g,now,stage) for g in games])


def grade(snapshots,results,stage='pregame'):
    # Results map YYYY-MM-DD/away-home to the exact winning team.
    selected={}
    for snap in sorted(snapshots,key=lambda x:stamp(x['at'])):
        if snap['stage']!=stage:
            continue
        for g in snap['games']:
            key=stamp(g['start']).astimezone(ET).date().isoformat()+'/'+g['id']
            if key in selected:
                continue
            check=forecast(g,stamp(snap['at']),stage)
            if check['home']!=g['home']:
                raise ValueError('inconsistent frozen probabilities')
            selected[key]=g
    out={}
    for k in MODELS:
        rows=[]
        for key,g in selected.items():
            winner=results.get(key)
            if winner is None or g['home'][k] is None:
                continue
            if winner not in g['teams']:
                raise ValueError('result mismatch')
            y=g['teams'].index(winner)
            p,b=g['home'][k],g['home']['market']
            rows.append(((p-y)**2,(b-y)**2))
        out[k]=dict(n=len(rows),brier=mean(x for x,_ in rows) if rows else None,
                    control=mean(x for _,x in rows) if rows else None,
                    delta=mean(x-z for x,z in rows) if rows else None)
    return dict(stage=stage,selected=len(selected),models=out)


if __name__=='__main__':
    import sys
    data=json.load(sys.stdin)
    print(json.dumps((capture if sys.argv[1]=='capture' else grade)(**data),indent=2,allow_nan=False))
