"""Audit proposed equipment and last-copy protection at the same action."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_overflow_review as review
from ark_overflow_mimic import classify
from ark_overflow_review import trial


def sample(room=0):
    ti = [(0,0),(1,7,*([0]*9),2),(4,17),(4,25)]
    g = [0.]*32
    g[9] = room/10
    kinds = [0,2,8,8,3,1]
    return ti,[g],kinds,[(-1,-1),(1,-1),(1,2),(1,3),(-1,-1),(-1,-1)],None,[0,8,7,6,4,4],[0,0,17,25,0,0],None


class OverflowTests(unittest.TestCase):
    def test_temp_and_ordinary_or_upgraded_grant(self):
        for item in (17,25):
            self.assertFalse(trial.capacity(1,0,[2],8,item))
            self.assertTrue(trial.capacity(1,1,[2],8,item))
            self.assertTrue(trial.capacity(0,0,[2],8,item))
        for item in (18,26):
            self.assertTrue(trial.capacity(1,0,[2],8,item))
            self.assertFalse(trial.capacity(2,0,[2],8,item))
        self.assertFalse(trial.capacity(0,0,[2],8,10))
        self.assertFalse(trial.capacity(0,0,[2],1,17))
        with self.assertRaises(ValueError):
            trial.capacity(False,0,[2],8,17)

    def test_mimic_pair_uses_ordinary_copies(self):
        self.assertEqual(classify(0,0,[2],2),"pair")
        self.assertEqual(classify(0,0,[2],1),"check-space")
        self.assertEqual(classify(1,1,[2],1),"check-space")
        self.assertEqual(classify(1,0,[2],1),"other")
        self.assertEqual(classify(0,0,[1],0),"other")
        with self.assertRaises(ValueError):
            classify(0,0,[2],None)

    def test_only_hand_and_only_last(self):
        for zones in ([1],[3],[],[2,2],[1,2]):
            self.assertFalse(trial.capacity(0,2,zones,8,25))

    def test_veto_both_items_and_sale_then_break_tie(self):
        self.assertEqual(trial.alternate(sample(),[7,8]),4)
        self.assertEqual(trial.alternate(sample(1),[7,8]),2)
        self.assertEqual(trial.alternate(sample(),[5,6]),2)
        wrong = sample()
        wrong[3][2] = (1,3)
        with self.assertRaises(ValueError):
            trial.warning(wrong,[7,8],2)

    def test_overlap_one_action_one_override(self):
        event = dict(seed=1,round=10,step=9,expected=1,alternative=4,count=6,original="a",appliedChoice="b")
        self.assertEqual(review.changes({9:event},{9:dict(event,proposed=2)}),((9,1,4),))
        with self.assertRaises(ValueError):
            review.changes({9:event},{9:dict(event,alternative=0)})
        with self.assertRaises(ValueError):
            review.actions([event,event])

    def test_cleanup_separate_from_final_fielding(self):
        one = dict(reached=True,uid=dict(layout=[[3,7,2]],cleanup=[]),fielded=False,
                   steps=2,capped=False,aborted=False)
        row = review.inventory(dict(rounds={"13":one,"14":{"reached":False}},team={"hcl":False}))
        self.assertEqual(row["losses"],[13])
        self.assertEqual(row["fielded"],0)


if __name__=="__main__":
    unittest.main()
