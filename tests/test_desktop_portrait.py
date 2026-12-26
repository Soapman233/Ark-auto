"""Synthetic contrast and template guardrails. Real session checks use desktop_offline.py."""
import os
from pathlib import Path
import sys
import unittest
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_portrait as hud
import desktop_worker as desk


class PortraitTests(unittest.TestCase):
    def test_all_dimmed_commanders(self):
        import numpy as np
        from PIL import Image
        nodes = hud._pipeline()
        self.assertGreaterEqual(len(nodes[hud.ENTRY]["next"]), 54)
        for label in nodes[hud.ENTRY]["next"]:
            with self.subTest(label=label):
                frame = np.zeros((720, 1280, 3), dtype=np.uint8)
                with Image.open(hud.RESOURCE / "image" / nodes[label]["template"]) as image:
                    template = np.asarray(image.convert("RGB"))[:, :, ::-1]
                frame[206:262,1202:1258] = template * .38 + 72
                frame[254:262,1202:1258] = 30
                self.assertEqual(hud.dim_bonus(frame), label == hud.BONUS)

    def test_bad_capture(self):
        import numpy as np
        frame = np.full((720, 1280, 3), 102, dtype=np.uint8)
        self.assertFalse(hud.dim_bonus(frame))
        self.assertFalse(hud.dim_bonus(frame[:64]))
        self.assertFalse(hud.dim_bonus(np.random.default_rng(321).integers(0, 256, frame.shape, dtype=np.uint8)))


class DiagnosticsTests(unittest.TestCase):
    def test_purchases_and_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            r = desk.Report(Path(temp), {"style":"court", "session":"test", "clientVersion":"v0.3.1", "buildId":"test123"})
            for kind in ("no_core", "no_same_cost", "original_core", "item"):
                r.observe(dict(decision="prep", round=10, result={"submitted":True},
                               styleCheck=dict(style="court",kind=kind,unavailableCore=["佩佩"])))
            self.assertEqual(r.doc["actions"],4)
            self.assertEqual(r.doc["biases"],0)
            for text in ("无同价核心", "模型已选核心", "未见核心", "道具", "佩佩"):
                self.assertIn(text, r.doc["styleSummary"])
            r.observe(dict(decision="prep recovery",round=10,result=dict(reason="shop_preflight")))
            self.assertEqual(r.doc["recoveries"],1)
            self.assertEqual(r.doc["actions"],4)
            self.assertEqual(r.doc["buildId"],"test123")
            r.record_style(dict(style="xiexu",kind="sold_core",coreSold="复奏"))
            self.assertIn("复奏",r.doc["styleSummary"])
            self.assertNotIn("佩佩",r.doc["styleSummary"])

    def test_free_selection_needs_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            report = desk.Report(Path(temp), {"style":"court","session":"test"})
            receipt = dict(submitted=True, kind="chess",price=0,round=8,slot=2,id="unit")
            case = dict(decision="recruitment reward",round=8,decisionSource="style_reward",
                        preferredName="Mon3tr",preferredId="unit",command=dict(name="reward",slot=2))
            for wrong in ({"id":"wrong"},{"price":3},{"slot":0},{"kind":"item"},{"round":11},{"submitted":False}):
                report.observe(dict(case,result=dict(receipt={**receipt, **wrong})))
            self.assertEqual(report.doc["rewardBiases"],0)
            report.observe(dict(case,result=dict(receipt=receipt)))
            self.assertEqual(report.doc["rewardBiases"],1)
            self.assertEqual(report.doc["biases"],0)

if __name__ == "__main__":
    unittest.main()
