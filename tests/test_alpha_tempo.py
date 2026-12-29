"""Synthetic tempo windows. Optional NumPy and CPU tensor checks need no engine or weights."""
from importlib.util import find_spec
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import alpha_tempo as tempo


class TempoTests(unittest.TestCase):
    def test_late_windows_only_for_normal_rounds_with_space(self):
        for rnd in range(16):
            for left in (18.999, 19., 35.8, 35.801):
                for ratio in (0., .875, 1., 1.125):
                    with self.subTest(rnd=rnd, left=left, ratio=ratio):
                        self.assertEqual(tempo.eligible(rnd, left, ratio, [0, 1, 6]),
                                         1 <= rnd <= 13 and 19 <= left <= 35.8 and ratio < 1.)
        for invalid in (-1, float("inf"), float("nan")):
            self.assertFalse(tempo.eligible(7, 22., invalid, [0, 6, 2]))
            self.assertFalse(tempo.eligible(7, invalid, .75, [0, 6, 2]))

    def test_end_field_and_turnover_are_all_required(self):
        for kind in range(14):
            self.assertEqual(tempo.eligible(8, 25, .5, (0, 6, kind)), kind in (1, 2, 3, 7))
        for choices in ([], [0, 2], [6, 3], [0, 6, 6, 8, 9, 11]):
            self.assertFalse(tempo.eligible(8, 25, .5, choices))

    def test_one_checkpoint_and_new_openings(self):
        self.assertEqual(tempo.Tempo.checkpoints, ("tempo-1",))
        self.assertEqual(tempo.Chained.checkpoints, ("chain-1",))
        plans = (tempo.base.SPLITS, tempo.base.GROUP_SPLITS, tempo.base.TEMPORAL_SPLITS)
        past = [split for plan in plans for split in plan.values()]
        for start,n in (tempo.BLIND, tempo.CHAIN_BLIND):
            self.assertGreater(n, 0)
            for first,count in past:
                self.assertTrue(first+count <= start or start+n <= first)
            past.append((start,n))


