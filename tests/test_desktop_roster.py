"""No input or device access. Use --frames to replay local captures with ArkHarness."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(ROOT / "tools"))
import desktop_roster as roster


class Frame:
    def __init__(self):
        self.results = {}
        self.image = NS(shape=(720, 1280, 3))
        self.title = "标准模拟"
        self.briefing = True
        self.match_info = False
        self.header_dy = 210
        self.headings = {130: "核心盟约", 340: "附加盟约", 546: "本局禁用干员"}
        self.rows_by_y = {282: list(range(8)), 492: list(range(8, 18))}
        self.enabled = set(range(16))
        self.badges = {16, 17}
        self.leader = "leader"

    def attach(self, name):
        return dict(column=(58, 86), label=(80, 28), emblem=(-29, -25, 58, 58), overlayDy=-10,
                    badge=(19, -42, 24, 23), leader=[1034, 362, 220, 43],
                    rows=[[282, 237, 10], [492, 447, 10], [638, 593, 6]])

    def text(self, name, *, roi=None, roi_offset=None, min_score=0):
        if name == "Briefing.MultiMode":
            return self.title
        if name == "Briefing.MultiRoster":
            return "部分盟约所含干员阵容不完整" if roi_offset[1] == self.header_dy else ""
        if name == "Briefing.MultiLeader":
            return self.leader
        assert name == "Briefing.MultiBondName"
        return self.headings.get(roi[1] + (10 if self.match_info else 0), "")

    def rows(self, name, *, roi):
        return [NS(text=str(value), score=.98, box=(43 + 86 * x, roi[1], 30, 18))
                for x, value in enumerate(self.rows_by_y[roi[1] + (10 if self.match_info else 0)])]

    def hit(self, name, *, roi=None):
        if name == "Lifecycle.Briefing":
            return self.briefing
        if name == "Screen.MatchInfoPanel":
            return self.match_info
        x, y, w, _ = roi
        row_offset = 8 if y > 350 else 0
        if name == "Screen.EnabledBond":
            return (x - 29) // 86 + row_offset in self.enabled
        assert name == "Briefing.MultiIncompleteBadge" and w == 24
        return (x - 77) // 86 + row_offset in self.badges


class RosterTest(unittest.TestCase):
    def setUp(self):
        self.frame = Frame()
        self.original = Mock(return_value=None)
        self.nav = NS(is_multi_roster=lambda f, overlay=False: f.header_dy == 0,
                      read_multi_bonds=self.original, clean=str.strip, MIN_NAME_SCORE=.70,
                      MODE_BY_LABEL={"标准模拟": roster.STANDARD})
        self.static = [str(i) for i in range(18, 26)]
        self.reader = NS(
            mode_records={roster.STANDARD: {"inactiveBondIds": self.static}},
            bonds={str(i): [(str(i), {"isCore": i < 8})] for i in range(26)},
            bosses={"leader": [("boss_3", {}), ("boss_10", {"hidden": True})]})
        self.flow = NS(is_multi_roster=self.nav.is_multi_roster, read_multi_bonds=self.nav.read_multi_bonds)
        roster._install(self.nav, self.flow)

    def read(self, mode=roster.STANDARD):
        return self.nav.read_multi_bonds(self.frame, self.reader, mode_id=mode)

    def test_grouped_rows_and_dynamic_badges(self):
        self.assertTrue(self.nav.is_multi_roster(self.frame))
        self.assertEqual(self.read(), {"completeBonds": [str(i) for i in range(16)],
                                      "incompleteBonds": ["16", "17"],
                                      "staticInactiveBonds": self.static, "bossId": "boss_3"})
        self.original.assert_not_called()
        self.frame = Frame()
        self.frame.header_dy = 0
        self.frame.enabled = set(range(1, 18))
        self.frame.badges = {0}
        self.assertEqual(self.read()["incompleteBonds"], ["0"])

    def test_original_and_overlay_are_preserved(self):
        fn = self.nav.is_multi_roster
        roster._install(self.nav)
        self.assertIs(fn, self.nav.is_multi_roster)
        self.assertFalse(fn(self.frame, overlay=True))
        self.original.return_value = {"legacy": True}
        self.frame = Frame()
        self.frame.header_dy = 0
        self.assertIs(self.read("mode_multi_hard"), self.original.return_value)
        self.assertIs(self.nav.read_multi_bonds(self.frame, self.reader, overlay=True),
                      self.original.return_value)

    def test_all_header_and_mode_checks_required(self):
        for attr, value in (("briefing", False), ("title", "险境模拟"), ("header_dy", 105),
                            ("headings", {}), ("image", NS(shape=(1080, 1920, 3)))):
            self.frame = Frame()
            setattr(self.frame, attr, value)
            self.assertFalse(self.nav.is_multi_roster(self.frame), attr)
            self.assertIsNone(self.read())
        self.frame = Frame()
        self.assertIsNone(self.read("mode_multi_hard"))
        self.assertIsNone(self.read(None))
        self.nav.MODE_BY_LABEL.clear()
        self.assertIsNone(self.read())

    def test_no_guess_for_hidden_ambiguous_or_unknown_leader(self):
        for label in ("", "unknown"):
            self.frame.leader = label
            self.assertIsNone(self.read())
        self.frame.leader = "leader"
        self.reader.bosses["leader"][1][1]["hidden"] = False
        self.assertIsNone(self.read())
        self.reader.bosses["leader"] = [("boss_10", {"hidden": True})]
        self.assertIsNone(self.read())

    def test_missing_duplicate_inactive_or_wrong_group_label(self):
        for invalid in (0, 8, 18, 99):
            self.frame.rows_by_y[282][-1] = invalid
            self.assertIsNone(self.read())
        self.frame = Frame()
        self.frame.rows_by_y[282].append(18)
        self.assertIsNone(self.read())
        self.frame = Frame()
        self.frame.rows_by_y[492].pop()
        self.assertIsNone(self.read())
        self.frame = Frame()
        self.static.pop()
        self.assertIsNone(self.read())

    def test_no_ambiguous_badge_or_missing_emblem(self):
        self.frame.badges.add(0)
        self.assertIsNone(self.read())
        self.frame.badges = {17}
        self.assertIsNone(self.read())

    def test_preimported_overlay_no_mode_caption_and_incompatible_hints(self):
        self.assertIs(self.flow.is_multi_roster, self.nav.is_multi_roster)
        self.assertIs(self.flow.read_multi_bonds, self.nav.read_multi_bonds)
        self.frame.title = ""
        self.frame.briefing = False
        self.frame.match_info = True
        self.frame.header_dy = 200
        self.assertFalse(self.flow.is_multi_roster(self.frame))
        self.assertTrue(self.flow.is_multi_roster(self.frame, overlay=True))
        read = self.flow.read_multi_bonds
        detail = read(self.frame, self.reader, overlay=True)
        self.assertEqual(detail["modeId"], roster.STANDARD)
        self.assertEqual(detail["incompleteBonds"], ["16", "17"])
        self.assertIsNone(read(self.frame, self.reader, overlay=True, mode_id="mode_multi_hard"))
        self.reader.mode_id_hint = "mode_single_18"
        self.assertIsNone(read(self.frame, self.reader, overlay=True))
        self.reader.mode_id_hint = roster.STANDARD
        self.reader.mode_records["mode_multi_ambiguous"] = {"inactiveBondIds": self.static}
        self.assertIsNone(read(self.frame, self.reader, overlay=True))

    def test_overlay_requires_panel_without_briefing_or_difficulty_conflict(self):
        for panel, briefing, caption in ((False, False, ""), (True, True, ""), (True, False, "险境模拟")):
            self.frame = Frame()
            self.frame.title = caption
            self.frame.match_info = panel
            self.frame.briefing = briefing
            self.frame.header_dy = 200
            self.assertFalse(self.flow.is_multi_roster(self.frame, overlay=True))


def native_frames():
    if Path(sys.executable).resolve().parent != KIT / "runtime":
        raise SystemExit("Use the ArkHarness portable Python with --frames")
    sys.path.insert(0, str(KIT))
    os.environ["PATH"] = str(KIT / "runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    import numpy as np
    from PIL import Image
    from maa.custom_recognition import CustomRecognition
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen import flow
    from harness.screen.device.hud import read_json
    from harness.screen.native import Frame as NativeFrame, OfflineController, recognition_data
    from harness.screen.navigation import briefing as nav
    from harness.screen.read import CATALOG, Reader
    from harness.screen.session import run
    from desktop_probe import read_pool

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT / "resource").wait().succeeded
    reader = Reader(CATALOG, read_json(KIT / "calib/slots.json"))
    ctl = OfflineController(np.zeros((720, 1280, 3), dtype=np.uint8))
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, ctl)
    roster.install()

    class Inspect(CustomRecognition):
        overlay = False

        def analyze(self, context, argv):
            frame = NativeFrame(context, argv.image)
            if self.overlay:
                self.pool = read_pool(frame, reader, "matchInfo", reader.read_mode(frame))
                recognition = flow.NavigationRecognition({}, "inspect-info", None, reader)
                result = recognition.panel_result(frame, "inspect-info", (0, 0, 1, 1))
                self.detail = result.detail["inspection"]["match"]["bondRoster"]
                return self.AnalyzeResult((0, 0, 1, 1), {})
            # run_recognition only. Never schedule the Ready/Confirm action pipeline.
            result = frame.node("Briefing.MultiConfirm")
            self.detail = next(recognition_data(result), None)
            if self.detail:
                self.pool = read_pool(frame, reader, "briefing", {})
            return self.AnalyzeResult((0, 0, 1, 1), {})

    inspect = Inspect()
    assert resource.register_custom_recognition("ArkReadScreen", inspect)
    assert resource.register_custom_recognition("ArkBriefing", nav.BriefingRecognition(reader, None, None))
    logs = ROOT / "runs/desktop/joint034-live-01/live"
    paths = [ROOT / ".runtime/trial10/joint034-rq.png", next(logs.rglob("*Briefing.MultiReady.png"))]
    for path in paths:
        with Image.open(path) as image:
            ctl.image = np.asarray(image.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR))[:, :, ::-1].copy()
        inspect.detail = inspect.pool = None
        run(tasker, "ReadScreen")
        detail = inspect.detail
        assert detail and detail["modeId"] == roster.STANDARD and detail["bossId"] == "boss_3", detail
        assert detail["incompleteBonds"] == ["preciShip", "deputShip"]
        assert len(detail["completeBonds"]) == 16 and len(detail["staticInactiveBonds"]) == 8
        mode, scope, disabled = inspect.pool
        assert (mode["modeId"], scope, disabled) == (roster.STANDARD, "full", detail["incompleteBonds"])
        print(path.name, detail)
    for x, y, w, h in ((965, 585, 304, 124), (124, 23, 104, 44), (1034, 362, 220, 43),
                        (185, 342, 315, 42), (706, 492, 80, 28)):
        orig = ctl.image
        ctl.image = orig.copy()
        ctl.image[y:y+h, x:x+w] = 0
        inspect.detail = False
        run(tasker, "ReadScreen")
        assert inspect.detail is None, (x, y)
        ctl.image = orig
    print("Rejected all five masked controls, headers and labels")
    path = ROOT / ".runtime/trial10/joint034-overlay.png"
    with Image.open(path) as image:
        ctl.image = np.asarray(image.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR))[:, :, ::-1].copy()
    inspect.overlay = True
    for hint in (None, roster.STANDARD):
        reader.mode_id_hint = hint
        inspect.detail = inspect.pool = None
        run(tasker, "ReadScreen")
        assert inspect.detail == detail, inspect.detail
        mode, scope, disabled = inspect.pool
        assert (mode["modeId"], scope, disabled) == (roster.STANDARD, "full", detail["incompleteBonds"])
        print(path.name, "mode hint", hint, "full pool", disabled)


if __name__ == "__main__":
    if "--frames" in sys.argv:
        native_frames()
    else:
        unittest.main()
