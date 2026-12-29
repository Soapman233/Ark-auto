"""Only synthetic stills. No controller, video archive or live session."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
if cv2 is not None:
    import ark_facing_review as facing


@unittest.skipUnless(cv2 is not None, "Local vision environment required")
class FacingReview(unittest.TestCase):
    anchor = (658, 361)

    @staticmethod
    def outline(color=(255, 255, 255), width=2):
        image = np.full((720, 1280, 3), (25, 36, 60), np.uint8)
        corners = np.array([(438, 350), (638, 190), (838, 350), (638, 510)], np.int32)
        cv2.polylines(image, [corners], True, color, width, cv2.LINE_AA)
        return image

    def inspect(self, *args, **kwargs):
        result = facing.review(*args, **kwargs)
        self.assertTrue(result["offline"] and result["reviewOnly"])
        self.assertFalse(result["canClick"] or result["verifiedLive"])
        self.assertEqual(json.loads(json.dumps(result)), result)
        return result

    def test_jpeg_tinted_white_keeps_luminance(self):
        image = self.outline(color=(220, 255, 255))
        ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 94])
        self.assertTrue(ok)
        compressed = cv2.imdecode(data, cv2.IMREAD_COLOR)
        for frame in (image, compressed):
            before = frame.copy()
            self.assertIsNone(facing._vertices(frame.min(axis=2) >= 238, self.anchor,
                                               extended=False))
            result = self.inspect(frame, self.anchor)
            self.assertEqual(result["reason"], "outlineSuggestion")
            x, y = result["suggestedCenter"]
            self.assertLessEqual(max(abs(x - 638), abs(y - 350)), 5)
            self.assertTrue(np.array_equal(frame, before))

    def test_unusable_images_and_missing_or_malformed_anchor(self):
        image = self.outline()
        for frame in (None, image[:, :, 0], image[:, :-1], image.astype(np.float32)):
            self.assertEqual(self.inspect(frame, self.anchor)["reason"], "unsupportedImage")
        for point in (None, (), (658,), (True, 361), (658, 361.0), "658,361",
                      (-1, 361), (1011, 361), (658, 642), (658, 110)):
            result = self.inspect(image, point, native_center=[638, 350])
            self.assertIsNone(result["suggestedCenter"])
            self.assertIn(result["reason"], ("missingAnchor", "invalidAnchor", "anchorOutOfBounds"))

    def test_displaced_anchor_never_rescues_a_different_position(self):
        image = self.outline()
        for point in ((358, 361), (751, 361), (658, 283), (658, 444)):
            self.assertIsNone(self.inspect(image, point)["suggestedCenter"])

    def test_preserve_recorded_center_only_in_same_search_window(self):
        image = self.outline()
        prior = [639, 351]
        result = self.inspect(image, self.anchor, native_center=prior)
        self.assertEqual(result["reason"], "preservedNative")
        self.assertEqual(result["suggestedCenter"], prior)
        self.assertIsNot(result["suggestedCenter"], prior)
        for wrong in ((600, 350), (638, 376), (638, 313), ("638", 350)):
            self.assertEqual(self.inspect(image, self.anchor, native_center=wrong)["reason"],
                             "invalidNativeCenter")

    def test_empty_highlight_one_sided_and_interrupted_outline(self):
        blank = np.zeros((720, 1280, 3), np.uint8)
        one_side = self.outline()
        one_side[:, 650:] = 0
        for image in (blank, 255 - blank, one_side):
            self.assertIsNone(self.inspect(image, self.anchor)["suggestedCenter"])
        # Keep both short tips. Neither long arm has enough continuous evidence.
        tips = self.outline()
        tips[:318] = 0
        tips[383:] = 0
        self.assertEqual(self.inspect(tips, self.anchor)["reason"], "incompleteOutline")

    def test_inner_arrow_does_not_replace_the_occluded_right_vertex(self):
        image = self.outline()
        image[:, 735:] = 0
        # The bright arrow resembles a vertex over the first 28 pixels.
        arrow = np.array([(770, 320), (807, 350), (770, 380)], np.int32)
        cv2.polylines(image, [arrow], False, (255, 255, 255), 3, cv2.LINE_AA)
        result = self.inspect(image, self.anchor)
        self.assertEqual(result["reason"], "incompleteOutline")
        self.assertIsNone(result["suggestedCenter"])

    def test_inner_mark_cannot_move_the_unobstructed_outline(self):
        image = self.outline()
        expected = self.inspect(image, self.anchor)["suggestedCenter"]
        arrow = np.array([(770, 320), (807, 350), (770, 380)], np.int32)
        cv2.polylines(image, [arrow], False, (255, 255, 255), 3, cv2.LINE_AA)
        result = self.inspect(image, self.anchor)
        if result["suggestedCenter"] is not None:
            self.assertEqual(result["suggestedCenter"], expected)

    def test_disagreeing_tips_are_rejected(self):
        image = self.outline()
        arrow = np.array([(770, 317), (811, 350), (770, 383)], np.int32)
        cv2.polylines(image, [arrow], False, (255, 255, 255), 3, cv2.LINE_AA)
        result = self.inspect(image, self.anchor)
        self.assertEqual(result["reason"], "conflictingVertices")
        self.assertIsNone(result["suggestedCenter"])


if __name__ == "__main__":
    unittest.main()
