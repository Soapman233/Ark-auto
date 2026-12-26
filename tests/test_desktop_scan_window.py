"""Replay scan durations only. No game process or capture service."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
sys.path.insert(1, str(ROOT / "tests"))
import desktop_joint as joint
from desktop_joint_audit import _scan_evidence
from desktop_resolution import JointClock
from test_desktop_joint import Client


class PcScanTests(unittest.TestCase):
    def client(self, rnd=10, seconds=40):
        live = Client(rnd, seconds)
        live.clock = JointClock(pc=True)
        return live

    def test_opening_boundary_mode_and_platform(self):
        for rnd, reserve in ((4, 30), (5, 31), (9, 31), (10, 46), (12, 46), (14, 60), (15, 60)):
            live = self.client(rnd)
            with patch.object(joint, "remaining_seconds", side_effect=[reserve, reserve+.01]):
                self.assertEqual(joint.check(live)["reserveSec"], reserve)
                self.assertIsNone(joint.check(live))
            live.seconds = 40
            live.clock = JointClock(pc=False)
            self.assertEqual(bool(joint.check(live)), rnd >= 14)
            live.clock = JointClock(pc=True)
            live.observed["config"]["modeId"] = live.state.mode_id = "mode_multi_normal"
            live.seconds = 25
            self.assertEqual(joint.check(live)["scanWindow"]["baseSec"], 18)

    def test_recheck_window_and_original_guards(self):
        for change in (lambda c: c.observed["self"].update(deployCount=7),
                       lambda c: c.observed["self"]["shop"].update(rewardPending=True),
                       lambda c: setattr(c.state, "clock_round", 9),
                       lambda c: setattr(c.state, "pending_action", {}),
                       lambda c: c.log(dict(decision="prep start", result=dict(prepMs=35200))),
                       lambda c: setattr(c.clock, "pc", False)):
            live = self.client()
            live.io_ledger()
            self.assertTrue(live.facts["readyBeforeScan"])
            change(live)
            with self.assertRaises(RuntimeError):
                live.io_budget_ready()
            self.assertNotIn("ready", live.trace)

    def test_skip_requires_same_round_receipt_and_replayable_estimate(self):
        live = self.client()
        live.log(dict(decision="prep start", result=dict(prepMs=22900)))
        live.log(dict(decision="holdings refresh", result=dict(scanMs=15430)))
        live.io_ledger()
        live.io_budget_ready()
        self.assertEqual(live.trace, ["ledger", "ready"])
        row = live.rows[-1]
        self.assertEqual(row["scanWindow"],dict(baseSec=34, samples=1, p90Sec=22.9, scanSec=34))
        self.assertTrue(_scan_evidence(live.rows, "pc", live.state.mode_id, True))
        self.assertFalse(_scan_evidence(live.rows, "adb", live.state.mode_id, True))
        self.assertFalse(_scan_evidence(live.rows[1:], "pc", live.state.mode_id, True))
        for key, wrong in (("reserveSec", 47), ("deployCap", 9), ("scanWindow", {}), ("start", False)):
            self.assertFalse(_scan_evidence([*live.rows[:-1], dict(row, **{key:wrong})],
                                            "pc", live.state.mode_id, True))
        live = self.client()
        live.io_ledger()
        live.receipt["startedRound"] = 9
        with self.assertRaisesRegex(RuntimeError, "回执"):
            live.io_budget_ready()
        self.assertFalse(live.rows)

    def test_dirty_scan_costs_are_separate(self):
        live = self.client(seconds=25.1)
        live.state.prep_round, live.state.dirty_areas = 10, ["board"]
        live.log(dict(decision="prep start", result=dict(prepMs=34870)))
        self.assertEqual(joint.check(live)["reserveSec"],25.2)
        live.seconds = 25.5
        self.assertIsNone(joint.check(live))
        live.log(dict(decision="holdings refresh",result=dict(scanMs=17870)))
        self.assertEqual(joint.check(live)["reserveSec"],29.87)


def replay():
    sys.path.append(str(ROOT / "tools"))
    from desktop_joint_latency import archives, analyze
    rows = []
    for label, sample in archives():
        if sample["device"] != "pc":
            continue
        modes = {r["state"]["config"]["modeId"] for r in sample["records"] if r["decision"]=="prep"}
        assert modes == {"mode_multi_abyss"}
        for record in analyze(sample["records"],sample["events"],"pc"):
            rnd = record["round"]
            for starting, measures in ((True,[record["scan"]["prepMs"]]), (False,record["rereadsMs"])):
                window = joint.scan_window(starting, rnd, True, next(iter(modes)), ())
                for ms in measures:
                    rows.append(dict(source=label, round=rnd, opening=starting, ms=ms,
                                     oldMs=18000 if starting else 12000, budgetMs=round(window["scanSec"]*1000)))
    assert sum(r["opening"] for r in rows)==9 and len(rows)==16
    assert all(r["ms"]<=r["budgetMs"] for r in rows)
    print(json.dumps(dict(offline=True, deviceInputs=0, calibrationOnly=True, independentMatches=0,
                          samples=len(rows), aboveOld=sum(r["ms"]>r["oldMs"] for r in rows),
                          aboveNew=sum(r["ms"]>r["budgetMs"] for r in rows), rows=rows),indent=2))


if __name__ == "__main__":
    if "--replay" in sys.argv:
        replay()
    else:
        unittest.main()
