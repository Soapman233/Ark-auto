"""Synthetic delayed-return and data-split tests. No private engine or NumPy required."""
import io
import json
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from alpha040_credit import assign
from alpha040_explore_campaign import campaign
from alpha040_explore_report import validate_splits

STYLE = {"core":["A","B"],"id":"test"}


def observation(s,op=0,r=10,units=(),balance=7,counts=(0,0,0),joint=False):
    return dict(step=s,rnd=r,action=op,units={"A":list(units)} if units else {},
                card=11,item=0,pointer=1,name="A",funds=balance,counts=counts,
                joint=joint,room=4,lp=15)


def flip(area=2):
    return [observation(7,1),
            observation(8,2,units=[(11,1,area,0)],balance=4,counts=(1,0,0)),
            observation(9,balance=5,counts=(1,1,0))]


class Delayed(unittest.TestCase):
    def test_charge_buy_only_with_two_receipts(self):
        for area,penalty in [(1,-.30),(2,-.65)]:
            rows=flip(area)
            before=deepcopy(rows)
            steps,_,count=assign(rows,STYLE)
            self.assertEqual(steps,{7:penalty})
            self.assertEqual(count["singleCopyResale"],1)
            self.assertEqual(rows,before)

    def test_confounds_abort_the_single_copy_trail(self):
        for idx,change in [(0,dict(item=2)),(0,dict(units={"A":[(11,1,1,2)]})),
                           (1,dict(units={"A":[(11,1,1,0),(111,2,2,0)]})),
                           (1,dict(units={"A":[(111,1,1,0)]})),(1,dict(units={"A":[(11,1,2,1)]})),
                           (1,dict(pointer=8)),(2,dict(counts=(1,0,0))),(2,dict(counts=(1,1,1))),
                           (2,dict(rnd=11)),(2,dict(units={"A":[(11,1,1,0)]}))]:
            rows=flip()
            rows[idx].update(change)
            with self.subTest(change=change):
                steps,_,count=assign(rows,STYLE)
                self.assertFalse(steps)
                self.assertNotIn("singleCopyResale",count)

    def test_liquidity_and_meter_are_exempt(self):
        for change in (dict(room=1),dict(funds=2),dict(lp=4)):
            rows=flip()
            rows[1].update(change)
            self.assertFalse(assign(rows,STYLE)[0])
        rows=flip()
        rows[0]["funds"]=5
        self.assertFalse(assign(rows,STYLE)[0])
        self.assertFalse(assign(flip(),dict(STYLE,id="meter"))[0])

    def test_lasting_loss_and_missing_round(self):
        rows=[observation(0,7,joint=True),observation(1),observation(2,15,joint=True),observation(3),
              observation(4,r=12,joint=True),observation(5,r=13,joint=True),observation(6,r=14)]
        steps,streak,stats=assign(rows,STYLE)
        self.assertEqual(steps,{2:-.40})
        self.assertEqual(streak,{12:1.,13:0.})
        self.assertEqual(stats["heldPairs"],1)
        rows[3]["joint"]=True
        self.assertFalse(assign(rows,STYLE)[0])

    def test_four_controls_share_exactly_one_holdout(self):
        arms=dict(base=[4,5],guide=[4,5],trial=[4,5],credit=[4,5])
        self.assertEqual(validate_splits([1,2],arms,set(),delayed=True),{1,2,4,5})
        for changed in (dict(arms,credit=[4,6]),dict(arms,credit=[]),dict(arms,extra=[4,5])):
            with self.assertRaises(ValueError):
                validate_splits([1,2],changed,set(),delayed=True)
        with self.assertRaises(ValueError):
            validate_splits([1,2],arms,set())
        with TemporaryDirectory() as d, redirect_stdout(io.StringIO()) as out:
            root=Path(d)/"plan"
            campaign(root,106500000,48,32,preview=True,delayed=True)
            self.assertFalse(root.exists())
            meta=json.loads(out.getvalue())
            self.assertEqual(meta["simulations"],704)
            self.assertEqual(meta["training"],192)
            self.assertEqual(meta["arms"],list(arms))


if __name__=="__main__":
    unittest.main()
