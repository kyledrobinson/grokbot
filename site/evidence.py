"""Offline diagnostics for the paper dashboard. No orders, writes or API calls."""
import datetime as dt
import direction
import window_review
import sports_check
import bettors
import quote_health
import json
import math
import random
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
RECORDS = ROOT / 'captain-v3/research/math_momentum/records'
ET = ZoneInfo('America/Toronto')
BLOCK = dt.timedelta(minutes=15)
QUOTE_SECONDS = quote_health.MAX_AGE
COINS = ('BTC', 'ETH', 'SOL')


def stamp(s):
    t = dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
    if not t.tzinfo:
        raise ValueError('timezone required')
    return t


quote_ok = quote_health.fresh


def paired(rows):
    """Mean model-minus-control loss with a paired, date-cluster percentile interval."""
    days = defaultdict(list)
    for date, model, control in rows:
        days[date].append(model - control)
    if not days:
        return {'n': 0, 'days': 0}
    out = dict(n=len(rows), days=len(days), model=mean(r[1] for r in rows),
               control=mean(r[2] for r in rows), delta=mean(r[1]-r[2] for r in rows))
    if len(days) >= 10:
        rng = random.Random(314159)
        blocks = [(sum(v), len(v)) for v in days.values()]
        samples = []
        for _ in range(1500):
            sums, counts = zip(*rng.choices(blocks, k=len(blocks)))
            samples.append(sum(sums) / sum(counts))
        samples.sort()
        out['ci'] = [samples[37], samples[1462]]
    return out


def close(a):
    v = a['features_raw']['close']
    if a['data_quality']['latest_bar_at_cutoff'] and v and math.isfinite(v) and v > 0:
        return v


