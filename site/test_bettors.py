import datetime as dt
import json
import unittest
import bettors as b

DAY=dt.date(2026,12,9)


def vote(name,side=1,price=.6):
    return dict(name=name,price=price,side=side,win=side,post=name,posted=dt.datetime(2026,12,9))


def archive(prospective=False):
    return ('2026-12-09',dict(sides=[dict(team='A',pm=60),dict(team='B',pm=40)],id='g',sport='nfl'),
            [vote('a',0),vote('b',0),vote('c',1)],1,True,prospective)


class Accounts(unittest.TestCase):
    def test_contrarian_excludes_self_and_ties(self):
        votes=[vote('a',0,.4),vote('b'),vote('c'),vote('d')]
        rows,_=b.ledger_view([(DAY,'nfl',votes,1),(DAY,'nfl',votes[:3],1),
                              (DAY,'nfl',votes+[vote('e',0),vote('f',0),vote('g',0)],1)])
        self.assertEqual(b.profile(rows['nfl','a'])['against'],[1,0,.4])
        self.assertIsNone(b.profile(rows['nfl','a'])['floor'])

    def test_date_deletion_removes_all_same_day_games(self):
        events=[(DAY,'nfl',[vote('a')],1)]*3+[(DAY-dt.timedelta(days=1),'nfl',[vote('a',0,.4)],1)]
        rows,_=b.ledger_view(events)
        p=b.profile(rows['nfl','a'])
        self.assertAlmostEqual(p['floor'],-40)
        self.assertEqual(p['record'],[4,3,2.2])
        self.assertEqual(p['dog'],[1,0,.4])

    def test_agreement_uses_earlier_league_games_and_multiple_dates(self):
        earlier=[(DAY-dt.timedelta(days=i),'nfl',[vote('a'),vote('b')],1) for i in range(4,9)]
        _,pairs=b.ledger_view(earlier)
        self.assertEqual(b.links('nfl',['b','a'],DAY,pairs),[['a','b']])
        self.assertFalse(b.links('cfb',['a','b'],DAY,pairs))
        self.assertFalse(b.links('nfl',['a','b'],DAY-dt.timedelta(days=1),pairs))
        self.assertEqual(b.pair_summary(pairs['nfl','a','b']),[5,5,5,5,5])
        _,one=b.ledger_view(earlier[:1]*5)
        self.assertFalse(b.links('nfl',['a','b'],DAY,one))

    def test_aggregate_clv_is_descriptive_and_missing_stays_missing(self):
        r=['@X','tout','',[],{'nfl':[0.,3],'mlb':[0.,0]}]
        l=dict(K=['clv','clvn'],F=[r])
        self.assertEqual(b.source_rows(l),{('nfl','x'):[0.,3],('mlb','x'):None})
        l['F'].append(r)
        self.assertIsNone(b.source_rows(l)['nfl','x'])

    def test_impact_includes_losses_of_quorum_and_uses_identical_games(self):
        games=b.board_view([archive()],{},None)
        stats=b.influence(games)
        self.assertEqual(stats['nfl','a'][:2],[1,1])
        self.assertAlmostEqual(stats['nfl','a'][2],.37**2-.4**2)
        self.assertAlmostEqual(stats['nfl','c'][4],.43**2-.4**2)
        games[0]['votes'].extend([['d',0],['e',0]])
        self.assertEqual(b.influence(games)['nfl','a'][1:3],[0,0])

    def test_no_forward_outcomes_without_id(self):
        self.assertFalse(b.influence(b.board_view([archive(True)],{},None)))
        games=b.board_view([archive(True)],{},{'g':{('B','W')}})
        self.assertEqual(games[0]['y'],0)
        self.assertEqual(b.influence(games)['nfl','a'][5],1)

    def test_empty_history_has_no_fake_rows(self):
        l=dict(meta=dict(generated_utc='2026-12-09T12:00:00Z'),K=[],P=[],F=[],G=[])
        d=b.build(l,[],[])
        self.assertEqual((d['profiles'],d['boards'],d['accounts']),([],[],0))
        json.dumps(d,allow_nan=False)

    def test_render_is_safe_for_script_context(self):
        data=dict(names=['</script><img src=x>'])
        page=b.html(data,True)
        self.assertNotIn('<img src=x>',page)
        self.assertNotIn('@@BETTORS@@',page)
        raw=page.split('id="bi-data">')[1].split('</script>')[0]
        self.assertEqual(json.loads(raw),data)

    def test_snapshot_result_reconciles_with_ledger(self):
        from evidence import bettor_report, stamp
        f=[['@Source','tout','',[],{'nfl':[.5,1]}]]
        l=dict(meta=dict(generated_utc='2026-12-09T23:00:00Z'),K=['clv','clvn'],F=f,
               P=[[0,0,'Dec 9 5:00pm','A',55,'W',0,'https://x.com/user/status/1']],
               G=[['A vs. B','nfl','Dec 9']])
        g=archive()[1]
        g.update(start_utc='2026-12-09T23:00:00Z',price_as_of='2026-12-09T22:00:00Z',
                 tracked=[dict(kind='tout',call='side',side='A',name='@SOURCE',post='https://x.com/user/status/1')])
        result=bettor_report(l,[(stamp(g['price_as_of']),dict(games=[g]))])
        p=result['profiles'][0]
        self.assertEqual(p['clv'],[.5,1])
        self.assertEqual(p['record'],[1,1,.55])
        self.assertEqual(p['archive'][:4],[1,0,0.,1])
        self.assertEqual(result['boards'][0]['y'],1)