if find_spec("numpy") is not None:
    import numpy as np

    def trace(steps):
        # Each row is (round, candidate types, selected index, deployed/cap, selected item).
        # Keep an unused second token per step so incorrect global indexing is observable.
        n = len(steps)
        length = np.asarray([len(s[1]) for s in steps])
        offsets = np.r_[0, length.cumsum()]
        actions = np.asarray([s[2] for s in steps], dtype=np.int16)
        items = np.zeros(offsets[-1], dtype=np.uint16)
        items[offsets[:-1]+actions] = [s[4] for s in steps]
        tf = np.ones((2*n, 32), dtype=np.float16)
        tf[::2,16] = [s[3] for s in steps]
        return NS(N=n, steps=np.flatnonzero(length>1), games=[dict(start=0,n=n)],
                  koff=offsets, a=actions, cI=items, tf=tf, toff=np.arange(0,2*n+1,2),
                  ct=np.asarray([k for s in steps for k in s[1]], dtype=np.uint8),
                  round=np.asarray([s[0] for s in steps], dtype=np.int16))

    class TempoPrefixTests(unittest.TestCase):
        def test_paid_buy_cut_after_single_choice_costs_and_end(self):
            # 53.177 s at entry. Two forced buys leave 28.977 s, selling
            # takes it to 22.777 s. Another buy needs 24.1 s including Ready.
            run = trace([(1,[1],0,.5,0)]*2 + [(1,[0,2,6],1,.5,0), (1,[0,1,6],1,.5,0),
                        (1,[0,3,6],2,.5,0), (2,[0,1,6],0,.5,0), (2,[0,3,6],2,.5,0)])
            t = tempo.Tempo(None)
            t.prepare(run)
            self.assertEqual(run.steps.tolist(), [2,5])
            self.assertEqual(np.flatnonzero(run.urgent).tolist(), [2])
            self.assertEqual(t.stats["budgetStops"], 1)
            self.assertEqual(t.stats["inputDecisions"], 5)
            self.assertEqual(t.stats["earlyDecisions"], 2)

        def test_all_rounds_reset_with_separate_boss_floor(self):
            limits = (65,65,65,95,95,100,105,105,125,125,125,125,150,195,215)
            steps, kept, urgent = [], [], []
            for rnd, seconds in enumerate(limits, 1):
                floor = 33 if rnd >= 14 else 19
                left = seconds - 11.823
                while left >= floor:
                    kept.append(len(steps))
                    if rnd < 14 and left <= 35.8:
                        urgent.append(len(steps))
                    steps.append((rnd,[0,3,6],1,.875,0))
                    left -= 4.5
                steps.extend([(rnd,[0,3,6],1,.875,0)]*2)
            run = trace(steps)
            t = tempo.Tempo(None)
            t.prepare(run)
            self.assertEqual(run.steps.tolist(), kept)
            self.assertEqual(np.flatnonzero(run.urgent).tolist(), urgent)
            self.assertEqual(t.stats["budgetStops"], 15)

        def test_unsupported_choice_closes_only_that_seats_round(self):
            run = trace([(0,[0,6],0,.5,0), (1,[10,10],1,.5,0), (1,[12,12],1,.5,0),
                         (1,[0,2],1,.5,0), (1,[0,2],1,.5,5), (1,[0,6],1,.5,0),
                         (2,[0,11],1,.5,0), (2,[0,6],1,.5,0),
                         (3,[0,13],1,.5,0), (3,[0,1],1,.5,0),
                         (4,[0,2],1,.5,0), (4,[0,1],1,.5,0)])
            run.games = [dict(start=0,n=11), dict(start=11,n=1), {}, {}]
            t = tempo.Tempo(None)
            t.prepare(run)
            self.assertEqual(run.steps.tolist(), [3,10])
            self.assertEqual(t.stats["unsupportedStops"], 3)
            self.assertFalse(run.urgent.any())

    class ChainedPrefixTests(unittest.TestCase):
        def test_reward_overrun_removes_only_the_current_chain(self):
            # At 28.977 seconds a buy leaves room for zero rewards, a sale
            # or equip for one. The next offer would consume the Ready reserve.
            for kind, idx, count in (("buy",1,1), ("sell",2,2), ("equip",4,2)):
                for overrun in (False, True):
                    with self.subTest(kind=kind, overrun=overrun):
                        n = count if overrun else count-1
                        trigger = (1,[0,1,2,6,8],idx,.875,0)
                        run = trace([(1,[0,1],1,.875,0)]*2 + [trigger] +
                                    [(1,[9,9,9],1,.875,0)]*n +
                                    [(1,[0,6],1,.875,0), (2,[0,1,6],2,.875,0)])
                        t = tempo.Chained(None)
                        t.prepare(run)
                        expected = [0,1] if overrun else list(range(3+n))
                        self.assertEqual(run.steps.tolist(), expected+[4+n])
                        self.assertEqual(np.flatnonzero(run.urgent).tolist(), [] if overrun else [2])
                        self.assertEqual(t.stats["removedPrefixes"], count if overrun else 0)
                        self.assertEqual(t.stats["rewardOverruns"], int(overrun))
                        self.assertEqual(t.stats["fieldWindows"], int(not overrun))

        def test_trigger_not_transferred_across_rounds_or_seats(self):
            for boss, buys in ((14,12), (15,14)):
                run = trace([(13,[0,3],1,.5,0)] + [(boss,[1],0,.5,0)]*buys +
                            [(boss,[0,2,6],1,.5,0), (boss,[9,9],0,.5,0),
                             (boss,[0,6],1,.5,0), (1,[0,6],1,.5,0)])
                run.games = [dict(start=0,n=run.N-1), dict(start=run.N-1,n=1), {}, {}]
                t = tempo.Chained(None)
                t.prepare(run)
                self.assertEqual(run.steps.tolist(), [0])
                self.assertEqual(t.stats["removedPrefixes"], 1)
                self.assertEqual(t.stats["rewardOverruns"], 1)
                self.assertFalse(run.urgent.any())

        def test_masks_reduce_to_legal_turnover_before_labeling(self):
            for item in (0,5):
                # 22.777 s. The buy is too expensive. Only the chess sale
                # can still make this a turnover-vs-field decision.
                run = trace([(1,[1],0,.5,0)]*2 + [(1,[2],0,.5,0),
                            (1,[0,1,6,2,11,13],2,.5,0), (2,[0,11],0,.5,0)])
                run.cI[run.koff[3]+3] = item
                t = tempo.Chained(None)
                t.prepare(run)
                self.assertEqual(run.usable[3:9].tolist(), [True,False,True,not item,False,False])
                self.assertEqual(run.steps.tolist(), [3])
                self.assertEqual(bool(run.urgent[3]), not item)

        def test_forbidden_selection_stops_the_round_and_does_not_resample(self):
            for ct, item in ((11,0), (13,0), (2,5)):
                run = trace([(1,[0,6,ct],2,.75,item), (1,[0,1,6],2,.75,0), (2,[0,6],1,.75,0)])
                t = tempo.Chained(None)
                t.prepare(run)
                self.assertEqual(run.steps.tolist(), [2])
                self.assertEqual(t.stats["cutoffs"], 1)
                self.assertFalse(run.usable[2])


