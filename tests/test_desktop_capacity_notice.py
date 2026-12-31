"""Synthetic PC capacity notices. No footage, OCR, controllers or input."""
import os
from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
from desktop_capacity_notice import position


AMBER = (22, 95, 153)
PALE = (170, 190, 212)


def banner(y=522, *, color=AMBER, icon=True, centers=(562, 738)):
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    image[y-15:y+16, 465:815] = color
    if icon:
        for dy in range(-9, 10):
            radius = (dy + 10) * 2 // 3
            image[y+dy, 532-radius:533+radius] = (10, 58, 92)
    for x in centers:
        image[y-6, x-5:x+6] = PALE
        image[y-1:y+1, x-6:x+7] = PALE
        image[y-6:y+7, x] = PALE
    return image


class CapacityTests(unittest.TestCase):
    def test_vertical_drift_needs_both_complete_glyphs(self):
        for anchor in (522,677):
            for y in (anchor-2,anchor+2):
                self.assertEqual(position(banner(y),moving=False),y)
                self.assertIsNone(position(banner(y,icon=False)))
                self.assertIsNone(position(banner(y,centers=(562,))))
                self.assertIsNone(position(banner(y,centers=(738,))))

    def test_standard_bgr_open_and_closed_repeat_without_mutation(self):
        for y in (522, 677):
            with self.subTest(y=y):
                image = banner(y)
                image.flags.writeable = False
                self.assertEqual(position(image), y)
                self.assertIsNone(position(np.zeros_like(image)))
                self.assertEqual(position(image, moving=False), y)
                self.assertIsNone(position(image[:, :, ::-1].copy()))

    def test_moving_shop_requires_the_full_notice_at_one_location(self):
        for y in (550, 619, 652):
            with self.subTest(y=y):
                image = banner(y)
                self.assertIsNone(position(image, moving=False))
                self.assertEqual(position(image), y)
                self.assertIsNone(position(banner(y, centers=(562,))))
        self.assertIsNone(position(banner(472)))
        self.assertIsNone(position(banner(697)))
        self.assertIsNone(position(np.maximum(banner(580, centers=(562,)),
                                              banner(625, centers=(738,)))))

    def test_empty_and_invalid_images_are_unknown(self):
        valid = banner()
        for image in (None, object(), valid[:-1], valid[:, :-1], valid[:, :, 1],
                      np.zeros((720, 1280, 4), np.uint8), valid.astype(np.float32)):
            with self.subTest(shape=getattr(image, "shape", None)):
                self.assertIsNone(position(image))

    def test_both_amber_wings_and_dark_icon_are_required(self):
        for color in ((93, 96, 150), (140, 188, 62), (125, 125, 125)):
            self.assertIsNone(position(banner(color=color)))
        self.assertIsNone(position(banner(icon=False)))
        for x in (473, 769):
            image = banner()
            image[:, x:x+40] = 0
            self.assertIsNone(position(image))

    def test_both_words_must_have_matching_stems_and_two_crossbars(self):
        self.assertEqual(position(banner(centers=(563, 739))), 522)
        for centers in ((), (562,), (738,), (561, 739)):
            self.assertIsNone(position(banner(centers=centers)))
        for y in (516, 521):
            image = banner()
            image[y:y+2, 732:745] = AMBER
            self.assertIsNone(position(image))

    def test_extra_side_strokes_in_an_equipment_warning_are_not_blank(self):
        # The amber strip, icon, horizontal lines and upright are intact.
        # Additional strokes at the feet distinguish the denser equipment text.
        for shift in (-2, 0, 2):
            image = banner(centers=(562 + shift, 738 + shift))
            for x in (562 + shift, 738 + shift):
                image[518:529, x+4] = PALE
            self.assertIsNone(position(image))


if __name__ == "__main__":
    unittest.main()
