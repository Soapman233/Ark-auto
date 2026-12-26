"""Synthetic paired openings only. Never read saved training or test games."""
import json
import math
from pathlib import Path
import sys
from unittest import TestCase, skipUnless

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from train_silver_six import HIDDEN, MEMBERS, STEPS, fit_batch


def batch():
    plain = dict(win=True, hiddenCleared=True, peak=501, total=501, high=1,
                 capped=0, courtRounds=0, courtPeak=0)
    credited = dict(plain, courtRounds=2, courtPeak=501)
    rows = []
    for i in range(8):
        sign = 1 if i % 2 else -1
        rows.append(dict(seed=10+i, x=[sign, 7],
                         baseline=plain if sign > 0 else credited,
                         alternative=credited if sign > 0 else plain))
    return dict(rule='silver-six-v1-collect-synthetic', features=['signal', 'constant'],
                goal=dict(cap=999, highAbove=500, lowBelow=200),
                seeds=list(range(18, 9, -1)), rows=rows)


def predict(model, x):
    """Evaluate exported weights independently of PyTorch, as in the JS ranker."""
    z = [(v-m)/s for v, m, s in zip(x, model['mean'], model['scale'])]
    hidden = [math.tanh(b + sum(a*v for a, v in zip(w, z)))
              for b, w in zip(model['b1'], model['w1'])]
    return model['b2'] + sum(w*v for w, v in zip(model['w2'], hidden))


class SilverSix(TestCase):
    def test_cpu_deterministic_export_and_reward(self):
        data = batch()
        model, pred = fit_batch(data, 'cpu')
        repeat, again = fit_batch(batch(), 'cpu', graph=False)
        self.assertEqual(model, repeat)
        self.assertTrue(torch.equal(pred, again))
        self.assertEqual(pred.dtype, torch.float64)
        model = json.loads(json.dumps(model, allow_nan=False))
        self.assertEqual(model['format'], 'bond-ranker-v1')
        self.assertEqual(model['features'], data['features'])
        meta = model['training']
        self.assertEqual((meta['members'], meta['hidden'], meta['steps']), (MEMBERS, HIDDEN, STEPS))
        self.assertEqual((meta['device'], meta['graph']), ('cpu', False))
        self.assertEqual(meta['sourceSeeds'], list(range(10, 19)))
        self.assertEqual(meta['seeds'], list(range(10, 18)))
        self.assertEqual(meta['rows'], 8)
        self.assertEqual(model['scale'][1], 1)
        self.assertTrue(all(w[1] == 0 for w in model['w1']))
        for key in ['w1', 'b1', 'w2']:
            self.assertEqual(len(model[key]), MEMBERS * HIDDEN)
        for row, value in zip(data['rows'], pred.tolist()):
            self.assertAlmostEqual(predict(model, row['x']), value, places=10)
        self.assertTrue(model['checks'])
        for check in model['checks']:
            self.assertAlmostEqual(predict(model, check['x']), check['score'], places=10)
        # Only the two credited rounds and the 501-layer court bonus differ.
        target = torch.tensor([-1.4, 1.4] * 4, dtype=pred.dtype)
        rmse = (pred-target).square().mean().sqrt().item()
        self.assertAlmostEqual(meta['rmse'], rmse, places=10)
        self.assertLess(rmse, 0.1)

    def test_tied_returns_have_zero_preference(self):
        data = batch()
        for row in data['rows']:
            row['alternative'] = row['baseline']
        model, pred = fit_batch(data, 'cpu', members=3, steps=8)
        self.assertEqual(pred.count_nonzero().item(), 0)
        self.assertEqual(predict(model, [10, 13]), 0)

    def test_rejects_invalid_training_inputs(self):
        for change in [dict(seeds=list(range(10, 17))),
                       dict(seeds=[10] + batch()['seeds']), dict(seeds=batch()['seeds'] + ['extra']),
                       dict(rule='silver-check-v1-collect'),
                       dict(goal=dict(cap=999, highAbove=499, lowBelow=200)),
                       dict(rows=[]), dict(features=['duplicate', 'duplicate'])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                fit_batch(dict(batch(), **change), 'cpu')
        for change in [dict(seed=11), dict(x=[0]), dict(x=[math.nan, 2]),
                       dict(alternative=dict(batch()['rows'][0]['alternative'], courtPeak=501))]:
            data = batch()
            data['rows'][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                fit_batch(data, 'cpu')
        for options in [dict(steps=0), dict(members=-1), dict(steps=2.1)]:
            with self.assertRaises(ValueError):
                fit_batch(batch(), 'cpu', **options)
        with self.assertRaises(ValueError):
            fit_batch(batch(), 'unsupported')

    @skipUnless(torch.cuda.is_available(), 'CUDA is unavailable')
    def test_cuda_graph_matches_eager_cpu_and_exact_step_count(self):
        for steps in (4, 5, 17):
            with self.subTest(steps=steps):
                def train(device, n=steps, graph=True):
                    return fit_batch(batch(), device, graph=graph, members=4, steps=n)

                cpu, expected = train('cpu')
                eager, eager_pred = train('cuda', graph=False)
                gpu, captured = train('cuda')
                self.assertFalse(eager['training']['graph'])
                self.assertEqual(gpu['training']['graph'], steps > 4)
                for model in (cpu, eager, gpu):
                    self.assertEqual(model['training']['steps'], steps)
                torch.testing.assert_close(captured, expected, atol=1e-9, rtol=1e-9)
                torch.testing.assert_close(captured, eager_pred, atol=1e-9, rtol=1e-9)
                # Catch an off-by-one in warm-up/replay even if metadata agrees.
                for neighbor in (steps-1, steps+1):
                    _, adjacent = train('cpu', neighbor)
                    self.assertGreater((adjacent-captured).abs().max().item(), 1e-5)
