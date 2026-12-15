"""Read-only health checks for the v1.0.1 perps fee adapter. Never print raw API output."""
import datetime as dt
import json
import math
from pathlib import Path
import re
import subprocess
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
TOOL = Path('/workspace/perps-fees/quote')
PROFILE = json.loads((ROOT/'captain-v3/config/math-momentum-v1.0.1.json').read_text())
EV = PROFILE['ev']
COINS = ('BTC', 'ETH', 'SOL')
SIDES = ('long', 'short')
MAX_AGE = 60


def request(coin, side):
    return [coin, side, '--usd', f"{EV['collateral_usd']:.2f}", '--leverage', f"{EV['leverage']:.2f}",
            '--hold-hours', f"{EV['hold_hours']:.4f}", '--collateral', EV['quote_collateral'],
            '--slippage-bps', str(EV['quote_slippage_bps'])]


def failure(message):
    for token, label in [('MODULE_NOT_FOUND', 'missing dependency'), ('Cannot find module', 'missing dependency'),
                         ('insufficient_funds', 'insufficient funds'), ('fetch failed', 'network'),
                         ('AnchorError', 'program error'), ('offline mode', 'offline')]:
        if token in str(message):
            return label
    return 'other failure'


def fresh(q, when):
    try:
        at = dt.datetime.fromisoformat(q['quoted_at'].replace('Z', '+00:00'))
        return (q['status'] == 'LIVE' and at.tzinfo is not None and
                0 <= (when - at).total_seconds() <= MAX_AGE)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return False


def positive(x):
    return type(x) in (float, int) and math.isfinite(x) and x > 0


def size_ok(size):
    # Actual size varies slightly after collateral conversion.
    return positive(size) and abs(size / (EV['collateral_usd'] * EV['leverage']) - 1) <= .01


def inspect_side(asset, coin, side, when):
    q = asset.get('quote_'+side) or {}
    if q.get('status') != 'LIVE':
        return failure(q.get('live_error') or q.get('error')), None
    if not fresh(q, when):
        return 'invalid age', None
    if q.get('args') != request(coin, side):
        return 'wrong request', None
    c = asset.get('costs_'+side) or {}
    if not size_ok(c.get('notional_usd')) or not positive(c.get('entry_price_quote')):
        return 'invalid size or price', None
    if not positive(c.get('total_base')) or not positive(c.get('total_stressed')) or c['total_stressed'] < c['total_base']:
        return 'invalid costs', None
    return 'verified', 1e4*c['total_stressed']/c['notional_usd']


def audit(runs):
    totals = Counter()
    all_good = 0
    last_good = None
    streak = 0
    for cutoff, run in sorted(runs.items()):
        made = dt.datetime.fromisoformat(run['created_ts'].replace('Z','+00:00'))
        current = Counter(inspect_side(run['assets'].get(m, {}), m, s, made)[0]
                          for m in COINS for s in SIDES)
        totals.update(current)
        all_good += current['verified'] == 6
        if current['verified']:
            last_good = run['created_ts']
            streak = 0
        else:
            streak += 1
    return dict(counts=totals, complete=all_good, latest=current, lastGood=last_good, emptyRuns=streak)


def diagnose(stderr):
    # The runner saves only the final 500 characters. Extract a package name locally before truncation.
    reason = failure(stderr)
    m = re.search(r"Cannot find (?:module|package) ['\"]((?:@[\w.-]+/)?[\w.-]+)(?:/[^'\"]*)?['\"]", stderr)
    if m and not m[1].startswith('.'):
        return 'missing dependency '+m[1]
    return reason


def probe(coin, side):
    try:
        p = subprocess.run([str(TOOL), *request(coin, side)], cwd=TOOL.parent, capture_output=True,
                           text=True, timeout=60, check=False)
        if p.returncode:
            return diagnose(p.stderr)
        response = json.loads(p.stdout)
        now = dt.datetime.now(dt.timezone.utc)
        if not fresh(dict(status='LIVE', quoted_at=response['quotedAt']), now):
            return 'invalid age'
        if not size_ok(response['positionSizeUsd']) or not positive(response['entryPriceUsd']):
            return 'invalid size or price'
        f = response['fees']
        values = [f['openFeeUsd'], f['openPriceImpactFeeUsd'], f['network']['transactionFeeUsd'],
                  f['borrow']['hourlyRatePct'], f['closeFee']['baseFeeUsd'],
                  f['closeFee']['priceImpactFeeUsd_assumed']]
        if not all(type(x) in (float, int) and math.isfinite(x) and x >= 0 for x in values) or not positive(values[0]):
            return 'invalid fees'
        return 'ok'
    except subprocess.TimeoutExpired:
        return 'timeout'
    except OSError:
        return 'adapter unavailable'
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
        return 'invalid response'


if __name__ == '__main__':
    results = {m+' '+s: probe(m, s) for m in COINS for s in SIDES}
    print(json.dumps(results, indent=2))
    raise SystemExit(int(any(v != 'ok' for v in results.values())))
