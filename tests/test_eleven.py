import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from train_eleven import PREFIX, paired
from train_bond_ranker import PEAK_GOAL


def change(arm='pallas', **kwargs):
    base = dict(win=True, hiddenCleared=True, peak=550, high=1, capped=0, target=200,
                total=1200, otherHigh=0, doublePallas=False, doubleRose=False,
                streak=0, courtCap=False)
    row = dict(seed=1, x=[1], baseline=base, alternative=dict(base, **kwargs))
    return paired(dict(features=['a'], rows=[row], rule=PREFIX+arm, goal=PEAK_GOAL))[-1][0]


class ElevenReward(TestCase):
    def test_double_is_a_bonus_only_with_a_live_bond(self):
        self.assertGreater(change(doublePallas=True), 0)
        self.assertEqual(change(target=199, doublePallas=True), change(target=199))
        self.assertEqual(change('variety', doublePallas=True), 0)
        self.assertLess(change(hiddenCleared=False, doublePallas=True, target=501), 0)

    def test_high_bonus(self):
        self.assertGreater(change('sargon', target=501) - change('sargon', target=500), 3.9)
        self.assertGreater(change('variety', otherHigh=1), 0)

    def test_malformed(self):
        for update in [dict(otherHigh=2), dict(streak=16), dict(target=551),
                       dict(doublePallas=1), dict(courtCap=True)]:
            with self.assertRaises(ValueError):
                change(**update)