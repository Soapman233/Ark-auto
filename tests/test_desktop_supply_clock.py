"""Synthetic supply observations only. No harness, images or external packages."""
from copy import deepcopy
import json
from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_supply_clock as clock


MODE, ROUND = "mode_multi_abyss", 11
PAGE = [dict(idx=i, id=f"item_{i}", tier=i+1, kind=None) for i in range(6)]
NORMAL = [(clock.READ, 28, 100, 101), (clock.PICK, 27, 101.25, 102.25),
          (clock.CONFIRM, 25, 102.75, 103.75)]


def window(n=3):
    w = clock.Window()
    for args in NORMAL[:n]:
        w.check(*args, page=deepcopy(PAGE))
    return w


class SupplyClock(unittest.TestCase):
    def test_independent_one_second_reads_and_tighter_deadline(self):
        self.assertEqual(Path(clock.__file__).resolve().parent, APP / "tools")
        self.assertEqual(clock.STEPS, ("Desktop.SupplyRead", "Desktop.SupplyPick", "Desktop.SupplyConfirm"))
        w = clock.Window()
        for step, seconds, start, now in NORMAL:
            with patch.object(clock, "perf_counter", return_value=now):
                w.check(step, seconds, start, page=deepcopy(PAGE))
        proof = json.loads(json.dumps(w.receipt(MODE, ROUND)))
        self.assertEqual([row["leftMs"] for row in proof["checks"]], [27000, 25750, 24000])
        self.assertTrue(clock.valid_clock(proof, MODE, ROUND, page=PAGE))
        self.assertFalse(clock.valid_clock(proof, MODE, ROUND, page=PAGE[:5]))
        self.assertFalse(clock.valid_clock(proof, MODE, ROUND+1))
        self.assertFalse(clock.valid_clock(proof, "mode_multi_funny", ROUND))
        proof["checks"][0]["ids"][0] = "other"
        w.checks.clear()
        self.assertTrue(clock.valid_clock(w.receipt(MODE, ROUND), MODE, ROUND, page=PAGE))
        with self.assertRaises(RuntimeError):
            w.receipt(MODE, ROUND+1)

    def test_time_must_exist_for_later_reads_and_confirmation(self):
        for index, remaining in enumerate((9, 6, 3)):
            with self.subTest(step=clock.STEPS[index]):
                w = window(index)
                step, _, start, now = NORMAL[index]
                with self.assertRaisesRegex(RuntimeError, "余时不足"):
                    w.check(step, remaining, start, now, page=PAGE)
                self.assertEqual(len(w.checks), index)
                with self.assertRaises(RuntimeError):
                    w.check(*NORMAL[index], page=PAGE)
                window(index).check(step, remaining, start, now-.01, page=PAGE)

    def test_repeated_and_missing_steps_are_terminal(self):
        for count, step in ((0, 1), (1, 0), (1, 2), (2, 1), (3, 2)):
            w = window(count)
            with self.assertRaises(RuntimeError):
                w.check(*NORMAL[step], page=PAGE)
            self.assertEqual(len(w.checks), count)
            with self.assertRaises(RuntimeError):
                w.receipt(MODE, ROUND)
        for i in range(3):
            with self.assertRaises(RuntimeError):
                window(i).receipt(MODE, ROUND)

    def test_reject_changed_missing_and_ambiguous_slots(self):
        pages = [None, {}, PAGE[:5], PAGE+[PAGE[0]], list(reversed(PAGE))]
        for change in (dict(idx=False), dict(idx=1), dict(id=""), dict(id="new"), dict(id=[]),
                       dict(soldOut=True), dict(soldOut=None)):
            pages.append([{**PAGE[0], **change}, *PAGE[1:]])
        for n in (1, 2):
            for page in pages:
                with self.subTest(n=n, page=page):
                    w = window(n)
                    with self.assertRaises(RuntimeError):
                        w.check(*NORMAL[n], page=page)
                    with self.assertRaises(RuntimeError):
                        w.check(*NORMAL[n], page=PAGE)

    def test_time_reversal_stalls_and_stale_observations(self):
        for value, started, now in (
                (27, 100.99, 102), (27, 102, 101.99), (29, 101.25, 102),
                (28, 101.75, 102.25), (24, 101.25, 103.5), (24, 103.5, 104.1),
                (1, 131, 132), (27, float("nan"), 102), (27, 101, float("inf")),
                (27, 101, True), (None, 101, 102), (True, 101, 102), (27., 101, 102),
                (0, 101, 102), (31, 101, 102)):
            with self.subTest(args=(value, started, now)), self.assertRaises(RuntimeError):
                window(1).check(clock.PICK, value, started, now, page=PAGE)
        # Same visible second on two fresh frames cannot extend the deadline.
        w = window(1)
        w.check(clock.PICK, 28, 101.25, 102, page=PAGE)
        self.assertEqual(w.checks[-1]["leftMs"], 26000)
        with self.assertRaises(RuntimeError):
            w.check(clock.CONFIRM, 28, 102.25, 103, page=PAGE)

    def test_receipt_rejects_tampering_without_runtime_state(self):
        proof = window().receipt(MODE, ROUND)
        for invalid in (None, {}, dict(proof, checks=[]), dict(proof, checks=[None]*3),
                        dict(proof, checks=proof["checks"]*2), dict(proof, round=True)):
            self.assertFalse(clock.valid_clock(invalid, MODE, ROUND))
        for change in (dict(observedMs=0), dict(checkedMs=True), dict(seconds=29),
                       dict(checkedMs=4900, leftMs=23100), dict(leftMs=25751),
                       dict(ids=None), dict(ids=["same"]*6)):
            with self.subTest(change=change):
                bad = deepcopy(proof)
                bad["checks"][1].update(change)
                self.assertFalse(clock.valid_clock(bad, MODE, ROUND))


if __name__ == "__main__":
    unittest.main()
