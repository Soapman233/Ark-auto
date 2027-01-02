"""Counterfactual diagnostics must stay separate from the protected choice."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from test_ark_move_review import sample
from test_ark_move_policy import model
from ark_growth_experiment import choose, ARMS


class Diagnostics(unittest.TestCase):
    def test_holds_cannot_be_promoted_from_the_unrestricted_arm(self):
        q = sample()
        r = choose(q["model"],q["boards"],q["frame"].stage,[[1,2]],[])
        self.assertEqual(tuple(r["action"]),ARMS)
        self.assertEqual(r["action"],dict(dict.fromkeys(ARMS,0),raw=1))

    def test_same_candidate_without_cost_or_support(self):
        q = sample()
        net = model(1.01)
        r = choose(net,q["boards"],q["frame"].stage,[],[1])
        self.assertEqual(r["action"],dict(gated=0,right=0,tight=0,low=0,stable=2,eligible=2,raw=1))
        net["folds"]["yan"]["gains"]=2
        r = choose(net,q["boards"],q["frame"].stage,[],[1])
        self.assertEqual(r["action"],dict(gated=0,right=0,tight=0,low=0,stable=0,eligible=2,raw=1))

    def test_tight_clock_and_right_side_are_separate_scenarios(self):
        q = sample()
        q["boards"][2][1][1]="9,8"
        r = choose(q["model"],q["boards"],q["frame"].stage,[],[1])
        self.assertEqual(r["action"],dict(gated=2,right=0,tight=0,low=2,stable=2,eligible=2,raw=1))


if __name__=="__main__":
    unittest.main()
