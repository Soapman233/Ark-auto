"""Check recorded facing guards, including receipts for unrelated original moves."""
from copy import deepcopy
from pathlib import Path
import os
import sys
import unittest
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT))/"tools"), str(ROOT/"tests")]
from test_desktop_facing import Replay, prep
from desktop_worker import Report
from desktop_joint_audit import _facing_evidence


class FacingEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.live = Replay(6)
        self.scan = dict(round=6, decision="prep start", result=self.live.scan())
        self.row = deepcopy(prep(6)[-1])
        self.live.calibrate(self.row["state"])

    def layout(self, change):
        old = self.row["result"]
        board = deepcopy(old["layout"]["board"])
        if change:
            next(p for p in board if p["uid"] == 8)["dir"] = "RIGHT"
        result = self.live.layout(dict(board=board))
        if not change:
            result["layout"]["actions"] = old["layout"]["actions"]
        result["ready"] = old["ready"]
        self.row["result"] = result
        return result

    def test_unknown_direction_retained_other_steps_allowed(self):
        result = self.layout(False)
        self.assertTrue(_facing_evidence([self.scan,self.row]))
        result["layout"]["actions"][0]["receipt"].update(row=12,col=5)
        self.assertFalse(_facing_evidence([self.scan,self.row]))

    def test_skipped_layout_must_not_include_board_actions_or_roster(self):
        result = self.layout(True)
        self.assertTrue(_facing_evidence([self.scan,self.row]))
        self.assertFalse(_facing_evidence([self.row]))
        for change in (lambda x: x["layout"].update(board=[]),
                       lambda x: x["layout"].update(actions=[{}]),
                       lambda x: x.update(rosterUids=[8]),
                       lambda x: x["layoutTiming"].update(selectedSteps=1),
                       lambda x: x["facingGuard"].update(pending=[])):
            bad = deepcopy(result)
            change(bad)
            self.assertFalse(_facing_evidence([self.scan,dict(self.row,result=bad)]))
        with TemporaryDirectory() as d:
            report = Report(Path(d), dict(session="fixture",mode="joint"))
            report.observe(self.scan)
            report.observe(self.row)
            self.assertEqual(report.doc["facingConflicts"],1)
            self.assertEqual(report.doc["facingBlocked"],1)
            self.assertEqual(report.doc.get("earlyReady",0),0)

    def test_direct_guard_needs_real_conflict_on_uid_or_destination(self):
        pending = self.scan["result"]["facingReview"]["pending"]
        self.row.update(decisionSource="facing-guard", facingGuard=dict(pending=pending,blocked="move"),
                        command=dict(name="ready"), proposedCommand=dict(name="move",uid=8),
                        result=self.row["result"]["ready"])
        self.assertTrue(_facing_evidence([self.scan,self.row]))
        self.row["proposedCommand"].update(uid=9)
        self.assertFalse(_facing_evidence([self.scan,self.row]))
        self.row["proposedCommand"].update(to=dict(row=12,col=5))
        self.assertTrue(_facing_evidence([self.scan,self.row]))
        self.row["decisionSource"]="clock"
        self.assertFalse(_facing_evidence([self.scan,self.row]))


if __name__=="__main__":
    unittest.main()
