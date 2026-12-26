"""No device access. --frames checks stored board and detail captures separately."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(ROOT / "tools"))
import desktop_rank as rank


class RankTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(row=9, col=8, occupied=True, p_empty=.0001, operator="甲", confidence=.92,
                        tier=4, gold=False, tier_confidence=.9999, dir="RIGHT", dir_confidence=1)
        self.detail = dict(name="甲", id=None, baseId="a", candidateIds=["a", "b"])
        self.reader = NS(mode_id_hint="mode_multi_funny", mode_records={"mode_multi_funny": {"stages": ["m"]}},
                         chess_detail_expected="甲", shop_names={"甲": [
                             ("chess", "a", dict(tier=4, isGolden=False, baseId="a", status={"level": 1})),
                             ("chess", "b", dict(tier=4, isGolden=True, baseId="a", status={"level": 60}))]})
        self.frame = Mock()
        self.name, self.original = NS(text="甲", score=.98), NS(text="10", score=.926)
        self.frame.rows.side_effect = lambda node, **kw: [self.name if node == "Board.CarriedName" else self.original]
        self.field = NS(recognizer=Mock(), field_rows=Mock(return_value=[self.row]), clean=str.strip)
        self.tile = (9, 8)
        self.result = NS(detail=self.detail, box=(0, 0, 1, 1))

        class Board:
            def analyze(obj, ctx, argv):
                return (904, 439, 1, 1) if argv.custom_recognition_param == '"pick"' else self.result

            def AnalyzeResult(obj, box, detail):
                return NS(box=box, detail=detail)

        self.rec = Board()
        vars(self.rec).update(tile=self.tile, hud=(9, 12, 1), reader=self.reader, field="normal",
                              points={self.tile: (904, 439)}, facings={self.tile: "RIGHT"}, stage="m",
                              summons=set(), uncertain_tiles=set(), allow_missing=False)
        board = NS(BoardReadRecognition=Board, Frame=Mock(return_value=self.frame))
        rank._install(board, self.field)
        rank._install(board, self.field)

    def run_step(self, kind, task=1):
        return self.rec.analyze(None, NS(custom_recognition_param=json.dumps(kind), image=Mock(),
                                         task_detail=NS(task_id=task)))

    def test_reject_pick_from_another_task_even_with_same_hud(self):
        self.run_step("pick",task=17)
        self.assertIs(self.run_step("read",task=18),self.result)
        self.assertIs(self.run_step("read",task=17),self.result)
        self.field.field_rows.assert_not_called()

    def test_correct_level_required_for_both_variants(self):
        for gold, masked, exact in ((False, 1, "a"), (True, 60, "b"), (False, 60, None),
                                    (True, 1, None), (False, None, None), (True, 10, None)):
            self.row["gold"] = gold
            self.run_step("pick")
            with patch.object(rank, "_level", return_value=masked):
                result = self.run_step("read")
            self.assertEqual(result.detail["id"], exact)
            if exact:
                self.assertEqual(result.detail["candidateIds"], [exact])
                self.assertEqual(result.detail["rankProof"]["level"], masked)
            self.assertIs(self.run_step("read"), self.result)

    def test_no_rank_guess_from_unknown_or_conflicting_evidence(self):
        for key, val in (("gold", None), ("tier", 3), ("row", 8), ("operator", "乙"),
                         ("confidence", .89), ("tier_confidence", .98), ("dir", "LEFT"),
                         ("dir_confidence", None), ("occupied", False), ("p_empty", .1)):
            changed = {**self.row, key: val}
            self.assertIsNone(rank._variant(self.reader, self.detail, changed, self.tile, "RIGHT"), key)
        self.reader.shop_names["甲"][1][2]["status"]["level"] = 1
        self.assertIsNone(rank._variant(self.reader, self.detail, self.row, self.tile, "RIGHT"))

    def test_stale_missing_and_changed_pick(self):
        self.assertIs(self.run_step("read"), self.result)
        for key, changed in (("tile", (10, 8)), ("hud", (10, 12, 1)), ("stage", "other")):
            self.run_step("pick")
            with patch.object(self.rec, key, changed):
                self.assertIs(self.run_step("read"), self.result)
        with patch.object(rank, "monotonic", side_effect=[1, 3.1]):
            self.run_step("pick")
            self.assertIs(self.run_step("read"), self.result)
        for target, key, value in ((self.reader, "mode_id_hint", "mode_single_17"),
                                   (self.rec, "allow_missing", True), (self.rec, "field", "bossRight"),
                                   (self.rec, "summons", {self.tile}), (self.rec, "uncertain_tiles", {self.tile})):
            with patch.object(target, key, value):
                self.run_step("pick")
                self.assertIs(self.run_step("read"), self.result)
        self.field.field_rows.assert_not_called()

    def test_never_override_native_exact_or_dismiss_conflicting_ocr(self):
        self.detail["id"] = "b"
        self.run_step("pick")
        self.assertIs(self.run_step("read"), self.result)
        self.field.field_rows.assert_not_called()
        self.detail["id"] = None
        with patch.object(rank, "_level", return_value=1) as alternate:
            for sample, key, value in ((self.name, "text", "乙"), (self.name, "score", .7),
                                       (self.original, "text", "60"), (self.original, "score", .99)):
                self.run_step("pick")
                with patch.object(sample, key, value):
                    self.assertIs(self.run_step("read"), self.result)
            alternate.assert_not_called()


def replay():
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
    from harness.screen.board import field
    from harness.screen.board_read import board_points
    from harness.screen.deploy import deployment_tiles, read_board
    from harness.screen.device.hud import read_json
    from harness.screen.native import Frame, OfflineController
    from harness.screen.read import CATALOG, Reader
    from harness.screen.session import run

    def image(name):
        with Image.open(ROOT / f".runtime/trial10/joint034-{name}.png") as source:
            rgb = source.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR)
            return np.asarray(rgb)[:, :, ::-1].copy()

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT / "resource").wait().succeeded
    reader = Reader(CATALOG, read_json(KIT / "calib/slots.json"))
    board = read_board(KIT / "calib/board.m01.json")
    stage, tile = board["stageId"], (9, 8)
    a, b = "chess_char_4_05_a", "chess_char_4_05_b"
    unresolved = dict(name="温蒂", id=None, baseId=a, candidateIds=[a, b])
    for name in ("clear", "r9late", "9mid", "err7"):
        view = "normal" if name in ("clear", "r9late") else "shopExpanded"
        points = board_points(board, deployment_tiles(reader.stages[stage], "normal"), view=view)
        rows = field.field_rows(field.recognizer(), image(name), stage, {tile: points[tile]}, {}, all_points=True)
        assert len(rows) == 1 and rank._variant(reader, unresolved, rows[0], tile, "RIGHT") == (a, {1: a, 60: b})
        print(name, "field evidence only", rows[0]["confidence"], rows[0]["tier_confidence"])

    class Inspect(CustomRecognition):
        def analyze(self, context, argv):
            self.level = rank._level(Frame(context, argv.image))
            return self.AnalyzeResult((0, 0, 1, 1), {})

    probe = Inspect()
    assert resource.register_custom_recognition("ArkReadScreen", probe)
    ctl = OfflineController(np.zeros((720, 1280, 3), dtype=np.uint8))
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, ctl)
    for name, expected in (("game5", 1), ("buy", 55), ("f", 50)):
        ctl.image = image(name)
        probe.level = None
        run(tasker, "ReadScreen")
        assert probe.level == expected
        print(name, "separate detail evidence only", probe.level)
    ctl.image = image("game5")
    ctl.image[220:240, 144:148] = 255  # A second mark must veto a single level 1.
    probe.level = False
    run(tasker, "ReadScreen")
    assert probe.level is not False and probe.level not in (1, 60), probe.level
    print("additional stroke rejected for both variants", probe.level)


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        replay()
    else:
        unittest.main()
