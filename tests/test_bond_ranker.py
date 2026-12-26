"""Synthetic paired rollouts only. No engine, server or device is needed."""
import json
import math
from pathlib import Path
import sys
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from train_bond_ranker import combine, fit, reward


PEAK_GOAL = dict(cap=999, highAbove=500, lowBelow=200)


def game(total=1000, kinds=5, win=True, hidden=True):
    return dict(total=total, kinds=kinds, win=win, hiddenCleared=hidden)


def peak_game(*layers, win=True, hidden=True):
    return dict(win=win, hiddenCleared=hidden, total=sum(layers), peak=max(layers, default=0),
                high=sum(v > 500 for v in layers), capped=layers.count(999))


def sample(seed, value, alternative):
    return dict(seed=seed, x=[value, 4], baseline=game(), alternative=alternative)


def data():
    rows = [sample(i, i - 5.5, game(1200, 6) if i >= 6 else game(900, 4))
            for i in range(12)]
    return dict(features=['signal', 'constant'], rows=rows)


def predict(net, x):
    z = [(v - m) / s for v, m, s in zip(x, net['mean'], net['scale'])]
    hidden = [math.tanh(b + sum(a * v for a, v in zip(w, z)))
              for b, w in zip(net['b1'], net['w1'])]
    return net['b2'] + sum(a * v for a, v in zip(net['w2'], hidden))


