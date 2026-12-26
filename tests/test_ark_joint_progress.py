"""Scheduling a game or interacting with a client is never part of this report."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import sys
import json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from ark_joint_progress import series, assess


def match(n, **extras):
    result = dict(source="desktop", session=str(n), build="fresh", device="pc",modeId="mode_multi_normal",
                  version="v0.5.7", startedAt=f"2026-12-2{n}T08:00", endedAt=f"2026-12-2{n}T09:00",
                  controlled=True, accepted=True, continuous=True, settlement="completed",
                  firstRound=1,lastRound=14,acceptedRounds=14,readyReceipts=14,
                  rounds=[dict(readyTask=i+1,readyReceipt=True,marginSec=10) for i in range(14)])
    return dict(result, **extras)


class JointProgress(unittest.TestCase):
    def test_counts_series_separately_from_wins(self):
        report=series([match(1),match(2,settlement="defeat"),match(3)])
        self.assertEqual(report["current"],3)
        self.assertEqual(report["verifiedWins"],2)
        self.assertTrue(report["reviewCandidate"])

    def test_breaks_not_hidden(self):
        for change in [dict(build="other"),dict(device="adb"),dict(duplicate=True),dict(modeId="mode_multi_abyss"),
                       dict(operatorAssisted=True),dict(source="replay"),dict(midMatch=True),dict(accepted=False),
                       dict(startedAt=match(1)["startedAt"]),dict(session="1"),dict(readyReceipts=13)]:
            with self.subTest(change=change):
                self.assertFalse(series([match(1),match(2,**change),match(3)])["reviewCandidate"])

    def test_no_cherry_picking_and_no_unverified_tasks(self):
        rows=[match(i) for i in range(1,5)]
        rows[-1]["rounds"][9]["readyTask"]=None
        self.assertEqual(series(rows)["current"],0)
        self.assertEqual(series(rows)["longest"],3)
        self.assertFalse(series(rows)["reviewCandidate"])

    def test_read_only_and_separate_solo(self):
        with TemporaryDirectory() as d:
            p=Path(d)
            self.assertEqual(assess(p,"v0.5.7")["current"],0)
            name="20261226-151010-abc123"
            (p/name).mkdir()
            self.assertEqual(assess(p,"v0.5.7")["unreadable"],[name])
            (p/name/"request.json").write_text(json.dumps({"mode":"solo"}))
            self.assertEqual(assess(p,"v0.5.7")["unreadable"],[])
            self.assertEqual(len(list(p.rglob("*"))),2)


if __name__=="__main__":
    unittest.main()
