from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_split_rank as split


def model(value=0.1):
    return dict(weights=[value], keys=[], mean=[], scale=[], threshold=.05)


class SplitTests(unittest.TestCase):
    def test_earliest_acceptance_wins_without_future_features(self):
        bad = dict(model(), keys=["future"], mean=[0], scale=[1], weights=[1,1])
        result = split.choose(dict(offer=model(),buy=bad), dict(buy=(8,{}),offer=(7,{})))
        self.assertEqual(result,dict(choice="offer",scores=dict(offer=.1)))

    def test_pass_and_fallback(self):
        m = dict(offer=model(.05), buy=model(.1))
        self.assertEqual(split.choose(m,dict(offer=(2,{}),buy=(3,{})))["choice"],"buy")
        self.assertEqual(split.choose(m,dict(offer=(2,{})))["choice"],"base")
        self.assertEqual(split.choose(m,{})["choice"],"base")
        self.assertEqual(split.choose(dict(offer=None,buy=None),dict(offer=(1,{})))["choice"],"base")

    def test_reject_ambiguous_order_or_changed_threshold(self):
        with self.assertRaises(ValueError):
            split.choose(dict(buy=model(),offer=model()),dict(buy=(1,{}),offer=(1,{})))
        with self.assertRaises(ValueError):
            split.choose(dict(buy=model(),offer=dict(model(),threshold=.01)),dict(offer=(1,{})))

    def test_one_seed_is_excluded_from_both_fits(self):
        rows = [dict(seed=n,style=str(n),opportunities=dict(buy=(1,{}),offer=(2,{})),
                     targets=dict(buy=n,offer=-n)) for n in (1,2,3)]
        with patch.object(split,"fit",return_value=None) as train:
            out = split.cross_validate(rows)
        self.assertEqual([p["choice"] for p in out],["base"]*3)
        self.assertEqual([[s for _,s in c.args[0]] for c in train.call_args_list],
                         [[2,3],[-2,-3],[1,3],[-1,-3],[1,2],[-1,-2]])
        with self.assertRaises(ValueError):
            split.cross_validate([*rows,rows[0]])


if __name__=="__main__":
    unittest.main()
