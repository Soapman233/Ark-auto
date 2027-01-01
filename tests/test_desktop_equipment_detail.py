"""Synthetic checks for recognition on an already-open detail frame."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_equipment_detail as detail

try:
    import numpy as np
except ImportError:
    np = None


class Frame:
    def __init__(self):
        self.hits = {"Rest.Text": True}
        self.labels = {"Board.CarriedName": "干员甲", "Board.OperatorLevel": "60",
                       513: "溶剂", 514: "溶剂", 620: "弩", 621: "弩"}
        self.scores = {}

    def hit(self, node):
        return self.hits.get(node, False)

    def rows(self, node, *, roi=None):
        if roi is not None:
            assert node == "Bounty.NameLeft"
            node = roi[1]
        text = self.labels[node]
        return [NS(text=name, score=self.scores.get(node, .999))
                for name in (text if isinstance(text, list) else [text])]


class TestIdentity(unittest.TestCase):
    def setUp(self):
        self.reader = NS(shop_names={
            "干员甲": [("chess", "base", {"status": {"level": 1}}),
                    ("chess", "elite", {"status": {"level": 60}})],
            "溶剂": [("item", "solvent", {}), ("item", "advanced", {})],
            "弩": [("item", "crossbow", {})],
        })
        self.frame = Frame()

    def test_requires_unique_level_and_operator(self):
        self.assertTrue(detail._actor(self.reader, self.frame, "elite"))
        self.assertFalse(detail._actor(self.reader, self.frame, "base"))
        self.reader.shop_names["干员甲"].append(("chess", "duplicate", {"status": {"level": 60}}))
        self.assertFalse(detail._actor(self.reader, self.frame, "elite"))

    def test_rejects_shared_item_name_and_unreliable_heading(self):
        self.assertIsNone(detail._item(self.reader, self.frame, 518))
        self.assertEqual(detail._item(self.reader, self.frame, 625), "crossbow")
        for invalid in ["", "陌生装备", "溶剂", ["弩", "弩"], [], None]:
            with self.subTest(invalid=invalid):
                self.frame.labels[621] = invalid
                self.assertIsNone(detail._item(self.reader, self.frame, 625))
        self.frame.labels[621] = "弩"
        for score in [.979, float("nan"), float("inf"), 1.01, True, "1"]:
            with self.subTest(score=score):
                self.frame.scores[620] = score
                self.assertIsNone(detail._item(self.reader, self.frame, 625))

    def test_missing_context_fails_closed(self):
        for op, item in [(None, "x"), ("", "x"), ("elite", " "), (3, "x"), ("elite", "crossbow")]:
            self.assertIs(detail.confirms(self.reader, self.frame, operator_id=op, item_id=item, pc=False), False)


@unittest.skipIf(np is None, "requires the runtime image array library")
class TestDetailFrame(unittest.TestCase):
    def setUp(self):
        self.reader = NS(shop_names={
            "干员甲": [("chess", "elite", {"status": {"level": 60}})],
            "溶剂": [("item", "solvent", {}), ("item", "advanced", {})],
            "弩": [("item", "crossbow", {})],
        })
        self.frame = Frame()
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[334:337, :298] = [220, 160, 10]
        image[364:369, 43:56] = 240
        image[363:378, 116:130] = 55
        for top, bottom in ((518, 583), (625, 689)):
            image[[top, bottom], 27:93] = 255
            image[top:bottom+1, [27, 92]] = 255
            image[top+15:top+44, 44:74] = 110
        self.frame.image = image

    def check_detail(self, operator="elite", item="crossbow", *, pc=False):
        return detail.confirms(self.reader, self.frame, operator_id=operator, item_id=item, pc=pc)

    def pc_card(self):
        image = self.frame.image
        image[470:] = 0
        image[[503, 561], 24:84] = 255
        image[503:562, [24, 83]] = 255
        image[514:537, 37:63] = 110
        self.frame.labels.update({498: "弩", 499: "弩"})
        self.frame.hits.update({"Screen.OperatorDetails": True, "Scene.Obstruction": True})

    def test_explicit_pc_layout_and_single_known_slot(self):
        self.assertIs(self.check_detail(pc=True), False)
        self.pc_card()
        self.assertIs(self.check_detail(pc=True), True)
        self.assertIs(self.check_detail("other", pc=True), False)
        for layout in (False, 1, "pc", None):
            self.assertIs(self.check_detail(pc=layout), False)
        self.frame.labels[499] = "溶剂"
        self.assertIs(self.check_detail(pc=True), False)
        self.frame.labels[498] = "溶剂"
        self.assertIs(self.check_detail(item="solvent", pc=True), False)
        self.assertIs(self.check_detail(item="advanced", pc=True), False)
        # No fallback to a second uncalibrated PC slot or the ADB geometry.
        image = self.frame.image
        image[[625, 689], 27:93] = 255
        image[625:690, [27, 92]] = 255
        image[640:669, 44:74] = 110
        self.assertIs(self.check_detail(pc=True), False)

    def test_pc_requires_detail_and_no_other_obstructions(self):
        self.pc_card()
        for node in ("Screen.EnemyPanelIcon", "Scene.DirectionPicker", "Screen.BondPanel",
                     "Board.SellText", "Screen.MatchInfoPanel", "Panel.MatchInfoTitle",
                     "Screen.MatchInfoCross", "EquipChoice.ReplaceTitle", "Shop.Expanded",
                     "Scene.EquipmentFull", "Multi.Spectating", "Equip.DragHint"):
            for value in (True, None):
                with self.subTest(node=node, value=value):
                    self.frame.hits[node] = value
                    self.assertIs(self.check_detail(pc=True), False)
            del self.frame.hits[node]
        del self.frame.hits["Screen.OperatorDetails"]
        self.assertIs(self.check_detail(pc=True), False)

    def test_slots_and_no_mutation(self):
        self.frame.image.setflags(write=False)
        before = deepcopy(self.reader.shop_names)
        self.assertIs(self.check_detail(), True)
        self.assertIs(self.check_detail("other"), False)
        self.assertIs(self.check_detail(item="solvent"), False)
        self.assertIs(self.check_detail(item="advanced"), False)
        self.frame.labels.update({513: "弩", 514: "弩"})
        self.assertIs(self.check_detail(), True)
        self.assertEqual(self.reader.shop_names, before)

    def test_requires_positive_rest_and_clear_detail(self):
        for node in ("Shop.Expanded", "Scene.Obstruction", "Equip.DragHint", "Multi.Spectating",
                     "Screen.ReturnToDecision", "Screen.EnemyPanel", "Scene.EquipmentFull",
                     "EquipChoice.ReplaceTitle"):
            for value in (True, None):
                with self.subTest(node=node, value=value):
                    self.frame.hits = {"Rest.Text": True, node: value}
                    self.assertIs(self.check_detail(), False)
        self.frame.hits.clear()
        self.assertIs(self.check_detail(), False)

    def test_blank_crop_occluded_frame_and_wrong_tab(self):
        source = self.frame.image
        for invalid in (source[:719], source[:, :, 0], source.astype(float), np.zeros_like(source)):
            self.frame.image = invalid
            self.assertIs(self.check_detail(), False)
        for y, x in [(slice(330, 341), slice(0, 299)), (slice(358, 382), slice(28, 80)),
                     (slice(518, 520), slice(24, 96)), (slice(625, 691), slice(88, 96)),
                     (slice(630, 683), slice(31, 87))]:
            self.frame.image = source.copy()
            self.frame.image[y, x] = 0
            self.assertIs(self.check_detail(), False)

    def test_weak_or_conflicting_reads(self):
        for node in ("Board.OperatorLevel", "Board.CarriedName", 620, 621):
            self.frame.scores = {node: .91}
            self.assertIs(self.check_detail(), False)
        self.frame.scores = {}
        self.frame.labels["Board.CarriedName"] = ["干员甲", "干员乙"]
        self.assertIs(self.check_detail(), False)
        self.frame.labels["Board.CarriedName"] = "干员甲"
        self.frame.labels["Board.OperatorLevel"] = "1"
        self.assertIs(self.check_detail(), False)


if __name__ == "__main__":
    unittest.main()