if find_spec("numpy") is not None and find_spec("torch") is not None:
    class TempoPenaltyTests(unittest.TestCase):
        def test_cpu_gradient_tilts_only_legal_fields_on_active_rows(self):
            import torch
            run = NS(urgent=np.array([False, False, True]))
            b = dict(ct=torch.tensor([[0,6,6,2,11,2,6]]*2),
                     cI=torch.tensor([[0,0,0,0,0,1,0]]*2),
                     cmask=torch.tensor([[True]*6+[False]]*2))
            scores = torch.tensor([[0.,.4,-.2,.1,2.,3.,5.]]*2, requires_grad=True)
            old = scores.detach().log_softmax(1)
            loss = tempo.Tempo.penalty(run,np.array([2,0]),b,old,scores.log_softmax(1))
            self.assertTrue(torch.isfinite(loss))
            loss.backward()
            target = torch.tensor([0.,1.8,1.2,.1]).softmax(0)
            expected = torch.zeros_like(scores)
            expected[0,:4] = scores.detach()[0,:4].softmax(0)-target
            torch.testing.assert_close(scores.grad,expected,rtol=1e-5,atol=1e-6)
            self.assertTrue((scores.grad[0,1:3]<0).all())

        def test_conditional_policy_excludes_padding_and_infeasible_actions(self):
            import torch
            run = trace([(1,[1],0,.5,0)]*2 + [(1,[2],0,.5,0),
                        (1,[0,1,6,2,11,2],2,.5,0), (2,[0,6],1,.5,0)])
            run.cI[8] = 3
            adapt = tempo.Chained(None)
            adapt.prepare(run)
            self.assertEqual(run.steps.tolist(), [3,4])
            indices = np.array([[3,4,5,6,7,8],[9,10,0,0,0,0]])
            b = dict(ct=torch.tensor(run.ct[indices].astype(int)),
                     cI=torch.tensor(run.cI[indices].astype(int)),
                     cmask=torch.tensor([[True]*6,[True]*2+[False]*4]))
            mask = adapt.project(run,run.steps,indices,b)
            self.assertEqual(mask.tolist(), [[True,False,True,True,False,False],
                                              [True,True,False,False,False,False]])
            self.assertTrue(mask.gather(1, torch.tensor([[2],[1]])).all())
            logits = torch.tensor([[1.,50.,3.,2.,80.,90.], [2.,1.,10.,10.,10.,10.]]).log()
            old = logits.masked_fill(~b["cmask"],-1e9).log_softmax(1)
            old = old.masked_fill(~mask,-1e9).log_softmax(1)
            torch.testing.assert_close(old.exp(), torch.tensor([[1/6,0.,.5,1/3,0.,0.],
                                                                [2/3,1/3,0.,0.,0.,0.]]))
            b["cmask"] = mask
            scores = logits.clone().requires_grad_()
            cur = scores.masked_fill(~mask,-1e9).log_softmax(1)
            loss = adapt.penalty(run,run.steps,b,old,cur)
            loss.backward()
            self.assertTrue(torch.isfinite(scores.grad).all())
            self.assertEqual(torch.count_nonzero(scores.grad[~mask]).item(), 0)
            self.assertEqual(torch.count_nonzero(scores.grad[1]).item(), 0)
            self.assertLess(scores.grad[0,2].item(), 0)


if __name__ == "__main__":
    unittest.main()
