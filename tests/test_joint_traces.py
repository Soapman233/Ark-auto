"""Offline integrity and label separation tests for the one-match M06 corpus."""
import json
from pathlib import Path
import runpy
import unittest


ROOT = Path(__file__).resolve().parents[1]
mod = runpy.run_path(str(ROOT / "tools/joint-traces.py"))
KIT = mod["ARCHIVE"]["KIT"]
AVAILABLE = all((KIT / "logs/live/alpha-ark" / key / "decisions.jsonl").exists()
                for key in mod["ARCHIVE"]["ARCHIVE"])


def prep(second, left):
    return {"decision": "prep", "round": 10, "t": second, "timeLeftSec": left, "inferMs": 50,
            "state": {"self": {"board": [], "hand": [], "temp": [], "bonds": [], "shop": {}},
                      "config": {"bossRound": 14, "hiddenRound": 15}, "match": {}},
            "alphaArk": {"count": 3}, "command": {"name": "refresh"}}


class JointTraceTests(unittest.TestCase):
    def test_stop_and_reentry_are_hard_boundaries(self):
        rows = [prep(0, 45), {"decision": "stop", "error": "unknown"}, prep(15, 30), prep(19, 26)]
        _, y, _, _, stops = mod["collect"](rows)
        self.assertIsNone(y[0]["receiptGapMs"])
        self.assertIsNone(y[0]["nextDecisionGapMs"])
        self.assertEqual(y[1]["receiptGapMs"], 4000)
        self.assertEqual(stops[0]["reason"], "other")

    def test_end_receipt_after_battle_notice_keeps_only_the_countdown_label(self):
        rows = [prep(0, 14), {"decision": "starting battle"}, prep(5, 9)]
        rows[-1]["command"] = {"name": "ready"}
        _, y, *_ = mod["collect"](rows)
        self.assertIsNone(y[0]["receiptGapMs"])
        self.assertEqual(y[0]["nextDecisionGapMs"], 5000)
        self.assertTrue(y[0]["crossesReadyFloor"])
        self.assertIsNone(y[1]["nextDecisionGapMs"])

    def test_never_fill_missing_clock_or_unread_layers(self):
        row = prep(0, None)
        row["state"]["self"]["bonds"] = [{"bondId": "skillfulShip", "layers": 12, "layerReadFailed": True}]
        x, y, *_ = mod["collect"]([row, prep(4, 21), prep(5, 25)])
        self.assertIsNone(x[0]["before"]["bonds"][0]["layers"])
        self.assertIsNone(y[0]["nextDecisionGapMs"])
        self.assertIsNone(y[1]["nextDecisionGapMs"])

    @unittest.skipUnless(AVAILABLE, "requires closed M06 archive")
    def test_pinned_baseline(self):
        report, inputs, labels = mod["compile_match"]()
        self.assertEqual([x["seq"] for x in inputs], list(range(1, 106)))
        self.assertEqual([y["seq"] for y in labels], list(range(1, 106)))
        self.assertEqual(report["decisions"], {"prep": 96, "recruitment reward": 8, "card": 1})
        self.assertEqual(report["candidateCount"], 2918)
        self.assertEqual(report["timedPrep"], 54)
        self.assertEqual(report["fullBoard"], 68)
        self.assertEqual(report["court"]["prepSnapshots"]["Mon3tr"], {"board": 29, "hand": 0})
        self.assertEqual(report["court"]["sales"], [{"seq": 79, "round": 14, "name": "Mon3tr",
            "area": "board", "leftSec": 105.4, "free": 0}])
        self.assertEqual(report["nextDecisionGapMs"]["count"], 50)
        self.assertEqual([x["round"] for x, y in zip(inputs, labels) if y["crossesReadyFloor"]], [10, 14])
        for key, expected in {
            "prepInferMs": (96, 43.2, 198.5), "prepReceiptGapMs": (82, 4141.36, 13486.24),
            "prepStartScanMs": (9, 11823, 27361), "holdingsScanMs": (7, 9257, 13137),
        }.items():
            self.assertEqual(tuple(report[key][field] for field in ("count", "median", "p95")), expected)
        self.assertEqual(report["readyRounds"], [6, 7, 8, 10, 11])
        self.assertEqual(report["attached"], [5, 10, 11, 14, 15])
        self.assertEqual(len(report["stops"]), 6)
        self.assertIsNone(report["outcome"])
        self.assertEqual(report["clockOverrides"][0]["seconds"], 9.75)
        layout = next(x for x in report["layouts"] if x["round"] == 11)
        self.assertEqual((len(layout["steps"]), layout["totalMs"]), (10, 27898))
        for key in ("playerId", "uid", "ownerUid", "token", "t", "screenshot", "session", "error"):
            self.assertNotIn('"' + key + '":', json.dumps([report, inputs, labels]))
        for key in ("proposed", "issued", "inferMs", "candidateCount", "nextDecisionGapMs", "receiptGapMs"):
            self.assertNotIn('"' + key + '":', json.dumps(inputs))
        for x, y in zip(inputs, labels):
            for action in (y["proposed"], y["issued"]):
                for ref in ("piece", "item", "target"):
                    if ref in action:
                        area, i = action[ref]
                        self.assertIsNotNone(x["before"][area][i])


if __name__ == "__main__":
    unittest.main()
