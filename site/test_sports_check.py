"""Fixed-panel scoring and historical controls."""
import datetime as dt
import json
import unittest

import evidence as e
import sports_check as check

START=e.stamp('2026-12-16T02:00:00Z')


def board(gap=45,age=0,side='A',start=START):
    commit=start-dt.timedelta(minutes=gap)
    price=(commit-dt.timedelta(minutes=age)).isoformat()
    accounts=['NeoStatsAI','MISTAPERIPHERAL','other']
    votes=[dict(kind='tout',call='side',name='@'+n,side=side,post='https://x.com/'+n+'/status/'+str(i+1))
           for i,n in enumerate(accounts)]
    game=dict(id='nfl-a-b',market_id='100',start_utc=start.isoformat(),price_as_of=price,
              sport='nfl',sides=[dict(team='A',pm=40,dk=42),dict(team='B',pm=60,dk=58)],
              board=dict(combined_a=41,market_a=40,price_as_of=price),tracked=votes)
    return commit,dict(games=[game])


def score(*boards, results=None):
    ledger=dict(meta=dict(generated_utc='2026-12-18T00:00:00Z'),G=[['A vs. B','nfl','Dec 15']],
                P=[[0,0,'','A',40,'W']])
    return e.archived_scores(ledger,boards,results)


class SportsTests(unittest.TestCase):
    def test_at_lock_and_favourite(self):
        a=score(board(90),board(29,side='B'),results={'nfl-a-b':{('B','L')}})
        self.assertEqual((a['fresh'],a['locked'],a['forwardDogs']['n']),(1,1,1))
        self.assertAlmostEqual(a['favorite']['model'],.57**2)
        self.assertAlmostEqual(a['favorite']['control'],.63**2)
        self.assertAlmostEqual(a['matchedBoard']['model'],.59**2)
        self.assertEqual(score(board(90,1))['fresh'],0)
        self.assertEqual(score(board(45,-1))['boards'],0)
        self.assertEqual(score(board(150),board(45,61))['boards'],0)

    def test_matched_games_and_repeated_sources(self):
        snap=board()
        g=snap[1]['games'][0]
        g['board']['price_as_of']=None
        a=score(snap)
        self.assertEqual(a['all']['n'],1)
        for k in ['matchedBoard','matchedDK','matchedCrowd']:
            self.assertEqual(a[k]['n'],0)
        g['tracked'][1]['post']=g['tracked'][0]['post']
        self.assertEqual(score(snap)['forwardCalls'],0)
        self.assertEqual(score(snap)['candidates'],0)

    def test_freeze_and_id(self):
        old=board(start=START-dt.timedelta(days=1))
        self.assertEqual(score(old)['forwardGames'],0)
        self.assertEqual(score(board())['forward']['n'],0)
        for wrong in ({'wrong':{('A','W')}},{'nfl-a-b':{('A','W'),('B','W')}}):
            self.assertEqual(score(board(),results=wrong)['forward']['n'],0)
        snap=board()
        snap[1]['games'][0]['market_id']=None
        self.assertEqual(score(snap)['forwardGames'],0)
        self.assertEqual(score(snap,board(60))['boards'],0)

    def test_removal_is_a_recount(self):
        def test(sides):
            return check.robust([dict(side=v) for v in sides])
        self.assertFalse(test([0,0,0]))
        self.assertTrue(test([0,0,0,1]))
        self.assertFalse(test([0,0,0,1,1]))
        self.assertFalse(test([0,0,1,1]))

    def test_private_grades_no_replaced_picks_or_pushes(self):
        lines=[dict(type='pick',pick_id='a',team='A',game_id='g'),
               dict(type='pick',pick_id='b',team='B',game_id='g',replaces='a'),
               dict(type='settle',pick_id='a',result='W'),dict(type='settle',pick_id='b',result='W')]
        rows=check.wins_by_id(map(json.dumps,lines))
        self.assertEqual(rows,{'g':{('B','W')}})
        self.assertEqual(check.winner(rows['g'],['A','B']),0)
        self.assertIsNone(check.winner({('B','P')},['A','B']))
