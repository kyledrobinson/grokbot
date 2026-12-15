"""Offline account evidence and matched moneyline replays. No routing or orders."""
from collections import defaultdict
from datetime import date
from itertools import combinations
import json
import math
from pathlib import Path

from sports_check import WATCH, majority, shift, winner


def source_rows(ledger):
    """Keep exported CLV visibly separate from filtered, event-level observations."""
    out = {}
    for raw,kind,_,_,leagues,*_rest in ledger.get('F',[]):
        if kind!='tout':
            continue
        for league,values in leagues.items():
            k = (league,raw.strip().lstrip('@').lower())
            values = dict(zip(ledger['K'],values))
            price,n = values.get('clv'),values.get('clvn')
            ok = (type(n)==int and n>0 and type(price) in (int,float) and math.isfinite(price))
            # Ambiguous aliases cannot inherit another source's statistics.
            out[k] = None if k in out or not ok else [price,n]
    return out


def summarize(rows):
    if not rows:
        return [0,0,0]
    return [len(rows),sum(r['win'] for r in rows),round(sum(r['price'] for r in rows),4)]


def profile(rows):
    """Descriptive only. Excess is measured in wins over implied wins."""
    by_day = defaultdict(list)
    for r in rows:
        by_day[r['day']].append(r['win']-r['price'])
    n,w,expected = summarize(rows)
    worst = None
    if len(by_day)>1:
        worst = min(100*(w-expected-sum(x))/(n-len(x)) for x in by_day.values())
    return dict(record=[n,w,expected], days=len(by_day), floor=worst,
                fav=summarize([r for r in rows if r['price']>.5]),
                dog=summarize([r for r in rows if r['price']<.5]),
                against=summarize([r for r in rows if r['against']]),
                recent=[[r['day'],r['label'],r['pick'],r['price'],r['win']] for r in rows[-5:][::-1]])


def ledger_view(events):
    rows, pairs = defaultdict(list), defaultdict(list)
    for day,sport,votes,_ in events:
        total = sum(2*v['side']-1 for v in votes)
        for v in votes:
            own = 2*v['side']-1
            against = len(votes)>=4 and (total-own)*own<0
            rows[sport,v['name']].append(dict(day=day.isoformat(),win=v['win'],price=v['price'],
                against=against,label=v.get('label',''),pick=v.get('pick','')))
    # Avoid quadratic work on hundreds of one-off accounts in a single game.
    for day,sport,votes,_ in events:
        repeat = [v for v in votes if len(rows[sport,v['name']])>=5]
        for a,b in combinations(repeat,2):
            key = sport,*sorted((a['name'],b['name']))
            same = a['side']==b['side']
            gap = abs((a['posted']-b['posted']).total_seconds())
            pairs[key].append((day,same,same and min(a['price'],b['price'])>.5,same and gap<=900))
    return rows,pairs


def pair_summary(records):
    n = len(records)
    days = len({r[0] for r in records})
    agree = sum(r[1] for r in records)
    return [n,days,agree,sum(r[2] for r in records),sum(r[3] for r in records)]


def links(sport,names,day,pairs):
    """Earlier repeated agreement for a sensitivity check. No result or CLV inputs."""
    edges = []
    for a,b in combinations(sorted(names),2):
        prev = [r for r in pairs.get((sport,a,b),()) if (day-r[0]).days>=4]
        n,days,same,*_ = pair_summary(prev)
        if n>=5 and days>=3 and 5*same>=4*n:
            edges.append([a,b])
    return edges


def board_view(archives,pairs,settlements):
    games = []
    for day,g,votes,y,fresh,prospective in archives:
        teams = [s['team'] for s in g['sides']]
        if prospective:
            # The prospective evidence must use game IDs, never inferred labels.
            y = winner((settlements or {}).get(g['id']),teams)
        if not votes:
            continue
        entries = [[v['name'],v['side']] for v in votes if v['post']]
        if not entries:
            continue
        edges = links(g['sport'],[n for n,_ in entries],date.fromisoformat(day),pairs)
        games.append(dict(day=day,sport=g['sport'],teams=teams,price=g['sides'][0]['pm']/100,
                          votes=entries,edges=edges,y=y,fresh=fresh,forward=prospective))
    return games


def influence(games):
    """Score the full crowd vs the same games without each handle, abstaining at midpoint."""
    out = defaultdict(lambda: [0,0,0.,0,0.,0])
    for g in games:
        y = g['y']
        if y is None:
            continue
        p = g['price']
        votes = [dict(name=n,side=s) for n,s in g['votes']]
        full = majority(votes)
        def loss(side):
            return ((shift(p,side) if side else p)-y)**2
        for i,v in enumerate(votes):
            row = out[g['sport'],v['name']]
            rest = majority(votes[:i]+votes[i+1:])
            row[0] += 1
            row[1] += int(full!=rest)
            row[2] += loss(full)-loss(rest)
            row[3] += g['fresh']
            row[4] += loss(1-2*v['side'])-loss(0)
            row[5] += int(g['forward'] and g['fresh'])
    for r in out.values():
        for i in (2,4):
            r[i] = round(r[i]/r[0],7)
    return out


def build(ledger,events,archives,settlements=None):
    rows,pairs = ledger_view(events)
    sources = source_rows(ledger)
    games = board_view(archives,pairs,settlements)
    effects = influence(games)
    profiles = []
    for (sport,name),picks in sorted(rows.items()):
        profiles.append(dict(sport=sport,name=name,**profile(picks),clv=sources.get((sport,name)),
                             panel=name in WATCH['leagues'].get(sport,{}),
                             archive=effects.get((sport,name))))
    return dict(asof=ledger['meta']['generated_utc'],profiles=profiles,boards=games,
                roster={s:sorted(r) for s,r in WATCH['leagues'].items()},
                pairs=[[s,a,b,*pair_summary(values)] for (s,a,b),values in sorted(pairs.items())
                       if len(values)>=5],events=len(events),snapshots=len(archives),
                accounts=len({n for _,n in rows}),start=WATCH['start'])


def html(data,standalone=False):
    body = Path(__file__).with_name('bettors.html').read_text(encoding='utf8')
    body = body.replace('@@BETTORS@@',json.dumps(data,separators=(',',':'),allow_nan=False).replace('<','\\u003c'))
    if not standalone:
        return body
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width, initial-scale=1"><title>GrokBot · Bettor Intelligence</title>'
            '<body style="margin:0;background:#0c141c"><main style="max-width:1180px;margin:auto">'+body+'</main></body></html>')
