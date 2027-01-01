"""Training-only sale intervention. No model, game data, simulator or device needed."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_shield as sh


CARDS = {i:(a,a+1) for a in (1,3,5,7) for i in (a,a+1)}


def query():
    c = dict(kind="buy", index=2, code=13, slot=3)
    return dict(seed=17, step=15, round=8, expected=1, count=3, life=39, choices=[c]), c


def sample(zone=1, code=1, rnd=8, extra=()):
    def card(k, z):
        return (1,k) + (0,)*9 + (z,)
    cells = [(0,0,0,rnd,1)+(0,)*7,card(code,zone)]+[card(*row) for row in extra]
    # A command and the other sale score higher than the tied legal End and Buy.
    return (cells, [], [0,2,1,2,9], [(-1,-1),(1,-1),(-1,-1),(1,-1),(-1,-1)],
            [0,code,11,code,0], [4.,8.,4.,6.,7.], [], "")


@patch.object(sh,"families",return_value=CARDS)
class CourtShieldTests(unittest.TestCase):
    def test_refresh_no_buy_and_unrelated_purchase(self, _):
        q,c = query()
        control = sh.plan(q)
        self.assertIsNone(control["buy"])
        self.assertEqual(control["families"], [[1,2],[3,4],[5,6],[7,8]])
        self.assertEqual(sh.plan(q,c),dict(control,buy={"code":13,"slot":3,"index":2}))
        for row in (dict(q,round=7), dict(q,round=14), dict(q,choices=[]), dict(q,expected=2)):
            with self.assertRaises(ValueError):
                sh.plan(row,c)
        for bad in (dict(c,kind="level"),dict(c,code=0),dict(c,slot=8)):
            with self.assertRaises(ValueError):
                sh.plan(dict(q,choices=[bad]),bad)

    def test_every_family_board_and_hand_r8_to_r14(self, _):
        for rnd in range(8,15):
            for code in CARDS:
                for zone in (1,2):
                    data = sample(zone,code,rnd,[(9,1)])
                    self.assertEqual(sh.decision(data,1,16,rnd),
                                     dict(code=code,zone=zone,copies=1,round=rnd,step=16,
                                          expected=1,alternative=0,count=5))
                    data[5][2] = 4.25
                    self.assertEqual(sh.decision(data,1,16,rnd)["alternative"],2)

    def test_visible_reserve_counts_and_scope(self, _):
        for duplicate in ((1,1),(2,2),(2,3)):
            self.assertIsNone(sh.decision(sample(extra=[duplicate]),1,16,8))
        for d,r in ((sample(zone=3),8),(sample(code=9),8),(sample(rnd=15),15)):
            self.assertIsNone(sh.decision(d,1,16,r))
        self.assertIsNone(sh.decision(sample(),0,16,8))

    def test_ambiguous_or_stale_observation(self, _):
        for column,index,value in ((2,0,1),(2,3,0),(3,1,(0,-1)),(3,1,(1,1)),
                                   (4,1,2),(5,1,1.),(5,0,float("nan"))):
            d = sample()
            d[column][index] = value
            with self.assertRaises(ValueError):
                sh.decision(d,1,16,8)
        with self.assertRaises(ValueError):
            sh.decision(sample(),1,16,9)

    def test_draft_does_not_consume_timer_and_r15_not_guarded(self, _):
        run = SimpleNamespace(round=[8,8,8,9,14,15],ct=[3,10,0,0,0,3],
                              games=[dict(n=6)],koff=range(7),a=[0]*6)
        rows = {i:(dict(round=run.round[i]),{}) for i in (0,2,3,4,5)}
        timers = [dict(round=run.round[i],step=i,ns=75,seed=17) for i in (0,2,3,4)]
        q = dict(step=3,seed=17,round=9)
        self.assertEqual(sh._timings(run,q,rows,timers),{3:75,4:75})
        for invalid in (timers[1:],timers[:-1],timers[:-1]+[dict(timers[-1],seed=18)]):
            with self.assertRaises(ValueError):
                sh._timings(run,q,rows,invalid)


if __name__ == "__main__":
    unittest.main()
