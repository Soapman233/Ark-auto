"""Offline synthetic boundary tests for repeated core retention."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_buy_retain as retain
import ark_buy_retain_trial as trial


def plan(rnd=12):
    return dict(seed=126940000, family=[7, 8], code=7, slot=2,
                first=dict(round=rnd, step=4, expected=1, alternative=3, count=7))


class RetentionTests(unittest.TestCase):
    @patch.object(retain, "_book", return_value=(None, None, {7: ("core", 7, 8)}))
    def test_plan_scope(self, _):
        for rnd in (10, 11, 12):
            self.assertEqual(retain.validate(plan(rnd)), "core")
        for invalid in (plan(9), plan(13), dict(plan(), family=[8, 7]), dict(plan(), slot=8)):
            with self.assertRaises(ValueError):
                retain.validate(invalid)

    def test_stage_three_card_draft_has_no_economic_timer(self):
        # Economic choice, draft, economic choice, layout, and unprotected R15.
        run = SimpleNamespace(games=[dict(start=0, seed=126940000, band="band_bonus", n=5)],
                              round=[11, 11, 11, 11, 15], a=[0]*5, koff=range(6), ct=[9, 10, 0, 14, 1])
        actions = {i: (dict(round=11), {}) for i in (0, 2)}
        timers = [dict(step=i, round=11, seed=126940000, ns=400) for i in (0, 2)]
        self.assertEqual(retain._economic_steps(run, actions, timers, plan(11)), {0: 400, 2: 400})
        with self.assertRaises(ValueError):
            retain._economic_steps(run, actions, timers[1:], plan(11))
        run.ct[1] = 2
        with self.assertRaises(ValueError):
            retain._economic_steps(run, actions, timers, plan(11))

    def test_end_cap_and_abort(self):
        steps = [("refresh", True)] * 159
        with self.assertRaises(ValueError):
            retain.termination(steps)
        self.assertTrue(retain.termination(steps + [("freeze", True)])["capped"])
        last = retain.termination(steps + [("end", True)])
        self.assertTrue(last["ended"] and last["hitLimit"])
        self.assertFalse(last["capped"])
        self.assertTrue(retain.termination([("buy", False)] * 13)["aborted"])
        for ops in (steps + [("buy", True)]*2, [("end", True), ("buy", True)]):
            with self.assertRaises(ValueError):
                retain.termination(ops)

    def test_purchase_requires_delta_and_no_uid_guess_on_merge(self):
        self.assertEqual(retain.acquired({}, {5: (7, 1)}, [7, 8], 7, False), 5)
        old = {3:(7, 2), 4:(7, 2)}
        self.assertIsNone(retain.acquired(old, {3:(8, 2)}, [7, 8], 7, True))
        with self.assertRaises(ValueError):
            retain.acquired(old, old, [7, 8], 7, False)

    def test_fail_closed_on_wrong_uid_or_wrong_kind(self):
        mark = dict(seed=12, round=14, step=44, count=4, expected=2, alternative=0)
        choice = json.dumps(dict(kind="end"))
        event = dict(mark, ns=80, copies=1, uid=99, code=8, zone=2, appliedChoice=choice,
                     original=json.dumps(dict(kind="sell", uid=99)))
        def invoke(uid=99, ok=True, kind="end"):
            return retain._override(event, dict(act=choice), dict(act=choice, ok=ok), mark,
                                    uid=uid, code=8, zone=2, kind=kind)
        self.assertEqual(invoke()["uid"], 99)
        for invalid in (dict(uid=100), dict(ok=False), dict(kind="sell")):
            with self.assertRaises(ValueError):
                invoke(**invalid)

    def test_if_no_new_change_entire_trace_must_match(self):
        x = [dict(step=1, action=2)]
        retain.prefix(x, x, [])
        with self.assertRaises(ValueError):
            retain.prefix(x, [dict(step=1, action=3)], [])

    def test_block_run_does_not_cross_steps_uid_or_round(self):
        blocks = [dict(round=r, step=i, uid=u) for r,i,u in
                  ((12,1,2), (12,2,2), (12,3,9), (12,5,9), (13,6,9))]
        self.assertEqual(trial.longest(blocks), 2)
        self.assertEqual(trial.longest([]), 0)


if __name__ == "__main__":
    unittest.main()
