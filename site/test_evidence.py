"""Run with python -m unittest discover -s site."""
import datetime as dt
import json
import sqlite3
import unittest
from unittest.mock import patch
from tempfile import NamedTemporaryFile

import build
import evidence as e

T = e.stamp('2026-12-10T15:00:00Z')


def run_at(n, price):
    t = T + n*e.BLOCK
    asset = dict(features_raw=dict(close=price),
                 data_quality={'latest_bar_at_cutoff':True,'pass':True},
                 target_end_ts=(t+e.BLOCK).isoformat(),
                 p_up=.6, p_range=.3, p_down=.1,
                 sub_model_probs=dict(baseline=[.2,.6,.2]),
                 quote_long={'status':'STALE'},quote_short={},costs_long=None,costs_short=None)
    gate = dict(market='BTC',side='LONG',gates=dict(data_quality=True),
                failed=['margin'],ev_lcb=None)
    return dict(code_hash='a', config_hash='b',cutoff_ts=t.isoformat(),
                created_ts=(t+dt.timedelta(minutes=9)).isoformat(),
                action='WAIT',assets={'BTC':asset},gates_by_alternative=[gate])


class EvidenceTests(unittest.TestCase):
    def test_quote_time(self):
        for age,valid in [(-1,False),(0,True),(60,True),(61,False)]:
            q=dict(status='LIVE',quoted_at=(T-dt.timedelta(seconds=age)).isoformat())
            self.assertEqual(e.quote_ok(q,T),valid)
        for q in [None,{},dict(status='LIVE',quoted_at='x'),dict(status='STALE',quoted_at=T.isoformat())]:
            self.assertFalse(e.quote_ok(q,T))

    def test_post_creation_return_excludes_first_move(self):
        out=e.crypto([run_at(0,100),run_at(1,120),run_at(2,114)])
        self.assertEqual(out['scores']['three']['n'],2)
        self.assertEqual(out['counts']['rightSide'],1)
        self.assertEqual(out['counts']['stalePass'],3)
        self.assertAlmostEqual(out['sides'][0]['model'],-500)
        self.assertEqual(out['sides'][0]['n'],1)
        self.assertEqual(out['scores']['laterMove']['n'],1)
        self.assertAlmostEqual(out['scores']['laterDirection']['model'],(6/7)**2)

    def test_gap_and_versions(self):
        first=run_at(0,100)
        first['config_hash']='old'
        out=e.crypto([first,run_at(1,120),run_at(3,114)])
        self.assertEqual(out['excluded'],1)
        self.assertEqual(out['scores']['three']['n'],0)
        self.assertEqual(out['sides'][0]['n'],0)
        with self.assertRaises(ValueError):
            e.crypto([first, first])

    def test_expired(self):
        first=run_at(0,100)
        first['created_ts']=(T+e.BLOCK).isoformat()
        out=e.crypto([first,run_at(1,120),run_at(2,114)])
        self.assertEqual(out['counts']['expired'],1)
        self.assertEqual(out['sides'][0]['n'],0)

    def test_minute_boundaries(self):
        db=sqlite3.connect(':memory:')
        db.execute('CREATE TABLE market_data(candle_end_ms,close,provider,instrument,timeframe,derivation,synthetic,is_final,received_ts)')
        for i in range(17):
            db.execute('INSERT INTO market_data VALUES(?,?,?,?,?,?,?,?,?)',
                       (int(T.timestamp()*1000)+i*60000, 100+i,'binance_spot','BTCUSDT','1m','native_1m',0,1,'x'))
        self.assertAlmostEqual(e.minute_return(db,'BTC',T),116/101-1)
        db.execute('UPDATE market_data SET synthetic=1 WHERE close=105')
        self.assertIsNone(e.minute_return(db,'BTC',T))
        db.close()

    def test_date_clusters(self):
        rows=[('one',.2,.3)]*20
        self.assertNotIn('ci',e.paired(rows))
        rows += [(str(i),.2,.3) for i in range(10)]
        self.assertAlmostEqual(e.paired(rows)['ci'][0],-.1)

    def test_double_votes_and_cross_posts(self):
        a=dict(name='x',side=0,post='a')
        self.assertEqual(e.distinct([a,a]),[a])
        self.assertEqual(e.distinct([a,dict(a,side=1)]),[])
        self.assertEqual(e.distinct([a,dict(a,name='y')]),[])

    def test_embargo_and_league(self):
        sample=dict(name='x',side=0,win=1,price=.6)
        d=T.date()
        history=[(d-dt.timedelta(days=i), 'nfl', [sample], 0) for i in range(8)]
        history.append((d-dt.timedelta(days=8),'cfb',[sample],0))
        game=dict(sport='nfl',start_utc=T.isoformat(),price_as_of=T.isoformat(),
                  sides=[dict(team='A',pm=60),dict(team='B')],
                  tracked=[dict(kind='tout',call='side',name='@X',side='A')])
        with patch.object(e,'history',return_value=history):
            data=e.sports(dict(meta=dict(generated_utc=T.isoformat())),dict(games=[game]))
            self.assertEqual(data['games'][0]['votes'][0]['n'],4)

    def test_archived_boards_ignore_late_revisions(self):
        ledger=dict(meta=dict(generated_utc=T.isoformat()),G=[['A vs. B','nfl','Dec 10']],
                    P=[[0,0,'','B',20,'W']])
        def snapshot(mins,side):
            published=T-dt.timedelta(minutes=mins)
            game=dict(id='g',start_utc=T.isoformat(),price_as_of=published.isoformat(),
                      sport='nfl',sides=[dict(team='A',pm=80),dict(team='B',pm=20)],
                      tracked=[dict(name=str(i),kind='tout',call='side',side=side) for i in range(3)])
            return published,dict(games=[game])
        out=e.archived_scores(ledger,[snapshot(20,'A'),snapshot(35,'B'),snapshot(120,'A')])
        self.assertEqual(out['dogs']['n'],1)
        self.assertAlmostEqual(out['all']['model'],.77**2)
        self.assertAlmostEqual(out['all']['control'],.8**2)
        ledger['P'].append([1,0,'','A',80,'W'])
        self.assertEqual(e.archived_scores(ledger,[snapshot(60,'A')])['all']['n'],0)

    def test_board_expiry(self):
        def at(m):return (T+dt.timedelta(minutes=m)).isoformat()
        game=dict(start_utc=at(1),price_as_of=at(-10),board=dict(action='BET',price_as_of=at(-1)))
        self.assertEqual(build.board_call(game,T,at(0))['state'],'bet')
        for c in (None,at(-61),at(1)):
            self.assertEqual(build.board_call(game,T,c)['state'],'bet_stale')
        game['start_utc']=at(0)
        self.assertEqual(build.board_call(game,T,at(0))['state'],'started')

    def test_seed_is_not_personal(self):
        with NamedTemporaryFile(mode='w') as f:
            for i,origin in enumerate(['paper','seed:sports-captain:1']):
                print(json.dumps(dict(type='pick',pick_id=i,source='kyle',origin=origin)),file=f)
                print(json.dumps(dict(type='settle',pick_id=i,result='L',pnl_usd=-10)),file=f)
            f.flush()
            ledger=dict(K=['w','l','pnl'],F=[['Kyle','kyle','',[0,1,-10]]])
            with patch.object(build,'PICKS_JSONL',f.name):
                self.assertTrue(build.verify_kyle(ledger)['ok'])
                ledger['F'][0][3][1]=2
                self.assertFalse(build.verify_kyle(ledger)['ok'])


if __name__=='__main__':
    unittest.main()
