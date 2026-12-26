"""Zero-funds guard tests. Pass --image <N17 R13 BoardRead.Pick.png> for real OCR."""

import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_funds as funds


class FundsTest(unittest.TestCase):
    def setUp(self):
        self.frame = frame = Mock()
        frame.image = object()
        frame.hit.return_value = True
        frame.roi.return_value = [1185, 514, 33, 27]
        frame.rows.return_value = [Obj(text="0")]
        frame.text.return_value = "0"
        self.round = 13
        self.value = None
        self.argv = Obj(node_name="BoardRead.ReadDetails", image=frame.image)

        class Recognition:
            hud = (13, 0, 0)
            reader = Obj(mode_id_hint="mode_single_17")

            def analyze(self, context, argv):
                return board.screen_integer(frame, "Screen.Funds")

        def read(frame, node, *args, **kwargs):
            return self.round if node == "Round.Number" else self.value

        self.board = board = Obj(BoardReadRecognition=Recognition, screen_integer=read)
        funds._install(board)
        self.rec = Recognition()

    def read(self):
        return self.rec.analyze(None, self.argv)

    def test_verified_zero_is_local_to_read_details(self):
        installed = self.board.screen_integer
        funds._install(self.board)
        self.assertIs(self.board.screen_integer, installed)
        self.assertEqual(self.read(), 0)
        self.assertIsNone(installed(self.frame, "Screen.Funds"))
        checks = self.frame.text.call_args_list
        self.assertEqual(len(checks), 2)
        self.assertNotEqual(checks[0].kwargs["roi"], checks[1].kwargs["roi"])
        self.assertTrue(all(c.kwargs["min_score"] >= .90 for c in checks))

    def test_ordinary_read_takes_precedence(self):
        self.value = 10
        self.assertEqual(self.read(), 10)
        self.frame.text.assert_not_called()

    def test_requires_matching_context(self):
        for hud in (None, (13, 10, 0), (12, 0, 0), (13, None, 0)):
            self.rec.hud = hud
            self.assertIsNone(self.read())
        self.rec.hud = (13, 0, 0)
        self.rec.reader.mode_id_hint = "mode_multi_abyss"
        self.assertIsNone(self.read())
        self.rec.reader.mode_id_hint = "mode_single_17"
        self.argv.node_name = "BoardRead.Pick"
        self.assertIsNone(self.read())
        self.argv.node_name = "BoardRead.ReadDetails"
        self.frame.hit.return_value = False
        self.assertIsNone(self.read())
        self.frame.hit.return_value = True
        self.frame.roi.return_value = [1192, 534, 30, 26]
        self.assertIsNone(self.read())
        self.frame.text.assert_not_called()

    def test_missing_or_conflicting_read_is_not_zero(self):
        for rows in ([], [Obj(text="10")], [Obj(text="0"), Obj(text="1")]):
            self.frame.rows.return_value = rows
            self.assertIsNone(self.read())
        self.frame.rows.return_value = [Obj(text="0")]
        for pair in (["0", ""], ["", "0"], ["0", "10"], ["8", "0"]):
            self.frame.text.side_effect = pair
            self.assertIsNone(self.read())

    def test_exception_does_not_leave_scope_open(self):
        self.frame.text.side_effect = RuntimeError("unavailable")
        with self.assertRaises(RuntimeError):
            self.read()
        self.assertIsNone(self.board.screen_integer(self.frame, "Screen.Funds"))


def replay(path):
    """Exercise the stock board recognizer against one local image, with no input actions."""
    kit = BUNDLE / ".runtime/ark-full/ArkHarness"
    sys.path.insert(0, str(kit))
    os.chdir(kit)
    os.environ.update(PATH=str(kit / "runtime") + os.pathsep + os.environ["PATH"],
                      OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen.board_read import BoardReadRecognition
    from harness.screen.native import OfflineController, completed_data
    from harness.screen.session import SessionRecognizers, run, task_recognition
    from harness.screen.read import Reader, CATALOG
    from desktop_probe import decode_frame

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    controller = OfflineController(decode_frame(path))
    assert controller.set_screenshot_use_raw_size(True) and controller.post_connection().wait().succeeded
    resource = Resource()
    resource.use_cpu()
    assert resource.post_bundle(kit / "resource").wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    tasker.screen_recognizers = SessionRecognizers(resource)
    reader = Reader(CATALOG, json.loads((kit / "calib/slots.json").read_text("utf-8-sig")))
    reader.stage_hint = "act3autochess_m05"
    recognition = BoardReadRecognition(reader, reader.stage_hint, {})
    node = "BoardRead.ReadDetails"

    def check(hud=(13, 0, 0), mode="mode_single_17"):
        recognition.hud = hud
        reader.mode_id_hint = mode
        with task_recognition(tasker, "ArkBoardRead", recognition):
            job = run(tasker, node, {node: {"action": "DoNothing", "timeout": 10,
                                            "pre_delay": 0, "post_delay": 0}})
            return completed_data(job.nodes, node)

    assert check() is None, "Archived baseline no longer reproduces the failure"
    funds.install()
    funds.install()
    result = check()
    assert result and result["name"] == "陨星" and result["id"] == "chess_char_1_17_b", result
    assert check((13, 1, 0)) is None and check((12, 0, 0)) is None
    assert check(mode="mode_multi_abyss") is None
    print("N17 R13 OfflineController: baseline rejected, fixed", result["name"], result["id"],
          "wrong funds, round and mode rejected")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--image":
        replay(Path(sys.argv[2]).resolve())
    else:
        unittest.main()
