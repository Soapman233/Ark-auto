"""Read-only 034 Maa log regression. --frames also runs the bundled CPU recognizers."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import desktop_weedy_trace as audit


@unittest.skipUnless((audit.RUNS / "joint034-live-01-d/live/alpha-ark/maa").exists(),
                     "private 034 joint archive unavailable")
class WeedyTrace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = audit.trace()
        cls.found = cls.report["incidents"]

    def test_no_ledger_or_cannon_shortcut(self):
        saved = self.report["prior"]
        self.assertEqual(saved["uid"], saved["ownerUid"])
        self.assertEqual(saved["reward"]["id"], audit.NORMAL)
        self.assertEqual(len(saved["actionIds"]), 5)
        self.assertIn("board", saved["dirtyAreas"])
        self.assertFalse(saved["reusable"])
        data = self.report["catalogue"]
        self.assertEqual(data["tokenOwners"], [audit.NORMAL, audit.GOLD])
        self.assertFalse(data["tokenDistinguishesRank"])
        self.assertEqual(data["variants"][audit.NORMAL], dict(level=1, gold=False, hp=[1663, 1803]))
        self.assertEqual(data["variants"][audit.GOLD], dict(level=60, gold=True, hp=[1975, 2115, 2255]))

    def test_same_selection_with_non_level_evidence_only(self):
        self.assertEqual([r["round"] for r in self.found], [8, 9, 10, 10])
        self.assertEqual([r["recognitionIntervalMs"] for r in self.found], [678, 696, 676, 719])
        self.assertEqual([r["attachToCalibrationMs"] for r in self.found], [17877, 17965, None, 21460])
        self.assertEqual(self.report["completedCalibrations"], 3)
        self.assertEqual(self.report["appliedCalibrations"], 0)
        for row in self.found:
            self.assertEqual(row["name"]["text"], "温蒂")
            self.assertEqual(row["level"], dict(box=[110, 216, 50, 32], score=.926242, text="10"))
            self.assertIsNone(row["identity"]["id"])
            self.assertEqual(row["imageStatus"], ["not_captured", "not_captured"])
            self.assertEqual(row["hp"], 1663)
            self.assertEqual(row["catalogueMatches"], [audit.NORMAL])
            ocr = row["raw_detail"][0]["detail"][1]["detail"]
            self.assertFalse(ocr["filtered"])
            self.assertIsNone(ocr["best"])
        self.assertEqual(self.report["pairedFrameCount"], 0)
        self.assertFalse(self.report["originalRankProofReproduced"])
        self.assertFalse(self.report["runtimeAcceptance"])

    def test_full_text_must_be_unambiguous(self):
        for diff in (dict(text="生命1662/1663"), dict(text="生命16G3/16G3"), dict(text="1663/1663"),
                     dict(text="生命１６６３/１６６３"), dict(score=.979), dict(box=[315, 330, 120, 15])):
            raw = deepcopy(self.found[0]["raw_detail"])
            raw[0]["detail"][1]["detail"]["all"][0].update(diff)
            self.assertIsNone(audit.observed_hp(raw), diff)
        raw = deepcopy(self.found[0]["raw_detail"])
        rows = raw[0]["detail"][1]["detail"]["all"]
        rows.append(rows[0])
        self.assertIsNone(audit.observed_hp(raw))

    def test_native_negative_controls(self):
        controls = self.report["otherTileControls"]
        self.assertEqual(len(controls), 23)
        self.assertEqual(sum(c["matchesKnownCard"] is True for c in controls), 15)
        self.assertFalse(any(c["matchesKnownCard"] is False for c in controls))
        self.assertEqual([r["rawText"] for r in controls if r["hp"] is None],
                         [["命", "1251/1251"], ["生命34Q4/3404"]] * 4)

    def test_reject_unrelated_recognition_and_missing_receipt(self):
        original = audit.events
        row = self.found[0]
        for label in ("parent", "hud", "action"):
            def broken(*args):
                for e in original(*args):
                    if label == "parent" and e.line == row["lines"]["panel"]:
                        e.data["parent_task_id"] += 1
                    if (label == "hud" and e.kind == "recognition" and e.name == "Screen.Funds"
                            and e.data["task_parent"]["id"] == row["recognitionIds"][1]):
                        e.data["reco_details"]["detail"]["best"]["text"] = "0"
                        e.data["reco_details"]["detail"]["filtered"][0]["text"] = "0"
                    if label == "action" and e.kind == "action" and e.data["action_id"] == row["actionIds"][1]:
                        e.data["success"] = False
                    yield e

            with self.subTest(label), patch.object(audit, "events", broken), self.assertRaises(ValueError):
                list(audit.scans("d"))


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        sys.argv = sys.argv[:1]
        replay = audit.frames()
        checks = unittest.TestCase()
        checks.assertFalse(replay["validatedStage"])
        checks.assertEqual(replay["pairedFrameCount"], 0)
        checks.assertEqual([b["pickViewEligible"] for b in replay["fieldPictures"]], [False, False, True, True])
        checks.assertFalse(any(b["coldScanResolved"] for b in replay["fieldPictures"]))
        checks.assertEqual([b["strictHp"] for b in replay["separateOtherOperators"]], [None, None, 2493])
        print("4 field candidates, 3 unrelated native OCR controls, no paired Weedy detail pixels")
    unittest.main()
