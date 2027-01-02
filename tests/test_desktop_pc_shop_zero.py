"""Synthetic tier-I PC price guard tests. No game, archived image or OCR runtime."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_pc_shop_zero as zero


class Image:
    shape = (720, 1280, 3)
    dtype = NS(name="uint8")

    def __init__(self):
        self.pixels = {}
        for x, y in ((478, 540), (478, 563), (464, 552), (492, 552)):
            self.pixels[y, x] = (28, 110, 158)
        for x in (450, 505):
            self.pixels[580, x] = (202, 100, 192)
        self.fill(468, 595, 20, 7, (236, 110, 222))
        self.fill(476, 595, 4, 7, (24, 14, 19))
        # The blue badge is an outlined zero with a dark counter.
        for x, y, w, h in ((475, 546, 6, 2), (475, 556, 6, 2),
                           (473, 548, 2, 8), (481, 548, 2, 8)):
            self.fill(x, y, w, h, (185, 212, 130))
        for x in (475, 480):
            self.fill(x, 549, 1, 6, (28, 35, 12))

    def fill(self, x, y, w, h, color):
        for row in range(y, y+h):
            for col in range(x, x+w):
                self.pixels[row, col] = color

    def __getitem__(self, key):
        y, x = key
        if isinstance(y, slice):
            return NS(tolist=lambda: [[self[j, i] for i in range(x.start, x.stop)]
                                      for j in range(y.start, y.stop)])
        return self.pixels.get((y, x), (4, 7, 2))


def reading(name, box, *, score=.99, text="0"):
    raw = NS(text=text, box=list(box), score=score)
    return NS(name=name, hit=True, algorithm="OCR", best_result=deepcopy(raw),
              all_results=[raw], filtered_results=[deepcopy(raw)])


class Frame:
    def __init__(self):
        self.image = Image()
        self.nodes = {}
        self.results = {}
        for name, box in zero._BOXES:
            settings = dict(model="digits", only_rec=True, roi=list(box), roi_offset=[0]*4,
                            threshold=.3, expected=["^[0-9]+$"], replace=[], color_filter="")
            self.nodes[name] = dict(enabled=True, inverse=False,
                                    recognition=dict(type="OCR", param=settings))
            self.results[name] = reading(name, box, score=.53)

    def node(self, name):
        return self.results[name]

    def data(self, name):
        return self.nodes[name]


def normalized(**kw):
    return reading(zero._WIDE, [0, 0, 36, 36], **kw)


class PriceTests(unittest.TestCase):
    def test_independent_crops_are_mandatory_and_input_is_read_only(self):
        frame = Frame()
        original = deepcopy(frame.image.pixels)
        with patch.object(zero, "_recognize", side_effect=[normalized(), normalized(score=.95)]) as infer:
            self.assertIs(zero.free_price(frame), True)
            self.assertEqual(infer.call_count, 2)
            self.assertEqual(len({c.args[2:] for c in infer.call_args_list}), 2)
            self.assertTrue(all(c.args[0] is frame for c in infer.call_args_list))
        self.assertEqual(original, frame.image.pixels)

    def test_paid_conflict_on_either_native_price(self):
        for name, box in zero._BOXES:
            for text in ("1", "4", "8", "10", "00", "", "O", " 0", "０"):
                with self.subTest(key=name, text=text):
                    frame = Frame()
                    frame.results[name] = reading(name, box, score=.3, text=text)
                    with patch.object(zero, "_recognize", return_value=normalized()) as infer:
                        self.assertIs(zero.free_price(frame), False)
                        infer.assert_not_called()

    def test_no_vote_or_retry_on_weak_normalized_or_unknown_result(self):
        for bad in (None, normalized(score=.94999), normalized(score=float("nan")),
                    normalized(score=1.1), normalized(score=True), normalized(text="6"),
                    normalized(text="8"), RuntimeError("failed recognition")):
            for order in ((bad, normalized()), (normalized(), bad)):
                with self.subTest(bad=bad), patch.object(zero, "_recognize", side_effect=order) as infer:
                    self.assertIs(zero.free_price(Frame()), False)
                    self.assertLessEqual(infer.call_count, 2)

    def test_missing_duplicate_wrong_crop_and_disagreement_are_rejected(self):
        for mutate in (lambda r: r.all_results.clear(),
                       lambda r: r.filtered_results.append(r.filtered_results[0]),
                       lambda r: setattr(r, "hit", False),
                       lambda r: setattr(r, "algorithm", "ColorMatch"),
                       lambda r: setattr(r, "name", zero._TIGHT),
                       lambda r: setattr(r.best_result, "text", "1"),
                       lambda r: setattr(r.all_results[0], "score", .25),
                       lambda r: setattr(r.filtered_results[0], "box", [1, 2, 3, 4])):
            bad = normalized()
            mutate(bad)
            with patch.object(zero, "_recognize", return_value=bad):
                self.assertIs(zero.free_price(Frame()), False)

    def test_occluded_zero_paid_strokes_flash_and_wrong_badge_do_not_reach_ocr(self):
        for x, y, w, h, color in (
                (470, 544, 8, 16, (0, 0, 0)), (471, 546, 14, 2, (0, 0, 0)),
                (478, 549, 3, 6, (0, 0, 0)), (478, 550, 2, 1, (255, 255, 255)),
                (473, 550, 10, 3, (188, 226, 117)), (473, 548, 2, 4, (0, 0, 0)),
                (470, 544, 16, 16, (100, 100, 100)), (476, 595, 4, 7, (220, 175, 200)),
                (468, 595, 20, 7, (20, 15, 18)), (450, 580, 3, 2, (20, 20, 20)),
                (463, 550, 4, 4, (0, 0, 0))):
            frame = Frame()
            frame.image.fill(x, y, w, h, color)
            with self.subTest(x=x, y=y), patch.object(zero, "_recognize", return_value=normalized()) as infer:
                self.assertIs(zero.free_price(frame), False)
                infer.assert_not_called()

    def test_changed_resource_or_non_pc_image_is_rejected(self):
        invalid = [None, NS(image=None), Frame(), Frame()]
        invalid[2].image.shape = (1080, 1920, 3)
        invalid[3].image.dtype = NS(name="float32")
        for key in (zero._WIDE, zero._TIGHT):
            for change in (dict(only_rec=False), dict(model="other"), dict(roi=[374, 522, 26, 26]),
                           dict(threshold=.1), dict(expected=["^0$"]), dict(replace=[["8", "0"]]),
                           dict(roi_offset=[0, 1, 0, 0])):
                frame = Frame()
                frame.nodes[key]["recognition"]["param"].update(change)
                invalid.append(frame)
        for frame in invalid:
            with patch.object(zero, "_recognize", return_value=normalized()) as infer:
                self.assertIs(zero.free_price(frame), False)
                infer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
