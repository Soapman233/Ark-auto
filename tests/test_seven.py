import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from train_seven import paired, PEAK_GOAL, PREFIX


def sample(plan, **extra):
    base = dict(win=True, hiddenCleared=True, total=800, peak=500, high=0,
                capped=0, target=300, streak=1, rear=10)
    row = dict(seed=3, x=[1], baseline=base, alternative=dict(base, **extra))
    return dict(features=['x'], rows=[row], rule=PREFIX + plan, goal=PEAK_GOAL)


class SevenLabels(TestCase):
    def test_streak_and_gains_only_rewarded_on_court(self):
        self.assertGreater(paired(sample('court-guard', streak=2, rear=20))[-1][0], 0)
        self.assertEqual(paired(sample('variety-push', streak=2, rear=20))[-1][0], 0)

    def test_clear_outweighs_crossing_500(self):
        self.assertGreater(paired(sample('variety-guard', target=501, peak=501, high=1))[-1][0], 0)
        self.assertLess(paired(sample('variety-guard', target=501, peak=501, high=1,
                                     hiddenCleared=False))[-1][0], 0)

    def test_targets_cannot_exceed_peak_or_fabricate_rear_credit(self):
        for extra in [dict(target=501), dict(streak=0), dict(rear=0), dict(streak=-1)]:
            with self.assertRaises(ValueError):
                paired(sample('court-relay', **extra))
