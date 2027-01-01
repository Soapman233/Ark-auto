"""Standard-library, standalone or ARK_DESKTOP_REPLAY_ROOT package checks."""
from copy import deepcopy
from math import inf, nan
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / "tools"))
from ark_shop_name import inspect_name, matches

NODE = "Screen.ShopCardName"


def recognition(text="幽灵鲨", score=.98):
    best = NS(text=text, score=score, box=[850, 664, 104, 33])
    return NS(name=NODE, algorithm="OCR", hit=True, best_result=best,
              filtered_results=[deepcopy(best)], all_results=[deepcopy(best)])


def fixture():
    pos = dict(engineIndex=2, screenIndex=3, nameROI=[850, 673, 104, 24], kind="chess")
    rows = {"A": dict(name="幽灵鲨"), "B": dict(name="归溟幽灵鲨"), "C": dict(name="多功能补剂")}
    reader = NS(offer_kinds={"A": "chess", "B": "chess", "C": "item"},
                offer_names={row["name"]: [(key, row)] for key, row in rows.items()},
                shop_catalog={"chess": {"A": rows["A"], "B": rows["B"]}, "item": {"C": rows["C"]}},
                offer_expected="^(幽灵鲨|归溟幽灵鲨|多功能补剂)$",
                slots={"shop": {"layouts": {"2": [pos]}}})
    image = NS(shape=(720, 1280, 3))
    frame = NS(image=image, response=recognition(), calls=[], results={NODE: recognition("归溟幽灵鲨")})

    def recognize(node, pixels, config):
        frame.calls.append((node, pixels, config))
        return frame.response

    frame.context = NS(run_recognition=recognize)
    return reader, frame, pos


class ShopNameTests(unittest.TestCase):
    def test_full_vocabulary_current_pixels_and_engine_index(self):
        r, f, p = fixture()
        result = inspect_name(r, f, dict(p), "A", slot=2)
        self.assertTrue(result.ok)
        self.assertEqual((result.name, result.identity, result.score), ("幽灵鲨", "A", .98))
        self.assertEqual(f.calls, [(NODE, f.image, {NODE: {"roi": p["nameROI"], "expected": r.offer_expected}})])
        self.assertIs(f.calls[0][1], f.image)
        self.assertEqual(f.results[NODE].best_result.text, "归溟幽灵鲨")

    def test_same_class_conflict_never_corrects_or_reuses_prediction(self):
        r, f, p = fixture()
        f.response = recognition("幽灵鲨", .999907)
        result = inspect_name(r, f, p, "B", slot=2)
        self.assertFalse(result.ok)
        self.assertEqual((result.reason, result.identity), ("mismatch", "A"))
        f.response = recognition("归溟幽灵鲨", .95)
        self.assertTrue(matches(r, f, p, "B", slot=2))
        self.assertFalse(matches(r, f, p, "A", slot=2))
        self.assertEqual(len(f.calls), 3)

    def test_unconfirmed_name_low_score_and_popup_fail_closed(self):
        for word in ("", "幽灵", "幽灵蜜", "确认购买", "幽灵鲨！"):
            r, f, p = fixture()
            f.response = recognition(word, .99999)
            self.assertFalse(matches(r, f, p, "A", slot=2))
        for score in (False, True, None, -1, .94999, nan, inf, 1.01, "1"):
            with self.subTest(score=score):
                r, f, p = fixture()
                f.response = recognition(score=score)
                self.assertFalse(matches(r, f, p, "A", slot=2))
        r, f, p = fixture()
        f.response = recognition(" 幽 灵鲨 ", .95)
        self.assertTrue(matches(r, f, p, "A", slot=2))

    def test_no_recognition_on_invalid_slot_type_or_catalog(self):
        for case in ("position", "outside", "duplicate", "frame", "kind", "ambiguous", "vocabulary",
                     "catalog", "stale", "missing", "screen", "boolean"):
            with self.subTest(case=case):
                r, f, p = fixture()
                slot = 2
                if case == "position":
                    p = dict(p, nameROI=[850, 672, 104, 24])
                elif case == "outside":
                    p["nameROI"][0] = 1279
                elif case == "duplicate":
                    r.slots["shop"]["layouts"]["2"].append(dict(p))
                elif case == "frame":
                    f.image.shape = (1080, 1920, 3)
                elif case == "kind":
                    p["kind"] = "item"
                elif case == "ambiguous":
                    r.offer_names["幽灵鲨"] *= 2
                elif case == "vocabulary":
                    r.offer_expected = ""
                elif case == "catalog":
                    del r.shop_catalog["chess"]["A"]
                elif case == "stale":
                    r.offer_names["幽灵鲨"] = [("B", {"name": "幽灵鲨"})]
                elif case == "missing":
                    del p["nameROI"]
                elif case == "screen":
                    slot = 3
                elif case == "boolean":
                    slot = True
                self.assertFalse(matches(r, f, p, "A", slot=slot))
                self.assertFalse(f.calls)

    def test_raw_filtered_best_and_box_must_agree(self):
        for case in ("miss", "raw", "multiple", "extraRaw", "filtered", "algorithm", "node",
                     "best", "offslot", "badBox", "noResult"):
            with self.subTest(case=case):
                r, f, p = fixture()
                x = f.response
                if case == "miss":
                    x.hit = False
                elif case == "raw":
                    x.all_results[0].text = "归溟幽灵鲨"
                elif case == "multiple":
                    x.filtered_results *= 2
                elif case == "extraRaw":
                    x.all_results *= 2
                elif case == "filtered":
                    x.filtered_results = []
                elif case == "algorithm":
                    x.algorithm = "NeuralNetworkClassify"
                elif case == "node":
                    x.name = "Shop.Face"
                elif case == "best":
                    x.best_result.score = .92
                elif case in ("offslot", "badBox"):
                    for row in (x.best_result, *x.filtered_results, *x.all_results):
                        row.box = [704, 664, 104, 33] if case == "offslot" else [850, 673, 0, 30]
                elif case == "noResult":
                    f.response = None
                self.assertFalse(matches(r, f, p, "A", slot=2))
                self.assertEqual(len(f.calls), 1)

    def test_failed_or_changed_callback_never_retries(self):
        for case in ("error", "frame", "context", "roi", "kind"):
            r, f, p = fixture()
            invoke = f.context.run_recognition

            def interrupted(*args):
                res = invoke(*args)
                if case == "error":
                    raise RuntimeError("failed read")
                if case == "frame":
                    f.image = deepcopy(f.image)
                if case == "context":
                    f.context = NS()
                if case == "roi":
                    p["nameROI"][0] += 1
                if case == "kind":
                    p["kind"] = "item"
                return res

            f.context.run_recognition = interrupted
            self.assertFalse(matches(r, f, p, "A", slot=2))
            self.assertEqual(len(f.calls), 1)


if __name__ == "__main__":
    unittest.main()
