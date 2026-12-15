"""Exploratory direction tests. Spot marks only. No interaction with Captain state."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
import math
from statistics import mean
from zoneinfo import ZoneInfo
from quote_health import inspect_side

TORONTO = ZoneInfo('America/Toronto')
# Version-locked forward comparison. A new strategy needs its own baseline.
FROZEN = ('4ce2d4cfad2083389c06a84640dc5e67424386f3ece0d262bfa15de4994b754a',
          'c4229ff699afbd734a46409d942fc653f8811b53f9dbc9fe685f6687602b5aa7')
FORWARD_START = '2026-12-15'


@dataclass
class Forecast:
    day: str
    cutoff: datetime
    coin: str
    risk: float
    tilt: float
    own: float
    btc: float
    hour: float
    move: float | None
    long_cost: float | None
    short_cost: float | None
    fitted: float | None = None
    available: datetime | None = None

    def features(self):
        def clip(x):
            return max(-3, min(3, x))
        return (1., clip(self.tilt*10), clip(self.own*400), clip(self.hour*200),
                clip(self.btc*400), clip((self.own-self.btc)*400),
                float(self.coin=='ETH'), float(self.coin=='SOL'))


def make_row(day, t, run, m, made, risk, up, down, move, available):
    a = run['assets'][m]
    b = run['assets'].get('BTC', {})
    f = a['features_raw']
    own, hour, btc = f.get('r15m'), f.get('r1h'), b.get('features_raw', {}).get('r15m')
    if not b.get('data_quality', {}).get('pass') or up+down <= 0:
        return None
    if not all(type(x) in (int,float) and math.isfinite(x) for x in (own,hour,btc)):
        return None
    return Forecast(day,t,m,risk,(up-down)/(up+down),own,btc,hour,move,
                    *(inspect_side(a,m,s,made)[1] for s in ('long','short')), available=available)


class Ridge:
    """Fixed L2 penalty. Update sufficient statistics only after scoring an entire date."""
    def __init__(self, n=8):
        self.a = [[20.*(i==j) for j in range(n)] for i in range(n)]
        self.b = [0.]*n

    def learn(self, x, y):
        for i,v in enumerate(x):
            self.b[i] += v*y
            for j,w in enumerate(x):
                self.a[i][j] += v*w

    def weights(self):
        # Positive definite Gram matrix with strictly positive ridge diagonal.
        a = [row+[b] for row,b in zip(self.a,self.b)]
        for i,row in enumerate(a):
            pivot = row[i]
            row[:] = [v/pivot for v in row]
            for j,other in enumerate(a):
                if i != j:
                    scale = other[i]
                    other[:] = [v-scale*u for v,u in zip(other,row)]
        return [r[-1] for r in a]


def walk_forward(rows, warmup=10):
    grouped = defaultdict(list)
    for r in rows:
        grouped[r.day].append(r)
    model = Ridge()
    learned = 0
    for day in sorted(grouped):
        batch = grouped[day]
        if learned >= warmup:
            w = model.weights()
            for r in batch:
                r.fitted = sum(x*y for x,y in zip(w,r.features()))
        # Quarter-hour outcomes can finish 30 min after cutoff. Exclude late slots from training.
        settled = [r for r in batch if r.move is not None
                   and r.cutoff.astimezone(TORONTO).hour < 23 and r.move != 0
                   and (r.available is None or r.available.astimezone(TORONTO).date().isoformat() <= day)]
        for r in settled:
            model.learn(r.features(), 1 if r.move>0 else -1)
        learned += bool(settled)


def score(rows, signal, paired):
    signed = [(r, 1 if signal(r)>0 else -1) for r in rows if signal(r) and r.move is not None]
    gross = [(r.day, s*r.move*1e4, 0.) for r,s in signed]
    breaks = [(r,s) for r,s in signed if abs(math.log1p(r.move))>.0025]
    costs = [(r.day, s*r.move*1e4, r.long_cost if s>0 else r.short_cost) for r,s in signed]
    priced = [(d,x,c) for d,x,c in costs if c is not None]
    unpriced = [x for _,x,c in costs if c is None]
    return dict(unpriced=mean(unpriced) if unpriced else None, **paired(gross), wins=sum(x>0 for _,x,_ in gross),
                breaks=len(breaks), correct=sum(s*r.move>0 for r,s in breaks),
                priced=paired(priced), stress=[mean(x-k*c for _,x,c in priced) if priced else None
                                               for k in (1,1.5,2)])


def one_per_block(rows):
    # Select first, then observe the price path. Never substitute a runner-up for a missing return.
    picks = {}
    for r in rows:
        if r.cutoff not in picks or (r.risk,r.coin) > (picks[r.cutoff].risk,picks[r.cutoff].coin):
            picks[r.cutoff] = r
    return [picks[t] for t in sorted(picks)]


def evaluate(rows, paired, minute, version=None):
    walk_forward(rows)
    later = [r for r in rows if r.fitted is not None]
    def report(label, pool, signal):
        return dict(label=label, **score(pool,signal,paired))
    bands = [report(label,[r for r in rows if r.risk>=threshold],lambda r:r.tilt)
             for threshold,label in [(0,'All'),(.25,'≥25%'),(.5,'≥50%')]]
    tests = []
    for name,key in [('Original tilt','tilt'),('15 min momentum','own'),('Prior dates · ridge','fitted')]:
        for floor in (0,.25,.5):
            tests.append(report(name+(' · ≥'+str(round(floor*100))+'%' if floor else ' · all'),
                                [r for r in later if r.risk>=floor],lambda r:getattr(r,key)))
    cross = [report('BTC → '+coin,[r for r in later if r.coin==coin],lambda r:r.btc)
             for coin in ('ETH','SOL')]
    # One position at a time only on the fixed 15 min grid. Minute windows can overlap.
    slots = one_per_block(later) if not minute else []
    top = [report(name, slots, lambda r:getattr(r,key))
           for name,key in [('Original tilt','tilt'),('Prior dates · ridge','fitted')]] if slots else []
    forward = None
    if version == FROZEN and not minute:
        fresh = [r for r in slots if r.day >= FORWARD_START and r.risk>=.5]
        forward = dict(start=FORWARD_START, slots=len(fresh),
                       rows=[report(name, fresh, lambda r:getattr(r,key))
                             for name,key in [('Original tilt','tilt'),('15 min momentum','own')]])
    return dict(forward=forward, bands=bands, tests=tests, cross=cross, top=top, slots=len(slots),
                start=min((r.day for r in later), default=None), rows=len(rows),
                end=max((r.day for r in later), default=None))
