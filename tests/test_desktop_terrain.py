"""Stage regression using local fixtures. --frames uses Maa's in-memory reader."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(ROOT / "tools"))
import desktop_terrain as terrain

try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None

PC = KIT / "logs/live/alpha-ark/maa/on_error"
MUMU = ROOT / "runs/desktop/trial10-n18-evidence"
TARGETS = [
    (PC / "2026.12.21-22.33.33.339_Shop.WaitRewardOffer.png", True, terrain.M06),
    (PC / "2026.12.21-22.34.35.917255_DeviceCache.png", True, terrain.M06),
    (PC / "2026.12.21-22.44.00.532_Hand.Pick.png", False, terrain.M06),
    *((MUMU / f"r{rnd}-{view}.png", view == "shop", terrain.M11)
      for rnd in (8, 15) for view in ("shop", "stop")),
]


def bgr(path):
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        if rgb.size != (1280, 720):
            if rgb.size != (1920, 1080):
                raise ValueError("Unexpected test fixture geometry")
            rgb = rgb.resize((1280, 720), Image.Resampling.BILINEAR)
        return np.asarray(rgb)[:, :, ::-1].copy()


class GuardTests(unittest.TestCase):
    def setUp(self):
        class Frame:
            image = object()
            nodes = {"marker1": False, "marker2": False, "Shop.Expanded": True, "Rest.Text": True}
            scene_name = "preparation"

            def stage_id(self):
                hits = [key for key, name in markers if self.hit(name)]
                return hits[0] if len(hits) == 1 else None

            def hit(self, key):
                return bool(self.nodes.get(key))

            def node(self, key):
                return NS(hit=self.nodes.get(key)) if key in self.nodes else None

            def scene(self):
                return self.scene_name

        markers = [(terrain.M06, "marker1"), ("act3autochess_m09", "marker2")]
        fake = NS(Frame=Frame, STAGE_MARKERS=markers)
        with patch.dict(sys.modules, {"harness.screen.native": fake}):
            self.assertTrue(terrain.install())
            self.assertFalse(terrain.install())
        self.frame = Frame()

    def test_native_precedence_conflicts_and_incomplete_scans(self):
        with patch.object(terrain, "detect", return_value=terrain.M11) as detect:
            self.frame.nodes["marker2"] = True
            self.assertEqual(self.frame.stage_id(), "act3autochess_m09")
            self.frame.nodes["marker1"] = True
            self.assertIsNone(self.frame.stage_id())
            self.frame.nodes["marker1"] = False
            del self.frame.nodes["marker2"]
            self.assertIsNone(self.frame.stage_id())
            detect.assert_not_called()
            self.frame.nodes["marker2"] = False
            self.assertEqual(self.frame.stage_id(), terrain.M11)
            detect.assert_called_once_with(self.frame.image, True)

    def test_no_probe_outside_unobstructed_preparation(self):
        with patch.object(terrain, "detect") as detect:
            for scene in (None, "battle", "enemyPreview", "matchInfo", "drag"):
                self.frame.scene_name = scene
                self.assertIsNone(self.frame.stage_id())
            self.frame.scene_name = "preparation"
            for panel in ("Screen.OperatorDetailsVisible", "Board.FacingCancelIcon",
                          "Screen.MatchInfoPanel", "Recovery.Notice"):
                self.frame.nodes[panel] = True
                self.assertIsNone(self.frame.stage_id())
                del self.frame.nodes[panel]
            self.frame.nodes["Rest.Text"] = False
            self.assertIsNone(self.frame.stage_id())
            detect.assert_not_called()


@unittest.skipIf(np is None, "Use ArkHarness portable Python with NumPy and Pillow")
class TerrainTests(unittest.TestCase):
    def test_pc_and_mumu_covered_markers(self):
        for file, expanded, expected in TARGETS:
            with self.subTest(file=file.name):
                if not file.exists():
                    self.skipTest("Local regression frame unavailable")
                image = bgr(file)
                self.assertEqual(terrain.detect(image, expanded), expected)
                self.assertIsNone(terrain.detect(image, not expanded))
                self.assertIsNone(terrain.detect(image[:, :, ::-1], expanded))

    def test_unknown_views_black_frames_or_ambiguous_matches(self):
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.assertIsNone(terrain.detect(image, True))
        self.assertIsNone(terrain.detect(image, None))
        self.assertIsNone(terrain.detect(image[:, 1:], False))
        self.assertIsNone(terrain.detect(image.astype(np.float32), False))
        with patch.object(terrain, "_matches", return_value=True), patch.object(terrain, "_visible", return_value=True):
            self.assertIsNone(terrain.detect(image, True))
            self.assertIsNone(terrain.detect(image, False))

    def test_fragment_alone_or_terrain_alone_cannot_authorize(self):
        if not TARGETS[0][0].exists():
            self.skipTest("PC sample unavailable")
        image = bgr(TARGETS[0][0])
        with patch.object(terrain, "_visible", return_value=False):
            self.assertIsNone(terrain.detect(image, True))
        with patch.object(terrain, "_matches", side_effect=lambda _, row: row[0][0] in (304, 843)):
            self.assertIsNone(terrain.detect(image, True))

    def test_non_target_maps_and_panels(self):
        others = [p for p in (KIT / "samples/empty-board").glob("*.png")
                  if p.stem not in (terrain.M06, terrain.M11)]
        others.extend(p for p in (MUMU / "final.png", MUMU / "select18.png", MUMU / "open18.png",
                                   PC / "2026.12.21-22.39.36.979942_DeviceCache.png") if p.exists())
        if not others:
            self.skipTest("Local negative frames unavailable")
        for file in others:
            frame = bgr(file)
            for expanded in (True, False):
                self.assertIsNone(terrain.detect(frame, expanded), file.name)


def replay():
    """Cross-check unrelated recorded boards using their own stage sidecars."""
    from collections import Counter
    checked = Counter()
    for path in (KIT / "logs/live/strong").glob("game*/battle-layout-*.json"):
        stage = json.loads(path.read_text(encoding="utf-8-sig")).get("stageId")
        image_path = path.with_suffix(".png")
        if not stage or stage in (terrain.M06, terrain.M11) or not image_path.is_file():
            continue
        frame = bgr(image_path)
        for expanded in (True, False):
            if terrain.detect(frame, expanded) is not None:
                raise AssertionError(f"False positive on {stage}: {image_path.name}")
        checked[stage] += 1
    print(json.dumps(checked))


def native_frames():
    """Check the seven formerly unrecognized scenes through native ReadScreen."""
    if Path(sys.executable).resolve().parent != KIT / "runtime":
        raise SystemExit("Use the ArkHarness portable Python for --frames")
    sys.path.insert(0, str(KIT))
    os.environ["PATH"] = str(KIT / "runtime") + os.pathsep + os.environ["PATH"]
    from maa.custom_recognition import CustomRecognition
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen.native import Frame, OfflineController, STAGE_MARKERS
    from harness.screen.session import SessionRecognizers, run, task_recognition

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    terrain.install()

    class Inspect(CustomRecognition):
        def analyze(self, context, argv):
            f = Frame(context, argv.image)
            self.result = (f.stage_id(), f.scene(), f.hit("Shop.Expanded"),
                           [stage for stage, name in STAGE_MARKERS if f.hit(name)])
            return self.AnalyzeResult((0, 0, 1, 1), {})

    for pc in (True, False):
        resource = Resource()
        if not resource.use_cpu():
            raise RuntimeError("Maa CPU provider unavailable")
        for bundle in (["resource", "resource_pc", "resource_pc_keys"] if pc else ["resource"]):
            if not resource.post_bundle(KIT / bundle).wait().succeeded:
                raise RuntimeError(f"Unreadable bundle {bundle}")
        controller = OfflineController(np.zeros((720, 1280, 3), dtype=np.uint8))
        tasker = Tasker()
        if (not controller.set_screenshot_use_raw_size(True) or not controller.post_connection().wait().succeeded
                or not tasker.bind(resource, controller)):
            raise RuntimeError("Could not bind offline reader")
        tasker.screen_recognizers = SessionRecognizers(resource)
        probe = Inspect()
        with task_recognition(tasker, "ArkReadScreen", probe):
            for path, expanded, expected in TARGETS:
                if (expected == terrain.M06) != pc:
                    continue
                controller.image, probe.result = bgr(path), None
                run(tasker, "ReadScreen")
                if probe.result != (expected, "preparation", expanded, []):
                    raise AssertionError(f"{path.name}: {probe.result}")
                print(path.name, expected)


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        replay()
    elif sys.argv[1:] == ["--frames"]:
        native_frames()
    else:
        unittest.main()
