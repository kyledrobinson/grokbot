import copy
import json
from pathlib import Path
import unittest
from nhl import pilot as p

SNAP=json.loads((Path(__file__).parent/'nhl/snapshots/2026-12-15-early.json').read_text())

class PaperNHL(unittest.TestCase):
    def setUp(self):
        self.g=copy.deepcopy(next(g for g in SNAP['games'] if g['id']=='tor-min'))
        self.g['asof']='2026-12-15T19:00:00-05:00'
        self.at='2026-12-15T19:20:00-05:00'

    def test_frozen_slate(self):
        self.assertEqual(len(SNAP['games']),11)
        self.assertEqual(p.capture(SNAP['games'],SNAP['at'],'early'),SNAP)
        self.assertTrue(all(g['decision']=='WAIT' for g in SNAP['games']))
        self.assertAlmostEqual(p.fair([-110,-110]),.5)
        self.assertAlmostEqual(p.fair([160,-192]),.63094034)
        self.assertRaises(ValueError,p.fair,[0,-125])

    def test_bad_timing(self):
        for t in ['2026-12-15T20:00:00-05:00','2026-12-15T18:59:00-05:00','2026-12-15T19:41:00-05:00']:
            self.assertRaises(ValueError,p.capture,[self.g],t)
        self.g['asof']='2026-12-15T18:19:59-05:00'
        self.assertRaises(ValueError,p.capture,[self.g],self.at)

    def test_vote_guard(self):
        self.assertEqual(p.votes([['A',1,'x'],['@a',1,'z']]),[0,1])
        self.assertEqual(p.votes([['A',1,'x'],['B',0,'x']]),[0,0])
        self.assertEqual(p.votes([['a',1,'x'],['a',0,'y']]),[0,0])
        self.g['calls']=[['x',0,'1'],['y',0,'2']]
        h=p.capture([self.g],self.at)['games'][0]['home']
        self.assertAlmostEqual(h['reverse']-h['vote'],.06)
        self.assertIsNone(h['rest'])

    def test_pairing_and_duplicates(self):
        s=p.capture([self.g],self.at)
        self.assertRaises(ValueError,p.capture,[self.g,self.g],self.at)
        self.assertEqual(p.grade([s],{})['models']['record']['n'],0)
        self.assertEqual(p.grade([SNAP],{})['selected'],0)
        results={'2026-12-15/tor-min':'Wild'}
        x=p.grade([s,s],results)
        self.assertEqual(x['selected'],1)
        self.assertAlmostEqual(x['models']['record']['control'],(1-.628089)**2)
        self.assertEqual(x['models']['vote']['n'],0)
        self.assertRaises(ValueError,p.grade,[s],{'2026-12-15/tor-min':'Stars'})
        s['games'][0]['home']['market']=.99
        self.assertRaises(ValueError,p.grade,[s],results)
