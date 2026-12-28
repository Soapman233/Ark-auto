"""Synthetic native trajectories. No game resources, inputs or logs required."""
from datetime import timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_desktop_move_parent import EPOCH, audit_window, deployment, move


def direct(left=18.4, before=17.9, reserve=16.5, *, empty=False, after=18):
    row, events = deployment(before=before, after=after)
    row.update(timeLeftSec=left, reserveSec=reserve)
    if not empty:
        row["state"]["self"].update(board=[dict(kind="chess", uid=3, row=1, col=1)], deployCount=1)
        row["moveProof"].update(count=1, observedAfterCount=2)
    return row, events


class MoveDeadlineTests(unittest.TestCase):
    def check(self, row, events, expected, *, strict=True):
        caps = {2: EPOCH+90}
        errors, counts = audit_window(row, events, require_source=True, strict_dispatch=strict,
                                      deadline_caps=caps)
        self.assertEqual(caps[2], EPOCH+90)
        if expected is None:
            self.assertEqual(errors, {1: {"moveNative"}})
            self.assertFalse(counts)
            self.assertNotIn(1, caps)
        else:
            self.assertEqual((errors, counts), ({}, {1: 1}))
            self.assertAlmostEqual(caps[1], EPOCH+expected, places=5)

    def test_dispatch_only_tightens_existing_bounds(self):
        row, events = direct()
        self.check(row, events, 34.51, strict=False)
        self.check(row, events, 34.4)
        self.check(*direct(left=25), 34.51)
        self.check(*direct(after=16), 33.51)

    def test_early_send_and_impossible_remaining_budget_keep_legacy_result(self):
        for issue in ("send", "time", "quote"):
            row, events = direct()
            if issue == "send":
                events[0] = (events[0][0]-5, events[0][1])
            elif issue == "time":
                row["timeLeftSec"] = 18
            else:
                row["reserveSec"] = 1
            with self.subTest(issue=issue):
                self.check(row, events, 34.51, strict=False)
                self.check(row, events, None)

    def test_adaptive_higher_reserve_and_empty_board(self):
        self.check(*direct(reserve=17.5), 34.4)
        self.check(*direct(left=6, before=5.2, empty=True), 21.81)
        self.check(*direct(left=5.1, before=5, empty=True), None)

    def test_rounding_does_not_charge_unproven_trailing_callback_time(self):
        self.check(*direct(left=18.2, before=17.906), 34.2)
        self.check(*direct(left=18.2, before=17.91), None)

    def test_two_read_gap_and_first_read_review_budget(self):
        row, _ = direct()
        p = row["moveProof"]
        p.update(sourceCheck="reviewed", sourceReview=dict(first=dict(seconds=19), gapMs=100))
        self.assertEqual(move._dispatch_cap(row, p, "adb", 16, 16.3), 34.4)
        p["sourceReview"]["gapMs"] = 250
        with self.assertRaises(ValueError):
            move._dispatch_cap(row, p, "adb", 16, 16.3)
        p.update(beforeSec=17.1, sourceReview=dict(first=dict(seconds=18), gapMs=100))
        row["timeLeftSec"] = 17.9
        with self.assertRaises(ValueError):
            move._dispatch_cap(row, p, "adb", 16, 16.3)

    def test_reviewed_hud_budget_and_elapsed_gap_only_in_strict_dispatch(self):
        ident = "chess_char_4_01_a"
        for first, second, before, gap, valid in (
                (18, 17, 16.8, 150, True), (17, 17, 16.8, 150, False),
                (19, 19, 18.8, 150, True), (19, 19, 18.9, 150, False),
                (19, 19, 18.85, 150.50, True), (19, 19, 18.85, 150.52, False),
                (18, 17, 16.5, 150, False)):
            row, events = direct(left=20, before=before, after=second-1)
            row["state"]["self"]["hand"][0]["id"] = ident
            p = row["moveProof"]
            def sample(seconds, marker):
                hint = dict(id=ident, screenSlot=0, tier=4, gold=False, confidence=.7,
                            shiftedConfidence=.9, frameHash=marker*64, slotHash=marker*64)
                return dict(round=1, modeId=p["modeId"], uid=2, stage="stage", row=2, col=3,
                            count=1, seconds=seconds, tile="empty", hint=hint)
            p.update(id=ident, targetId=ident, beforeHudSec=second, preflightMs=230,
                     sourceCheck="reviewed", sourceReview=dict(first=sample(first,"a"),
                     second=sample(second,"b"), gapMs=gap))
            rows = [dict(t=EPOCH, decision="prep start", round=1), row]
            for strict in (False, True):
                with (self.subTest(first=first, second=second, gap=gap, before=before, strict=strict),
                      patch.object(move, "_native", return_value=events),
                      patch.object(move, "_slots", return_value=[[730,610]]),
                      patch.object(move, "_names", return_value={("chess",ident):"test"}),
                      patch.object(move, "_points", return_value={"drag": {(2,3):[800,420]}})):
                    caps = {}
                    errors, counts = move.move_audit(rows, ".", 17, timezone.utc, "adb", require_source=True,
                                                     strict_dispatch=strict, deadline_caps=caps)
                    if strict and not valid:
                        self.assertEqual((errors, dict(counts), caps), ({1:{"moveNative"}}, {}, {}))
                    else:
                        self.assertEqual((errors, counts), ({}, {1:1}))
                        self.assertIn(1, caps)

    def test_reviewed_first_hud_must_strictly_exceed_adaptive_start_limit(self):
        row, _ = direct(left=20, before=17.4, reserve=16.75)
        p = row["moveProof"]
        p.update(sourceCheck="reviewed", sourceReview=dict(first=dict(seconds=18), gapMs=150))
        with self.assertRaises(ValueError):
            move._dispatch_cap(row, p, "adb", 16, 16.3)
        row["reserveSec"] = 16.7
        self.assertEqual(move._dispatch_cap(row, p, "adb", 16, 16.3), 36)

    def test_pc_quote_floor_uses_pc_clock(self):
        row, _ = direct()
        with self.assertRaises(ValueError):
            move._dispatch_cap(row, row["moveProof"], "pc", 16, 16.3)
        row["reserveSec"] = 17.2
        self.assertEqual(move._dispatch_cap(row, row["moveProof"], "pc", 16, 16.3), 34.4)

    def test_no_credit_for_missing_or_nonfinite_dispatch_budget(self):
        for bad in (None, True, 0, -1, "18.4", float("nan"), float("inf")):
            with self.subTest(left=bad):
                self.check(*direct(left=bad), None)


if __name__ == "__main__":
    unittest.main()
