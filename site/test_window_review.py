"""A fixed-clock replay is diagnostic only."""
import unittest
from datetime import datetime
from types import SimpleNamespace

from evidence import paired
from window_review import ET, STEP, hurdle, review


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.row = SimpleNamespace(day='2026-12-01', cutoff=datetime(2026,12,1,6,15,tzinfo=ET),
                                   coin='SOL', risk=.5, move=.001, tilt=1, own=-1,
                                   long_cost=45, short_cost=10)
        self.runs = {self.row.cutoff+i*STEP: {'assets':{'SOL':{'close':p}}}
                     for i,p in enumerate([100,101,102,103,104],1)}

    def run_review(self):
        return review([self.row], self.runs, lambda a:a['close'], paired)

    def test_better_net_side_can_lose_and_differ_from_price_direction(self):
        out = self.run_review()
        self.assertEqual(out['high']['paired'],1)
        self.assertEqual([x['model'] for x in out['early']['scenarios']],[-20,-25,-30])
        self.assertEqual(out['early']['scenarios'][0]['cleared'],0)

    def test_strictly_positive_and_both_sides(self):
        self.row.move = -.001
        self.assertEqual(hurdle([self.row],paired)['scenarios'][0]['cleared'],0)
        self.row.long_cost = None
        self.assertEqual(hurdle([self.row],paired)['paired'],0)
        self.row.move = None
        self.assertEqual(hurdle([self.row],paired)['observed'],0)

    def test_entry_at_next_quarter_and_common_path(self):
        out = self.run_review()
        self.assertEqual(out['assets'],{'SOL':1})
        for h,n in zip(out['holds'],[100,200,400]):
            self.assertAlmostEqual(h['tilt']['model'],n)
            self.assertAlmostEqual(h['momentum']['model'],-n)
        del self.runs[self.row.cutoff+STEP*4]
        self.assertTrue(all(h['tilt']['n']==0 for h in self.run_review()['holds']))

    def test_abstentions_keep_original_hurdle(self):
        self.row.own = 0
        out = self.run_review()
        self.assertEqual((out['matched'],out['early']['paired']),(0,1))
