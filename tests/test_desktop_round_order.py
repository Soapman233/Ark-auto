"""Synthetic cross-round chronology, with no frames or device services."""
from functools import partial
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP / "tools"), str(ROOT / "tests")]
import desktop_joint_audit as audit
from desktop_round_order import ready_order_ok
import test_desktop_joint_audit as fixture


T = fixture.START
WAIT = "waiting for battle result"


def start(rnd):
    return dict(round=rnd, decision="starting battle", t=T, readyTiming=dict(
        verifiedAt=T, elapsedMs=1000, beforeSec=19))


def native(at=T-.750, task=77):
    return {41: [(at, dict(task_id=task, name="Battle.ReadyOnce"))],
            42: [(T-.450, dict(task_id=task, name="Battle.ClickReady"))],
            43: [(T-.040, dict(task_id=task, name="Battle.ReadySubmitted"))]}


class RoundOrderTests(unittest.TestCase):
    def test_shortcut_without_prep_start(self):
        for rnd in (2, 3, 14):
            ready = start(rnd)
            for ms, allowed in ((-31000, True), (-750, True), (-650, False),
                                (-200, False), (-15, False)):
                with self.subTest(round=rnd, prior_wait_ms=ms):
                    rows = [dict(round=rnd-1, decision="prep", t=T-32),
                            dict(round=rnd-1, decision=WAIT, t=T+ms/1000), ready,
                            dict(round=rnd, decision="prep", t=T+.01, decisionSource="scan-clock")]
                    self.assertEqual(ready_order_ok(rows, rnd, ready, native(), 77), allowed)

    def test_native_boundary_and_receipts_without_wait(self):
        ready = start(3)
        for kind in ("prep", "prep recovery", WAIT):
            for us, ok in ((49999, True), (50000, True), (50001, False), (51000, False)):
                with self.subTest(kind=kind, delta_us=us):
                    row = dict(round=2, decision=kind, t=T-.750+us/1e6)
                    self.assertEqual(ready_order_ok([row, ready], 3, ready, native(), 77), ok)
            for corrupt in (None, True, "late", float("nan"), float("inf")):
                row = dict(round=2, decision=kind, t=corrupt)
                self.assertFalse(ready_order_ok([row, ready], 3, ready, native(), 77))

    def test_task_pairing_and_segment_boundaries(self):
        ready = start(3)
        prior = dict(round=2, decision=WAIT, t=T-1)
        good = [prior, ready]
        self.assertTrue(ready_order_ok(good, 3, ready, native(), 77))
        self.assertFalse(ready_order_ok([ready, prior], 3, ready, native(), 77))
        self.assertFalse(ready_order_ok(good, 3, ready, native(), 78))
        starts = native()
        starts[44] = [(T-2, dict(task_id=78, name="Battle.ReadyOnce"))]
        self.assertTrue(ready_order_ok(good, 3, ready, starts, 77))
        starts[44][0][1]["task_id"] = 77
        self.assertFalse(ready_order_ok(good, 3, ready, starts, 77))
        other = dict(round=2, decision=WAIT, t=T-.2)
        rows = [other, dict(decision="match attached"), ready, dict(decision="match end"), other]
        self.assertTrue(ready_order_ok(rows, 3, ready, native(), 77))
        self.assertTrue(ready_order_ok([ready], 3, ready, native(), 77))

    def test_full_round_drops_only_the_overlapping_receipt(self):
        # The shared native fixture begins ReadyOnce at +125 ms, and sends
        # ClickReady at +500 ms. Only change a previous round's timestamp.
        with patch.object(fixture, "_round", partial(audit._round, strict_timeline=True)):
            for ms, ok in ((-1000, True), (175, True), (176, False), (650, False)):
                with self.subTest(ms=ms):
                    prior = dict(round=2, decision=WAIT, t=T+ms/1000)
                    result = fixture.AuditTests().ready_061(preceding=[prior])
                    self.assertEqual(result["readyReceipt"], ok, result["flags"])
                    self.assertEqual(result["readyTask"], 77 if ok else None)
                    self.assertEqual("receiptOrder" in result["flags"], not ok)
                    self.assertEqual("readySequence" in result["flags"], not ok)


if __name__ == "__main__":
    unittest.main()