def minute_return(db, coin, made):
    # Use the first minute boundary strictly after creation. No interpolation.
    start = (int(made.timestamp()) // 60 + 1) * 60000
    rows = db.execute("""SELECT candle_end_ms,close FROM market_data
        WHERE provider='binance_spot' AND instrument=? AND timeframe='1m'
          AND derivation='native_1m' AND synthetic=0 AND is_final=1
          AND received_ts IS NOT NULL AND candle_end_ms BETWEEN ? AND ?
        ORDER BY candle_end_ms""", (coin+'USDT', start, start+900000)).fetchall()
    if [t for t, _ in rows] != list(range(start, start+900001, 60000)):
        return None
    prices = [float(p) for _, p in rows]
    if all(math.isfinite(v) and v > 0 for v in prices):
        return prices[-1] / prices[0] - 1


def crypto(records, db=None):
    latest = records[-1]
    runs = {}
    for r in records:
        if any(r[k] != latest[k] for k in ('code_hash', 'config_hash')):
            continue
        t = stamp(r['cutoff_ts'])
        if t in runs:
            raise ValueError('duplicate cutoff')
        runs[t] = r
    scores, delay, diagnostic = defaultdict(list), [], []
    forecasts = []
    risk_bands = defaultdict(list)
    counts = Counter()
    gates = Counter()
    by_day = defaultdict(Counter)
    for t, r in sorted(runs.items()):
        made = stamp(r['created_ts'])
        day = t.astimezone(ET).date().isoformat()
        delay.append((made-t).total_seconds()/60)
        counts['wait'] += r['action'] == 'WAIT'
        counts['expired'] += made >= t+BLOCK
        by_day[day]['runs'] += 1
        for g in r['gates_by_alternative']:
            a = r['assets'][g['market']]
            q = a['quote_'+g['side'].lower()] or {}
            counts['quotes'] += 1
            counts['finite'] += g['ev_lcb'] is not None
            counts['positive'] += (g['ev_lcb'] or 0)>0
            counts['stale'] += q.get('status') == 'STALE'
            counts['live'] += q.get('status') == 'LIVE'
            counts['missingModule'] += 'MODULE_NOT_FOUND' in str(q.get('live_error'))
            counts['stalePass'] += q.get('status') == 'STALE' and g['gates']['data_quality']
            counts['usable'] += quote_ok(q, made)
            by_day[day]['usable'] += quote_ok(q, made)
            gates.update(g['failed'])
        if not (t <= made < t+BLOCK):
            continue
        for m, a in r['assets'].items():
            if not a['data_quality']['pass'] or not close(a) or stamp(a['target_end_ts']) != t+BLOCK:
                continue
            p = [a['p_up'], a['p_range'], a['p_down']]
            base = a['sub_model_probs']['baseline']
            if not all(len(v)==3 and all(x is not None and 0 <= x <= 1 for x in v)
                       and abs(sum(v)-1)<1e-6 for v in [p, base]):
                continue
            nxt = runs.get(t+BLOCK)
            end = close(nxt['assets'][m]) if nxt else None
            after = runs.get(t+2*BLOCK)
            later = close(after['assets'][m]) if after else None
            if end:
                ret = math.log(end/close(a))
                y = 0 if ret > .0025 else 2 if ret < -.0025 else 1
                def loss(v):
                    return sum((x-int(i==y))**2 for i,x in enumerate(v))
                scores['three'].append((day, loss(p), loss(base)))
                scores['move'].append((day, (p[1]-(y==1))**2, (base[1]-(y==1))**2))
                counts['correct'] += p.index(max(p)) == y
                counts['range'] += y == 1
                counts['calledRange'] += p.index(max(p)) == 1
                if y != 1 and p[0]+p[2] > 0 and base[0]+base[2] > 0:
                    up = p[0]/(p[0]+p[2])
                    prior = base[0]/(base[0]+base[2])
                    scores['direction'].append((day, (up-(y==0))**2, (prior-(y==0))**2))
                    counts['rightSide'] += (up > .5) == (y==0) and up != .5
                    counts['tied'] += up == .5
            # Forced lean tests directional information. It never overrides a WAIT.
            sign = 1 if p[0] > p[2] else -1
            move = minute_return(db, m, made) if db is not None else (
                later/end-1 if later and end else None)
            available = None
            if db is None and move is not None:
                available = max(stamp(nxt['created_ts']), stamp(after['created_ts']))
            row = direction.make_row(day, t, r, m, made, 1-p[1], p[0], p[2], move, available)
            if row:
                forecasts.append(row)
            if move is not None:
                breakout = abs(math.log1p(move)) > .0025
                group = 'Under 25%' if 1-p[1]<.25 else '25–49.99%' if 1-p[1]<.5 else '50% or more'
                risk_bands[group].append((1-p[1],breakout,abs(move)*10000))
                scores['laterMove'].append((day, (1-p[1]-breakout)**2, (1-base[1]-breakout)**2))
                # Stronger control available at the cutoff: trailing hour with four prior pseudo-observations.
                prior = [runs.get(t-i*BLOCK) for i in range(5)]
                if all(prior):
                    prices = [close(x['assets'][m]) for x in prior]
                    if all(prices):
                        hits = sum(abs(math.log(x/y))>.0025 for x,y in zip(prices,prices[1:]))
                        simple = (hits + 4*(1-base[1]))/8
                        scores['hourControl'].append((day,(1-p[1]-breakout)**2,(simple-breakout)**2))
                if breakout and p[0]+p[2] > 0 and base[0]+base[2] > 0:
                    scores['laterDirection'].append((day, (p[0]/(p[0]+p[2])-(move>0))**2,
                                                     (base[0]/(base[0]+base[2])-(move>0))**2))
                if p[0] != p[2]:
                    diagnostic.append((day, m, sign, sign*move*10000))
    slices = []
    for coin in ('All',)+COINS:
        for sign in (1,-1):
            rows = [(d,b,0) for d,m,s,b in diagnostic if s==sign and coin in ('All',m)]
            slices.append(dict(coin=coin, side='Long' if sign==1 else 'Short', **paired(rows)))
    costs = []
    for m,a in latest['assets'].items():
        for side in ('long','short'):
            c = a['costs_'+side]
            q = a['quote_'+side] or {}
            if c and c['notional_usd'] > 0 and a['ev_'+side+'_net'] is not None:
                costs.append(dict(coin=m, side=side, quote=q.get('quoted_at'), status=q.get('status'),
                                  gross=(a['ev_'+side+'_net']+c['total_stressed'])/c['notional_usd']*1e4,
                                  hurdle=c['total_stressed']/c['notional_usd']*1e4))
    windows = window_review.review(direction.one_per_block(forecasts), runs, close, paired) if db is None else None
    return dict(windows=windows, direction=direction.evaluate(forecasts, paired, db is not None,
                                          (latest['config_hash'], latest['code_hash'])),
                health=quote_health.audit(runs), counts=dict(counts), failures=dict(gates), days=by_day, n=len(runs),
                excluded=len(records)-len(runs), delay=median(delay), created=latest['created_ts'],
                scores={k:paired(scores[k]) for k in ('three','move','direction','laterMove','laterDirection','hourControl')},
                bands=[dict(label=key,n=len(risk_bands[key]),pred=mean(x[0] for x in risk_bands[key]),
                            actual=mean(int(x[1]) for x in risk_bands[key]),bp=median(x[2] for x in risk_bands[key]))
                       for key in ('Under 25%','25–49.99%','50% or more') if risk_bands[key]],
                sides=slices, costs=costs, minute=db is not None)


def normalize(s):
    return s.strip().lower().lstrip('@')


def distinct(votes):
    """One account per event. Reject flips and collapse shared X status IDs."""
    sources = defaultdict(list)
    for v in votes:
        sources[v['name']].append(v)
    authors = defaultdict(set)
    for v in votes:
        if v['post']:
            authors[v['post']].add(v['name'])
    shared = {post for post,names in authors.items() if len(names)>1}
    return [vs[0] for vs in sources.values() if len({v['side'] for v in vs})==1
            and not any(v['post'] in shared for v in vs)]


def post_id(url):
    return (url or '').split('/status/')[-1].split('?')[0].strip('/')


def event_date(label, asof):
    year = asof.year
    date = dt.datetime.strptime(f'{year} {label}', '%Y %b %d').date()
    if date > asof + dt.timedelta(days=7):
        date = date.replace(year=year-1)
    return date


def history(ledger):
    asof = stamp(ledger['meta']['generated_utc']).astimezone(ET).date()
    events = defaultdict(list)
    for i,j,ts,side,price,result,_,url,*rest in ledger['P']:
        name, kind = ledger['F'][i][:2]
        if kind != 'tout' or result not in ('W','L') or not price or not 0 < price < 100:
            continue
        title, sport, label = ledger['G'][j][:3]
        teams = title.split(' vs. ')
        if len(teams)!=2 or side not in teams:
            continue
        date = event_date(label, asof)
        saved = dt.datetime.strptime(ts.rsplit(' ',1)[-1].upper(), '%I:%M%p').time()
        posted = dt.datetime.combine(event_date(ts.rsplit(' ',1)[0], asof),saved)
        if posted.date()>date:
            continue
        first = side==teams[0]
        events[(date, sport, j)].append(dict(name=normalize(name), side=int(first),
            price=price/100, win=int(result=='W'), label=title, pick=side, post=post_id(url), posted=posted))
    for (date, sport, j), rows in sorted(events.items()):
        votes = distinct(sorted(rows,key=lambda v:v['posted']))
        winners = {v['side'] if v['win'] else 1-v['side'] for v in votes}
        if votes and len(winners)==1:
            yield date,sport,votes,winners.pop()


def sports(ledger, upcoming):
    events = list(history(ledger))
    stats = defaultdict(list)
    tests = defaultdict(list)
    picks = 0
    for date,sport,votes,y in events:
        # Strict embargo. No same-day results, no current "FOLLOW" verdicts in training.
        price = median(v['price'] if v['side'] else 1-v['price'] for v in votes)
        experienced = []
        for v in votes:
            prior = [edge for d,edge in stats[sport,v['name']] if (date-d).days>=4]
            if len(prior)>=10 and sum(prior)>0:
                experienced.append(v)
        for label,pool in [('crowd',votes),('league',experienced)]:
            tally = sum(2*v['side']-1 for v in pool)
            if len(pool)<(3 if label=='crowd' else 2) or not tally:
                continue
            p = min(.99,max(.01,price+(.03 if tally>0 else -.03)))
            tests[label].append((date.isoformat(),(p-y)**2,(price-y)**2))
            if label=='crowd' and price!=.5:
                fav = min(.99,max(.01,price+(.03 if price>.5 else -.03)))
                if (price>.5) != (tally>0):
                    tests['underdog'].append((date.isoformat(),(p-y)**2,(price-y)**2))
                tests['favorite'].append((date.isoformat(),(p-y)**2,(fav-y)**2))
        for v in votes:
            stats[sport,v['name']].append((date,v['win']-v['price']))
            picks += 1
    games = []
    for game in upcoming['games']:
        teams = [s['team'] for s in game['sides']]
        day = stamp(game['start_utc']).astimezone(ET).date()
        pool = []
        for v in game['tracked']:
            if v['kind']!='tout' or v['call']!='side' or v['side'] not in teams:
                continue
            name = normalize(v['name'])
            prior = [e for d,e in stats[game['sport'],name] if (day-d).days>=4]
            pool.append(dict(name=name,side=teams.index(v['side']),post=post_id(v.get('post')),
                             watch=name in sports_check.WATCH['leagues'].get(game['sport'],{}) and bool(v.get('post')),
                             n=len(prior), excess=100*sum(prior)/(len(prior)+30)))
        votes = distinct(pool)
        games.append(dict(sport=game['sport'],start=game['start_utc'],teams=teams,
                          price=game['price_as_of'],pm=game['sides'][0]['pm'],votes=votes,removed=len(pool)-len(votes)))
    return dict(games=games, n=len(events), picks=picks, asof=ledger['meta']['generated_utc'],
                tests={k:paired(tests[k]) for k in ('crowd','league','favorite','underdog')},
                record=upcoming.get('consensus_record') or {})


def committed_boards():
    """Versions already committed locally. Missing Git history means no evidence."""
    import subprocess
    path = 'data/sports/upcoming.json'
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT, timeout=10,
                                       stderr=subprocess.DEVNULL, text=True)
    try:
        log = git('log', '--first-parent', '-120', '--format=%H %cI', '--', path)
    except (OSError, subprocess.SubprocessError):
        return
    for line in log.splitlines():
        sha, published = line.split()
        try:
            yield stamp(published), json.loads(git('show', sha+':'+path))
        except (ValueError, OSError, subprocess.SubprocessError):
            continue


