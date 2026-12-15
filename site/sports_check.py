"""Compare moneyline calls on identical games. No bets or network access."""
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
import json

WATCH = json.loads(Path(__file__).with_name('watch_v1.json').read_text(encoding='utf8'))


def wins_by_id(lines):
    """Use stable IDs for forward outcomes. Keep private rows out of the report."""
    picks, replaced, grades = {}, set(), defaultdict(set)
    for line in lines:
        if not line.strip():
            continue
        r = json.loads(line)
        key = r.get('pick_id')
        if not key:
            continue
        if r.get('type')=='pick':
            picks.setdefault(key, r)
            if r.get('replaces'):
                replaced.add(r['replaces'])
        elif r.get('type')=='settle':
            grades[key].add(r.get('result'))
    out = defaultdict(set)
    for key in grades.keys() - replaced:
        p = picks.get(key,{})
        if (p.get('call') or 'side')!='side' or not p.get('game_id') or not p.get('team'):
            continue
        for result in grades[key]:
            out[p['game_id']].add((p['team'],result))
    return out


def winner(rows, teams):
    if not rows or any(team not in teams or result not in ('W','L') for team,result in rows):
        return None
    wins = {int((team==teams[0]) == (result=='W')) for team,result in rows}
    return wins.pop() if len(wins)==1 else None


def probability(x):
    return type(x) in (int,float) and 0<x<100


def majority(votes, minimum=3):
    total = sum(1-2*v['side'] for v in votes)
    if len(votes)<minimum or not total:
        return 0
    return 1 if total>0 else -1


def robust(votes):
    side = majority(votes)
    return bool(side) and all(majority(votes[:i]+votes[i+1:])==side for i in range(len(votes)))


def shift(p,side):
    return min(.99,max(.01,p+.03*side))


def evaluate(events, paired, settlements=None):
    tests, counts = defaultdict(list), defaultdict(int)
    for day,g,votes,y,fresh,prospective in events:
        p = g['sides'][0]['pm']/100
        def compare(label, prediction, baseline, result):
            tests[label].append((day,(prediction-result)**2,(baseline-result)**2))
        lean = majority(votes)
        counts['fresh'] += fresh
        counts['voted'] += bool(votes)
        counts['candidates'] += bool(lean)
        counts['locked'] += bool(lean and fresh)
        if fresh and prospective:
            counts['forwardGames'] += 1
            roster = WATCH['leagues'].get(g['sport'],{})
            panel = [v for v in votes if v['name'] in roster and v['post']]
            side = majority(panel,2)
            counts['forwardCalls'] += bool(side)
            outcome = winner((settlements or {}).get(g['id']),[s['team'] for s in g['sides']])
            if side and outcome is not None:
                compare('forward',shift(p,side),p,outcome)
                if (p-.5)*side<0:
                    compare('forwardDogs',shift(p,side),p,outcome)
        if y is None or not lean:
            continue
        guess = shift(p,lean)
        compare('all',guess,p,y)
        if fresh:
            compare('lock',guess,p,y)
        if p!=.5:
            compare('favorite',guess,shift(p,1 if p>.5 else -1),y)
            if (p-.5)*lean<0:
                compare('dogs',guess,p,y)
        if robust(votes):
            compare('robust',guess,p,y)
        board = g.get('board') or {}
        official = board.get('combined_a')
        a,b = [s.get('dk') for s in g['sides']]
        if (probability(official) and board.get('market_a')==g['sides'][0]['pm']
                and board.get('price_as_of')==g['price_as_of']
                and probability(a) and probability(b) and abs(a+b-100)<.11):
            compare('matchedCrowd',guess,p,y)
            compare('matchedBoard',official/100,p,y)
            compare('matchedDK',a/100,p,y)
    result = {k:paired(tests[k]) for k in ('all','dogs','favorite','lock','robust',
              'matchedCrowd','matchedBoard','matchedDK','forward','forwardDogs')}
    result.update({k:counts[k] for k in ('fresh','voted','candidates','locked','forwardGames','forwardCalls')})
    return dict(result, start=WATCH['start'], hasLog=settlements is not None)
