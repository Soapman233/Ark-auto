"""Run with --frames for the 113 real archived images and Maa OCR."""
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import json
import os
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_guide as guide


def row(text, x=400, score=.99):
    return SimpleNamespace(text=text, score=score, box=[x, 26, 20, 23])


class GuideTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        self.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.image[26:39, 94:218] = (100, 130, 20)
        self.panel(45)

    def panel(self, y):
        self.image[y + 92:y + 122, 115:155] = (164, 186, 212)
        self.image[y + 142:y + 159, 58:100] = (111, 90, 43)
        self.image[y + 9, 215:958] = (114, 114, 114)

    def test_evidence_before_ocr(self):
        ocr = Mock(side_effect=AssertionError("No OCR on missing panel or badge"))
        self.assertIsNone(guide.classify(self.image[1:], ocr))
        self.assertIsNone(guide.classify(self.image.astype("float32"), ocr))
        for crop in ((slice(25, 43), slice(136, 217)), (slice(25, 43), slice(94, 128)),
                     (slice(137, 167), slice(115, 155)), (slice(187, 204), slice(58, 100)),
                     (slice(49, 63), slice(215, 958))):
            other = self.image.copy()
            other[crop] = 0
            self.assertIsNone(guide.classify(other, ocr))
        other = self.image.copy()
        other[26:39, 94:218] = (10, 155, 221)
        self.assertIsNone(guide.classify(other, ocr))
        self.panel(484)
        self.assertIsNone(guide.classify(self.image, ocr))

    def test_split_title_and_no_ocr_leak(self):
        ocr = Mock(side_effect=[[row("/3 确定自选编队", 577), row("3", 554)],
                                [row("博士，每一个阶级中编入两位干员"), row("隐私昵称123")]])
        result = guide.classify(self.image, ocr)
        self.assertEqual(result, dict(phase="squad", guide="squad", message="入门协议引导 · 自选编队"))

    def test_conflicting_title_or_words(self):
        for heading, words in ((row("2/3 选择策略"), row("模拟的最终目标")),
                               (row("1/3 确认本局信息", score=.88), row("卫戍协议模拟训练")),
                               (row("1/3 确认本局信息"), row("卫戍协议模拟训练", score=.89)),
                               (row("3/3 确定自选编队"), row("自选编队"))):
            self.assertIsNone(guide.classify(self.image, Mock(side_effect=[[heading], [words]])))

    def test_preparation_needs_both_headers(self):
        for header, mode in (("回合2 休息一下", "标准模拟"), ("回合5 休息一下", "入门协议"),
                             ("回合1 开始作战", "入门协议"), ("回合14 休息一下", "入门协议")):
            self.assertIsNone(guide.classify(self.image, Mock(side_effect=[[row(header)], [row(mode)]])))
        actual = guide.classify(self.image, Mock(side_effect=[
            [row("回合2 休息一下")], [row("入门协议")], [row("调度中心可以刷新调度中心")]]))
        self.assertEqual((actual["phase"], actual["guide"], actual["round"]), ("preparation", "refresh", 2))


def check_frames():
    sys.path.append(str(ROOT / "tools"))
    import desktop_training_replay as replay
    os.environ["PATH"] = str(replay.KIT / "runtime") + os.pathsep + os.environ["PATH"]
    sys.path.insert(0, str(replay.KIT))
    os.chdir(replay.KIT)

    # Evaluate this module directly. No prior mode check or multi-frame memory
    # may hide an incorrect acceptance of a standard joint screenshot.
    def inspect(image, ocr):
        label = guide.classify(image, ocr)
        return label or {"phase": None}

    with patch.object(replay, "inspect", inspect), patch.object(replay, "for_client", return_value=None):
        rows = replay.replay()
    assert len(rows) == len({r["frame"] for r in rows}) == 113
    expected = {"training034-first": "briefing", "training034-r1b": "preparation"}
    for phase, span in (("briefing", range(1, 19)), ("selection", range(19, 24)),
                        ("squad", range(24, 32)), ("preparation", [*range(32, 43), 44])):
        expected.update({"training034-f" + str(n): phase for n in span})
    for r in rows:
        assert r["phase"] == expected.get(r["frame"]), r
    found = [r for r in rows if r["phase"] is not None]
    assert len(found) == len(expected)
    phases = Counter(r["phase"] for r in found)
    latencies = sorted(r["ms"] for r in found)
    stats = dict(live=False, deviceInputs=0, frames=len(rows), guides=len(found), phases=phases,
                 rejected=len(rows) - len(found), wrongPhase=0, falsePositive=0,
                 positiveMedianMs=latencies[len(latencies) // 2], positiveP95Ms=latencies[int(.95 * len(latencies))])
    folder = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment038"))/"guide"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "replay.json").write_text(json.dumps({**stats, "rows": rows}, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf8")
    print(json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        check_frames()
    else:
        unittest.main()
