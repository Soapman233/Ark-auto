"""Offline tier-II glyph tests. No native runtime, models or image files."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_pc_shop_tier as pc


class Card:
    """Two small BGR patches on the calibrated PC canvas."""
    shape = (720, 1280, 3)
    dtype = NS(name="uint8")
    blue = True
    blocked = False

    def __init__(self, bars=(328, 336), *, top=591, bottom=603, ribbon=True,
                 ground=(232, 109, 241), ink=(38, 16, 33)):
        self.bars = bars
        self.top, self.bottom, self.ribbon = top, bottom, ribbon
        self.ground, self.ink = ground, ink

    def at(self, x, y):
        if self.ribbon and 575 <= y <= 585 and 314 <= x <= 350:
            return self.ink
        if self.top <= y < self.bottom and any(c-3 <= x < c+3 for c in self.bars):
            return self.ink
        return self.ground

    def __getitem__(self, key):
        row, col = key
        return NS(tolist=lambda: [[self.at(x, y) for x in range(col.start, col.stop)]
                                  for y in range(row.start, row.stop)])


class Frame:
    def __init__(self, card=None):
        self.image = Card() if card is None else card
        self.hits = {"Shop.Expanded": True, "Rest.Text": True}
        self.boxes = {"Screen.ShopLevelGlyph.1": [308, 596, 40, 38],
                      "Shop.FreezeText": [1003, 463, 128, 44]}

    def roi(self, name):
        return self.boxes[name]

    def hit(self, name):
        return self.hits.get(name, False)

    def node(self, name, **kwargs):
        if name == "Shop.ConfirmLevelText":
            assert kwargs.get("roi") == [0, 630, 540, 71]
        return NS(hit=self.hit(name))


class PcShopTierTests(unittest.TestCase):
    def setUp(self):
        # Only the two existing NumPy vetoes are stubbed on -ISB.
        for key, field in (("_button", "blue"), ("_blocked", "blocked")):
            stub = patch.object(pc, key, side_effect=lambda image, attr=field: getattr(image, attr))
            stub.start()
            self.addCleanup(stub.stop)

    def test_only_two_separated_dark_strokes_on_the_pink_upgrade_card(self):
        self.assertEqual(pc.tier(Frame()), 2)
        for card in (Card(()), Card((332,)), Card((324, 332, 340)), Card((328, 332, 336)),
                     Card((328, 337), top=598), Card(bottom=598), Card(ribbon=False),
                     Card(ground=(219, 218, 216)), Card(ink=(202, 93, 192))):
            with self.subTest(bars=card.bars):
                self.assertIsNone(pc.tier(Frame(card)))

    def test_horizontal_drift_cannot_turn_three_strokes_into_two(self):
        for dx in range(-9, 10):
            with self.subTest(dx=dx):
                self.assertIsNone(pc.tier(Frame(Card(tuple(x+dx for x in (324, 332, 340))))))

    def test_native_evidence_conflicts_and_ambiguous_reads_are_preserved(self):
        for key in ("Shop.LevelBadge", "Shop.LevelHeading", "Shop.UpgradeHeading.0",
                    "Shop.UpgradeHeading.1", "Shop.UpgradeHeading.2", "Shop.ConfirmLevelText",
                    "Shop.FreezeDisabledColor", "Shop.FreezeEnabledColor", "Rest.Text", "Shop.Expanded"):
            for missing in (False, True):
                with self.subTest(key=key, missing=missing):
                    f = Frame()
                    f.hits[key] = None if missing else not f.hit(key)
                    self.assertIsNone(pc.tier(f))
        f = Frame()
        f.node = lambda *a, **kw: None
        self.assertIsNone(pc.tier(f))

    def test_bad_calibration_or_overlay_and_invalid_image_are_not_a_tier(self):
        for change in (lambda f: f.boxes.update({"Shop.FreezeText": [970, 434, 146, 50]}),
                       lambda f: f.boxes.pop("Screen.ShopLevelGlyph.1"),
                       lambda f: setattr(f.image, "dtype", NS(name="int16")),
                       lambda f: setattr(f.image, "shape", (720, 1280, 4)),
                       lambda f: setattr(f.image, "blue", False),
                       lambda f: setattr(f.image, "blocked", True),
                       lambda f: setattr(f, "image", None)):
            f = Frame()
            change(f)
            self.assertIsNone(pc.tier(f))
        self.assertIsNone(pc.tier(None))

    def test_no_reuse_after_picture_changes(self):
        f = Frame()
        self.assertEqual(pc.tier(f), 2)
        f.image = Card((324, 332, 340))
        self.assertIsNone(pc.tier(f))
        f.image = Card()
        original = f.node

        def replace(*args, **kwargs):
            f.image = Card()
            return original(*args, **kwargs)

        f.node = replace
        self.assertIsNone(pc.tier(f))


if __name__ == "__main__":
    unittest.main()