class Ranker(TestCase):
    def test_batch_provenance_includes_openings_without_decisions(self):
        a = dict(rule='parent-A', features=['x', 'c'], seeds=[1, 2], rows=[sample(1, 1, game())])
        b = dict(rule='parent-A', features=['x', 'c'], seeds=[3], rows=[sample(3, 3, game())])
        merged = combine([a, b])
        self.assertEqual(fit(merged)['training']['sourceSeeds'], [1, 2, 3])
        for change in [dict(rule='parent-B'), dict(features=['c', 'x']),
                       dict(seeds=[2, 3]), dict(rows=[sample(1, 1, game())])]:
            with self.assertRaises(ValueError):
                combine([a, {**b, **change}])

    def test_joint_bonus_and_safety(self):
        self.assertGreater(reward(game()), reward(game(999, 5)))
        self.assertGreater(reward(game()), reward(game(1000, 4)))
        self.assertGreater(reward(game(1, 0)), reward(game(2500, 9, hidden=False)))
        self.assertEqual(reward(game(2500, 9, win=False, hidden=False)), 0)

    def test_peak_reward_boundaries_and_caps(self):
        self.assertEqual(reward(peak_game(hidden=False), PEAK_GOAL), 10)
        self.assertEqual(reward(peak_game(999, 999, win=False, hidden=False), PEAK_GOAL), 0)
        for peak, bonus in [(199, 0), (200, 0), (500, 0), (501, 1), (998, 1), (999, 3.5)]:
            expected = 15 + bonus + 1.2 * (peak / 999) ** 2 + 0.25 * peak / 3000
            self.assertAlmostEqual(reward(peak_game(peak), PEAK_GOAL), expected)
        for layers in [(999, 999, 501, 501), (999, 999, 999, 999)]:
            self.assertAlmostEqual(reward(peak_game(*layers), PEAK_GOAL), 24.45)

    def test_peak_batches_export_and_fit(self):
        batch = dict(rule='parent-A', features=['x'], goal=PEAK_GOAL)
        a = dict(batch, seeds=[1, 2], rows=[dict(seed=1, x=[-1], baseline=peak_game(999),
                                              alternative=peak_game(500))])
        b = dict(batch, seeds=[3], rows=[dict(seed=3, x=[1], baseline=peak_game(500),
                                            alternative=peak_game(999))])
        net = json.loads(json.dumps(fit(combine([a, b])), allow_nan=False))
        meta = net['training']
        self.assertEqual(meta['sourceSeeds'], [1, 2, 3])
        self.assertEqual(meta['goal'], PEAK_GOAL)
        self.assertEqual(meta['weights'], dict(main=10, hidden=5, capped=2.5, high=1,
                                               peak=1.2, total=0.25))
        self.assertEqual(meta['caps'], dict(capped=2, high=3, peak=999, total=3000))
        self.assertEqual((len(net['w1']), meta['steps']), (4, 150))
        self.assertAlmostEqual(meta['meanDelta'], 0.0)
        self.assertGreater(predict(net, [1]), 0)
        self.assertLess(predict(net, [-1]), 0)
        for check in net['checks']:
            self.assertAlmostEqual(predict(net, check['x']), check['score'], places=10)

    def test_court_rewards_require_credited_bond(self):
        def delta(peak, rounds, win=True, rule='court-999-rush-v2-test'):
            g = peak_game(999, win=win, hidden=win)
            row = dict(seed=1, x=[1], baseline=dict(g, courtPeak=0, courtRounds=0),
                       alternative=dict(g, courtPeak=peak, courtRounds=rounds))
            return fit(dict(goal=PEAK_GOAL, rule=rule,
                            features=['x'], rows=[row]))['training']['meanDelta']
        self.assertAlmostEqual(delta(500, 1), 0.2)
        self.assertAlmostEqual(delta(501, 1), 1.2)
        self.assertAlmostEqual(delta(999, 4), 4.1)
        self.assertAlmostEqual(delta(999, 4, rule='silver-conditional-v3-test'), 4.1)
        self.assertAlmostEqual(delta(0, 0, rule='silver-conditional-v3-test'), 0.0)
        for stage in ['collect', 'build']:
            rule = 'silver-review-v1-' + stage + '-test'
            self.assertAlmostEqual(delta(500, 1, rule=rule), 0.2)
            self.assertAlmostEqual(delta(501, 1, rule=rule), 1.2)
            self.assertAlmostEqual(delta(999, 4, rule=rule), 4.1)
        self.assertEqual(delta(999, 4, False), 0)
        for stage in ['collect', 'level', 'build']:
            rule = 'silver-check-v1-' + stage + '-test'
            self.assertAlmostEqual(delta(999, 4, rule=rule), 4.1)
            self.assertEqual(delta(999, 4, False, rule=rule), 0)
        for peak, rounds in [(501, 0), (1000, 2), (999, 16)]:
            with self.assertRaises(ValueError):
                delta(peak, rounds)

    def test_distinct_goals_and_result_fields(self):
        old = dict(rule='parent-A', features=['x', 'c'], seeds=[1], rows=[sample(1, 1, game())])
        new = dict(rule='parent-A', features=['x', 'c'], seeds=[2], rows=[], goal=PEAK_GOAL)
        for batches in ([old, new], [new, old]):
            with self.assertRaises(ValueError):
                combine(batches)
        self.assertEqual(fit(old), fit(dict(old, goal=dict(total=1000, kinds=5, floor=50))))
        for goal in [None, dict(PEAK_GOAL, cap=1000), dict(PEAK_GOAL, extra=1),
                     dict(cap=999, highAbove=500), dict(PEAK_GOAL, lowBelow=200.0), PEAK_GOAL]:
            with self.assertRaises(ValueError):
                fit(dict(old, goal=goal))
        with self.assertRaises(ValueError):
            fit(dict(old, rows=[sample(1, 1, peak_game(999))]))
        for change in [dict(high=0), dict(capped=0), dict(capped=3), dict(peak=1000),
                       dict(total=1499), dict(high=True), dict(kinds=2)]:
            with self.assertRaises(ValueError):
                reward(dict(peak_game(999, 501), **change), PEAK_GOAL)

    def test_tanh_export_and_determinism(self):
        net = json.loads(json.dumps(fit(data()), allow_nan=False))
        self.assertEqual(net, fit(data()))
        self.assertEqual(net['format'], 'bond-ranker-v1')
        self.assertEqual(net['scale'][1], 1)
        self.assertGreater(predict(net, [5, 4]), 0)
        self.assertLess(predict(net, [-5, 4]), 0)
        self.assertEqual(predict(net, [0, 3]), predict(net, [0, 9]))
        self.assertLess(net['training']['rmse'], net['training']['constantRmse'])
        for check in net['checks']:
            self.assertAlmostEqual(predict(net, check['x']), check['score'], places=10)

    def test_equal_seed_weight_and_zero_target(self):
        rows = [sample(1, 0, game()), sample(1, 0, game()), sample(2, 8, game())]
        net = fit(dict(features=['x', 'c'], rows=rows))
        self.assertEqual(net['mean'], [4, 4])
        self.assertEqual(net['scale'], [4, 1])
        self.assertEqual(net['training']['seeds'], [1, 2])
        self.assertEqual(predict(net, [1, 9]), 0)

    def test_invalid_features_and_results(self):
        for invalid in [[], [1], [True, 0], [math.nan, 2]]:
            case = data()
            case['rows'][0]['x'] = invalid
            with self.assertRaises(ValueError):
                fit(case)
        with self.assertRaises(ValueError):
            fit(dict(features=['x'], rows=[]))
        with self.assertRaises(ValueError):
            reward(game(100, 5))
        with self.assertRaises(ValueError):
            reward(game(win=False, hidden=True))

    def test_retains_unusable_source_seeds_for_holdout_check(self):
        case = dict(features=['x', 'c'], rows=[sample(23, 0, game())],
                    rule='test', seeds=[25, 23])
        result = fit(case)['training']
        self.assertEqual(result['seeds'], [23])
        self.assertEqual(result['sourceSeeds'], [23, 25])
        self.assertEqual(result['rule'], 'test')
        for seeds in [[25], [23, 23], [23, None]]:
            with self.assertRaises(ValueError):
                fit({**case, 'seeds': seeds})
