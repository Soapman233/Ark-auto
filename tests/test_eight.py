import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from train_eight import paired, PREFIX
from train_bond_ranker import PEAK_GOAL


def data(plan, **extras):
    first = dict(win=True, hiddenCleared=True, total=1200, peak=550, high=1,
                 capped=0, target=180, streak=0, rear=0, elite=False, second=450, rare=180)
    row = dict(x=[1], seed=3, baseline=first, alternative=dict(first, **extras))
    return dict(rule=PREFIX+plan, goal=PEAK_GOAL, features=['x'], rows=[row])


class EightRewards(TestCase):
    def test_second_high_and_rare(self):
        self.assertGreater(paired(data('pair', second=501, high=2))[-1][0], 0)
        self.assertGreater(paired(data('feed', rare=200))[-1][0], 0)
        self.assertEqual(paired(data('merge', rare=200))[-1][0], 0)

    def test_no_trade_of_hidden_clear_for_upgrade(self):
        self.assertGreater(paired(data('invest', elite=True))[-1][0], 0)
        self.assertLess(paired(data('invest', elite=True, hiddenCleared=False))[-1][0], 0)

    def test_inconsistent_inputs(self):
        for extras in [dict(second=501), dict(second=-1), dict(rare=600), dict(elite=1)]:
            with self.assertRaises(ValueError):
                paired(data('guard', **extras))
        with self.assertRaises(ValueError):
            paired(data('unsupported'))
