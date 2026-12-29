"""Offline joint candidate and pending command checks. No device imports."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = BUNDLE / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(Path(__file__).resolve().parent), str(BUNDLE/"tools"), str(KIT)]
from test_desktop_joint_audit import Session, MULTI
from desktop_joint_audit import _candidate_evidence


DICE = "chess_item_5_06_e_a"


def marked(row):
    own = row["state"]["self"]
    own["board"][0]["id"] = "chess_char_1_06_a"
    own.update(hand=[None]*10, temp=[dict(kind="item", uid=24, id=DICE)] + [None]*4)
    guarded = dict(reason="commandChoice", original=dict(kind="equip", item=24, target=2),
                   originalIndex=2, selectedIndex=0, itemId=DICE, itemUid=24,
                   originalProbability=.55, blocked=1)
    ready = row.get("decisionSource") == "clock"
    row["alphaArk"] = dict(ok=True, count=3, value=3.7, probability=.3,
                           action=dict(kind="end" if ready else "refresh"), candidateGuard=guarded)
    if ready:
        row.update(proposedCommand=dict(name="end"), proposedActionId=0, proposedAction="end")
    else:
        row.update(actionId=1)
    return row


class ResolutionAuditTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.session = Session(directory.name, scan=False)
        self.session.req["clientVersion"] = self.session.status["clientVersion"] = "0.4.2"
        self.session.status["candidateChanges"] = 0

    def test_count_matches_executed_and_time_overridden_predictions(self):
        s = self.session
        marked(s.rows[2])
        marked(s.rows[-2])
        s.status["candidateChanges"] = 2
        report = s.run()
        self.assertTrue(report["accepted"], report)
        self.assertEqual(report["candidateChanges"], 2)
        self.assertEqual([r["round"] for r in report["rounds"] if r["candidateChanges"]], [1, 14])
        for wrong in (True, 1, 2.0, "2", None):
            s.status["candidateChanges"] = wrong
            self.assertIn("candidateCount", s.run()["flags"])
        s.status.pop("candidateChanges")
        self.assertIn("candidateCount", s.run()["flags"])

    def test_zero_is_explicit_only_for_new_joint_versions(self):
        s = self.session
        self.assertTrue(s.run()["accepted"])
        s.status.pop("candidateChanges")
        self.assertIn("candidateCount", s.run()["flags"])
        s.req["clientVersion"] = s.status["clientVersion"] = "0.4.1"
        self.assertTrue(s.run()["accepted"])

    def test_evidence_uses_same_row_snapshot_and_original_distribution(self):
        s = self.session
        s.status["candidateChanges"] = 1
        valid = marked(s.rows[2])
        self.assertTrue(_candidate_evidence(valid))
        for change in (
            lambda r: r["alphaArk"].update(ok=False),
            lambda r: r["alphaArk"].update(candidateGuard=None),
            lambda r: r["alphaArk"]["candidateGuard"].update(blocked=2),
            lambda r: r["alphaArk"]["candidateGuard"].update(selectedIndex=2),
            lambda r: r["alphaArk"]["candidateGuard"].update(originalProbability=.75),
            lambda r: r["alphaArk"]["candidateGuard"]["original"].update(target=7),
            lambda r: r["alphaArk"].update(action=dict(kind="equip", item=24, target=2)),
            lambda r: r["state"]["self"]["temp"][0].update(id="chess_item_4_01_e_a"),
            lambda r: r["state"]["self"]["temp"].__setitem__(1, dict(kind="item", id=DICE, uid=24)),
            lambda r: r["state"]["self"].update(board=[]),
            lambda r: r.update(actionId=0),
            lambda r: r.update(command=dict(name="end")),
        ):
            row = deepcopy(valid)
            change(row)
            s.rows[2] = row
            report = s.run()
            self.assertIn("candidateGuard", report["rounds"][0]["flags"])
            self.assertFalse(report["accepted"])

    def test_pre_override_command_cannot_be_forged(self):
        row = marked(self.session.rows[-2])
        self.assertTrue(_candidate_evidence(row))
        for change in (dict(proposedActionId=False), dict(proposedActionId=0.0),
                       dict(proposedActionId=None), dict(proposedAction="move")):
            with self.subTest(change=change):
                self.assertFalse(_candidate_evidence(dict(row, **change)))
        row.update(proposedCommand=dict(name="equip", itemUid=24, targetUid=2))
        self.assertFalse(_candidate_evidence(row))
        row.update(proposedCommand=dict(name="end"), proposedActionId=1)
        self.assertFalse(_candidate_evidence(row))
        row.update(proposedActionId=0, decisionSource="scan-clock")
        self.assertFalse(_candidate_evidence(row))

    def test_misplaced_guard_and_unsupported_original_without_a_marker(self):
        s = self.session
        row = marked(s.rows[2])
        row["alphaArk"]["action"] = row["alphaArk"].pop("candidateGuard")["original"]
        self.assertIn("candidateGuard", s.run()["rounds"][0]["flags"])
        del row["alphaArk"]
        row["candidateGuard"] = {}
        self.assertIn("candidateGuard", s.run()["flags"])
        row.pop("candidateGuard")
        s.rows[1]["alphaArk"] = dict(candidateGuard={})
        self.assertIn("candidateGuard", s.run()["flags"])

    def test_unresolved_commands_block_preparation_and_ready_in_the_same_round(self):
        s = self.session
        for row in (s.rows[2], s.rows[4], s.rows[-2]):
            own = row["state"]["self"]
            for key, value in (("commandDrafts", [{"id":"choice"}]), ("commandDraft", {"cards":["a","b"]})):
                own[key] = value
                r = s.run()
                self.assertIn("commandDraft", r["rounds"][row["round"]-1]["flags"])
                self.assertFalse(r["accepted"])
                own[key] = [] if key == "commandDrafts" else None
        self.assertTrue(s.run()["accepted"])

    def test_scan_only_ready_uses_latest_explicit_same_round_evidence(self):
        s = self.session
        s.rows[6].pop("state")
        s.rows[6].update(decisionSource="scan-clock")
        view = dict(config=dict(modeId=MULTI), match=dict(round=2), self=dict(commandDrafts=[dict(id="a")]))
        s.rows.insert(5, dict(t=s.rows[5]["t"]-1, round=2, mode="auto", decision="holdings refresh", state=view))
        self.assertIn("commandDraft", s.run()["rounds"][1]["flags"])
        view["match"]["round"] = 1
        self.assertTrue(s.run()["accepted"])
        view["match"]["round"] = 2
        view["config"]["modeId"] = "mode_multi_funny"
        self.assertTrue(s.run()["accepted"])
        view["config"]["modeId"] = MULTI
        s.rows[6]["state"] = deepcopy(view)
        s.rows[6]["state"]["self"]["commandDrafts"] = []
        self.assertTrue(s.run()["accepted"])

    def test_real_sidecar_record_survives_native_clock_override(self):
        from test_desktop_candidates import ARCHIVE, _reference, _cases, _stop
        if not ARCHIVE.is_file():
            self.skipTest("PC R14 archive unavailable")
        from desktop_candidates import DesktopSidecar
        from harness.catalog import NEWSIM_VERSION
        from harness.config import settings
        from harness.decision import checkpoint_backend
        from test_desktop_economy import Replay

        _, original, options = _reference()
        view = _cases(original["state"])["dice"]
        backend = checkpoint_backend(KIT / "models/alpha-ark/econ-v0.3.0")
        sidecar = DesktopSidecar(str(settings("paths").newsim_engine),
                                 version=NEWSIM_VERSION, **backend.engine_options)
        try:
            result = backend.policy.predict(sidecar, view, "econ", **options)
        finally:
            _stop(sidecar)
            backend.close()
        live = Replay(view, original["timeLeftSec"], result, "act3autochess_h07_03")
        self.assertEqual(live.select(), "ready")
        self.assertEqual(live.row["proposedCommand"], dict(name="end"))
        self.assertTrue(_candidate_evidence(live.row))
        # Only the audit fixture supplies a mock ready receipt, never the archive.
        s = self.session
        for row in s.rows:
            if "state" in row:
                row["state"]["match"]["stageId"] = view["match"]["stageId"]
        s.rows[-2].update(live.row)
        s.status["candidateChanges"] = 1
        report = s.run()
        self.assertTrue(report["accepted"], report)
        self.assertEqual(report["candidateChanges"], 1)


if __name__ == "__main__":
    unittest.main()