def archived_events(ledger, boards):
    """Same price and snapshot for both forecasts. Only unique exact game joins."""
    outcomes = defaultdict(set)
    for i, j, _, side, _, result, *_ in ledger['P']:
        if result not in ('W','L'):
            continue
        title, league, label = ledger['G'][j][:3]
        teams = title.split(' vs. ')
        if len(teams)!=2 or side not in teams:
            continue
        date = event_date(label,stamp(ledger['meta']['generated_utc']).astimezone(ET).date())
        winner = teams[teams.index(side) if result=='W' else 1-teams.index(side)]
        outcomes[date, league, tuple(sorted(teams))].add((j,winner))
    last, identities = {}, defaultdict(set)
    for published, board in boards:
        for g in board.get('games',[]):
            if not g.get('start_utc') or not g.get('id'):
                continue
            start = stamp(g['start_utc'])
            if not dt.timedelta(minutes=30)<=start-published<=dt.timedelta(hours=24):
                continue
            teams = tuple(sorted(s['team'] for s in g['sides']))
            identities[g['id']].add((g['sport'],start,teams,g.get('market_id')))
            if g['id'] not in last or published>last[g['id']][0]:
                last[g['id']] = published,g
    # Do not pick a better-looking earlier price or substitute another market.
    events = []
    keys = Counter((stamp(g['start_utc']).astimezone(ET).date(),g['sport'],
                    tuple(sorted(s['team'] for s in g['sides']))) for _,g in last.values())
    for published,g in sorted(last.values(),key=lambda pair:(pair[0],pair[1]['id'])):
        teams = [v['team'] for v in g['sides']]
        if len(teams)!=2 or teams[0]==teams[1] or not g.get('price_as_of') or len(identities[g['id']])!=1:
            continue
        start = stamp(g['start_utc'])
        lock = start-dt.timedelta(minutes=30)
        price = stamp(g['price_as_of'])
        day = start.astimezone(ET).date()
        key = day,g['sport'],tuple(sorted(teams))
        pm = [s.get('pm') for s in g['sides']]
        if (keys[key]!=1 or not dt.timedelta(0)<=published-price<=dt.timedelta(hours=1)
                or not all(map(sports_check.probability,pm)) or abs(sum(pm)-100)>.11):
            continue
        votes = distinct([dict(name=normalize(v['name']),side=teams.index(v['side']),
                               post=post_id(v.get('post'))) for v in g['tracked']
                          if v['kind']=='tout' and v['call']=='side' and v['side'] in teams and normalize(v['name'])])
        y = int(next(iter(outcomes[key]))[1]==teams[0]) if len(outcomes[key])==1 else None
        prospective = (published.astimezone(ET).date().isoformat()>=sports_check.WATCH['start']
                       and bool(g.get('market_id')))
        events.append((day.isoformat(),g,votes,y,lock-price<=dt.timedelta(hours=1),prospective))
    return events


