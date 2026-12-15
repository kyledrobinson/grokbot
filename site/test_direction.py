"""Regressions for phase II. No network or adapter process required."""
import datetime as dt
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import direction as d
import evidence as e
import quote_health as q

T = e.stamp('2026-12-01T14:00:00Z')


def row(day=0, coin='BTC', move=.01, risk=.5):
    t = T + dt.timedelta(days=day)
    return d.Forecast(t.date().isoformat(), t, coin, risk, .1, .002, .003, .004, move, 35, None)


def asset():
    return dict(quote_long=dict(args=q.request('BTC','long'), status='LIVE', quoted_at=T.isoformat()),
                costs_long=dict(total_base=.12, total_stressed=.17, notional_usd=49.9, entry_price_quote=60000))


class Quotes(unittest.TestCase):
    def test_fallback_never_counts(self):
        a=asset()
        self.assertAlmostEqual(q.inspect_side(a,'BTC','long',T)[1],.17/49.9*10000)
        a['quote_long'].update(status='STALE', live_error='MODULE_NOT_FOUND')
        self.assertEqual(q.inspect_side(a,'BTC','long',T),('missing dependency',None))
        self.assertEqual(q.failure('HTTP 422 insufficient_funds'),'insufficient funds')

    def test_request_and_cost_validation(self):
        for i in [0,1,3,5,7,9,11]:
            a=asset()
            a['quote_long']['args'][i]='wrong'
            self.assertIsNone(q.inspect_side(a,'BTC','long',T)[1])
        for field,value in [('notional_usd',48),('entry_price_quote',0),('total_stressed',float('nan')),
                            ('total_stressed',.09),('total_base',None)]:
            a=asset()
            a['costs_long'][field]=value
            self.assertIsNone(q.inspect_side(a,'BTC','long',T)[1])

    def test_adapter_error_redaction(self):
        err="Error: Cannot find module '@some/package/util'\n"+'x'*600+' MODULE_NOT_FOUND'
        self.assertEqual(q.diagnose(err),'missing dependency @some/package')
        self.assertEqual(q.diagnose("Cannot find module '/private/path'"),'missing dependency')
        with patch.object(q.subprocess,'run',return_value=SimpleNamespace(returncode=1,stderr=err)):
            self.assertEqual(q.probe('BTC','long'),'missing dependency @some/package')

    def test_probe_requires_usable_fees(self):
        response=dict(quotedAt=dt.datetime.now(dt.timezone.utc).isoformat(), positionSizeUsd=49.9,
                      entryPriceUsd=60000, fees=dict(openFeeUsd=.03,openPriceImpactFeeUsd=.005,
                      network=dict(transactionFeeUsd=.001), borrow=dict(hourlyRatePct=.002),
                      closeFee=dict(baseFeeUsd=.03,priceImpactFeeUsd_assumed=.005)))
        with patch.object(q.subprocess,'run') as cmd:
            cmd.return_value=SimpleNamespace(returncode=0,stdout=json.dumps(response))
            self.assertEqual(q.probe('BTC','long'),'ok')
            del response['fees']['borrow']
            cmd.return_value.stdout=json.dumps(response)
            self.assertEqual(q.probe('BTC','long'),'invalid response')


class Direction(unittest.TestCase):
    def test_no_current_day_training(self):
        a,b,c=row(),row(1),row(1,'SOL')
        d.walk_forward([c,b,a],1)
        self.assertIsNone(a.fitted)
        before=b.fitted
        b.move=c.move=-.05
        d.walk_forward([a,b,c],1)
        self.assertGreater(before,0)
        self.assertEqual(before,b.fitted)
        a.available=T+dt.timedelta(days=1)
        b.fitted=c.fitted=None
        d.walk_forward([a,b,c],1)
        self.assertIsNone(b.fitted)

    def test_selection_before_missing_outcome(self):
        high,low=row(move=None,risk=.8),row(coin='SOL',risk=.2)
        self.assertEqual(d.one_per_block([low,high]),[high])
        self.assertEqual(d.score([high],lambda r:r.tilt,e.paired)['n'],0)

    def test_signed_cost_subset_and_ties(self):
        a,b,c=row(),row(1,move=-.001),row(2)
        b.tilt=-1
        c.tilt=0
        x=d.score([a,b,c],lambda r:r.tilt,e.paired)
        self.assertEqual((x['n'],x['breaks'],x['correct'],x['priced']['n']),(2,1,1,1))
        self.assertEqual(x['stress'],[65,47.5,30])
        self.assertEqual(x['unpriced'],10)
        self.assertEqual(d.score([b],lambda r:r.tilt,e.paired)['stress'],[None]*3)

    def test_thresholds_and_minute_mode(self):
        rows=[row(i,risk=r) for i,r in enumerate([.24,.25,.5]*5)]
        report=d.evaluate(rows,e.paired,True)
        self.assertEqual([r['n'] for r in report['bands']],[15,10,5])
        self.assertEqual(report['top'],[])
        self.assertEqual(report['tests'][0]['n'],5)

    def test_forward_cutoff_and_version(self):
        rows=[row(i) for i in range(16)]
        self.assertIsNone(d.evaluate(rows,e.paired,False)['forward'])
        self.assertIsNone(d.evaluate(rows,e.paired,True,d.FROZEN)['forward'])
        forward=d.evaluate(rows,e.paired,False,d.FROZEN)['forward']
        self.assertEqual(forward['slots'],2)
        self.assertEqual(forward['rows'][0]['n'],2)
