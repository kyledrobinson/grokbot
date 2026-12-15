"""Paper diagnostics for fixed Toronto windows. No price or position is carried over a gap."""
from collections import Counter
from datetime import timedelta
from statistics import mean
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/Toronto')
STEP = timedelta(minutes=15)


def hurdle(rows, paired):
    """Upper bound when forced to take one side. WAIT and selective entry are separate."""
    priced = [r for r in rows if r.move is not None and
              r.long_cost is not None and r.short_cost is not None]
    scenarios = []
    for factor in (1, 1.5, 2):
        best = [(r.day, max(1e4*r.move-factor*r.long_cost,
                            -1e4*r.move-factor*r.short_cost), 0.) for r in priced]
        scenarios.append(dict(factor=factor, cleared=sum(net>0 for _,net,_ in best),
                              **paired(best)))
    return dict(candidates=len(rows), observed=sum(r.move is not None for r in rows),
                paired=len(priced), scenarios=scenarios)


def review(slots, runs, close, paired):
    # The coin was already selected from inputs at cutoff, before inspecting any path.
    early = []
    paths = []
    starts = 0
    for r in slots:
        local = r.cutoff.astimezone(ET)
        if (local.hour,local.minute) in ((6,15),(6,30),(6,45),(7,0)):
            early.append(r)
        if (local.hour,local.minute) != (6,15):
            continue
        starts += 1
        marks = []
        for i in range(1,6):
            rec = runs.get(r.cutoff + i*STEP)
            asset = rec and rec['assets'].get(r.coin)
            price = close(asset) if asset else None
            if not price:
                break
            marks.append(price)
        if len(marks)==5 and r.tilt and r.own:
            paths.append((r,marks))
    holds = []
    for i in (1,2,4):
        moves = [(r,1e4*(p[i]/p[0]-1)) for r,p in paths]
        def compare(key):
            return paired([(r.day, x if getattr(r,key)>0 else -x, 0.) for r,x in moves])
        holds.append(dict(minutes=i*15, tilt=compare('tilt'), momentum=compare('own'),
                          absolute=mean(abs(x) for _,x in moves) if moves else None))
    return dict(early=hurdle(early,paired), high=hurdle([r for r in early if r.risk>=.5],paired),
                allDay=hurdle(slots,paired), starts=starts, matched=len(paths),
                assets=dict(Counter(r.coin for r,_ in paths)), holds=holds)
