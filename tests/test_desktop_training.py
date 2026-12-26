"""Read-only training screens. --frames also exercises the bundled --image entry point."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_training as training


def row(text, score=.98):
    return SimpleNamespace(score=score, text=text)


class Training(unittest.TestCase):
    def test_text_requires_one_confident_exact_match(self):
        match = lambda rows: training.marker(rows, "入门协议")
        self.assertTrue(match([row(" 入门 协议")]))
        for rows in [[], [row("入门协议", .91)], [row("入门协议开始")],
                     [row("标准模拟"), row("入门协议")]]:
            self.assertFalse(match(rows))

    def test_exit_takes_precedence_over_hud(self):
        image = np.ones((720, 1280, 3), dtype=np.uint8) * 55
        def ocr(roi, single):
            if roi[0] == 290:
                return [row("确认退出模拟？")]
            return [row("标准模拟")]
        self.assertEqual(training.inspect(image, ocr)["kind"], "exitPrompt")

    def test_read_only_even_if_round_is_known(self):
        for kind, phase in (("trainingMenu","menu"),("trainingHud","preparation"),
                            ("trainingGuide","squad"),("exitPrompt","exitPrompt"),
                            ("interrupted","interrupted")):
            result = training.for_client(dict(kind=kind, phase=phase, message="", round=1))
            self.assertEqual(result["guidance"]["phase"], phase)
            self.assertIs(result["ready"], False)
            self.assertIs(result["known"], False)
            self.assertNotEqual(result["mode"], "joint")

    def test_no_training_label_on_other_frames(self):
        for kind in ("unresolved", "black", "joint"):
            self.assertIsNone(training.for_client(dict(kind=kind)))


def check_frames():
    def read(name):
        image = ROOT / ".runtime/trial10" / (name+".png")
        assert image.is_file()
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(BUNDLE/"tools/desktop_probe.py"),
                              "--image", str(image)], cwd=BUNDLE, timeout=45, check=True,
                              capture_output=True, encoding="utf-8")
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        assert data.get("ok") is True and data["source"] == "image" and data["ready"] is False, data
        print(name, data["scene"], data.get("guidance", {}).get("phase"), data.get("modeId"),
              data.get("guidance", {}).get("cue"))
        return data

    for suffix, phase in [("confirm","menu"),("first","briefing"),("f19","selection"),("f29","squad"),
                          ("f36","preparation"),("f44","preparation"),("f45","exitPrompt"),("status","interrupted")]:
        data = read("training034-" + suffix)
        assert data["guidance"]["phase"] == phase and data["known"] is False, data
        assert data["mode"] == (None if phase=="exitPrompt" else "training"), data
    if (BUNDLE / "tools/desktop_lesson_follow.py").exists():
        for suffix,phase,funds,cost in [("r1b","refresh",9,1),("f44","upgrade",4,4)]:
            data=read("training034-"+suffix)
            guide=data["guidance"]
            assert guide.get("milestone")=="round2_"+phase and data["round"]==2, data
            assert guide.get("entry") is None and not data["ready"]
            assert f"资金 {funds}" in data["message"] and f"需 {cost} 点资金" in data["message"]
            if (BUNDLE/"tools/desktop_lesson_economy.py").exists():
                shop=guide["economy"]
                assert (shop["level"],shop["phase"],shop["funds"],shop["cost"])==(1,phase,funds,cost)
                assert [s["name"] for s in shop["slots"]]==(["维式重锤","艾丝黛尔","慕斯","角峰"]
                      if phase=="refresh" else ["坚守盾牌","雪猎",None,None])
    if (BUNDLE / "tools/desktop_tutorial.py").exists():
        for suffix, cue in [("f9","briefing_ready"),("f23","confirm_strategy"),("f28","select_wisadel"),
                            ("f31","squad_ready"),("f35","preview_bison"),("f38","review_purchase")]:
            data = read("training034-" + suffix)
            assert data["guidance"].get("cue") == cue and data["mode"]=="training", data
    data = read("joint034-rq")
    assert data["mode"]=="joint" and data["known"] and "skillfulShip" in data["static"], data
    assert "guidance" not in data, data
    data = read("joint034-mid3")
    assert data["mode"]=="joint" and "guidance" not in data, data


if __name__ == "__main__":
    if "--frames" in sys.argv:
        check_frames()
    else:
        unittest.main()