def archived_scores(ledger, boards, settlements=None):
    events = archived_events(ledger,boards)
    return dict(boards=len(events), **sports_check.evaluate(events,paired,settlements))


def bettor_report(ledger, boards=None, settlements=None):
    events = archived_events(ledger,committed_boards() if boards is None else boards)
    return bettors.build(ledger,list(history(ledger)),events,settlements)


def report(ledger, upcoming, db=None, boards=None, settlements=None):
    runs = [json.loads(p.read_text(encoding='utf-8')) for p in sorted(RECORDS.glob('MM-*.json'))]
    sport = sports(ledger,upcoming)
    events = archived_events(ledger,committed_boards() if boards is None else boards)
    sport['archived'] = dict(boards=len(events), **sports_check.evaluate(events,paired,settlements))
    sport['bettors'] = bettors.build(ledger,list(history(ledger)),events,settlements)
    return {'crypto':crypto(runs, db), 'sports':sport}


def markup(data):
    doc = (ROOT/'site/lab.html').read_text(encoding='utf-8')
    small = dict(data,sports={k:v for k,v in data['sports'].items() if k!='bettors'})
    doc = doc.replace('@@BETTOR_VIEW@@',bettors.html(data['sports']['bettors']) if 'bettors' in data['sports'] else '')
    return doc.replace('@@REPORT@@', json.dumps(small,allow_nan=False,separators=(',',':')).replace('<','\\u003c'))


if __name__=='__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, help='Optional Captain database, read-only')
    parser.add_argument('--html', action='store_true')
    parser.add_argument('--picks', type=Path, help='Optional private JSONL for stable forward settlements')
    parser.add_argument('--bettors', action='store_true',help='Standalone bettor research HTML, no crypto input needed')
    args = parser.parse_args()
    settlements = None
    if args.picks:
        with args.picks.open(encoding='utf-8') as log:
            settlements = sports_check.wins_by_id(log)
    if args.bettors:
        ledger = json.loads((ROOT/'data/sports/ledger.json').read_text(encoding='utf8'))
        print(bettors.html(bettor_report(ledger,settlements=settlements),standalone=True))
        raise SystemExit
    db = sqlite3.connect(args.db.resolve().as_uri()+'?mode=ro', uri=True) if args.db else None
    data = report(*(json.loads((ROOT/'data/sports'/f'{k}.json').read_text()) for k in ('ledger','upcoming')),db,settlements=settlements)
    if args.html:
        print('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GrokBot · Prediction review</title><body style="margin:0;background:#101922"><main style="max-width:1080px;margin:auto">'+markup(data)+'</main></body></html>')
    else:
        print(json.dumps(data,indent=2,allow_nan=False))
