"""Desktop handoff and lifecycle tests. No emulator or game connection."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import desktop_probe as probe
import desktop_worker as worker


REQUEST = dict(device="adb", token="127.0.0.1:16384", mode="solo", modeId="mode_single_17",
               session="offline", style="court", round=1, commander="band_bonus")


class LifecycleTests(unittest.TestCase):
    def test_portrait_gate(self):
        for band in (None, "", "band_bonus"):
            result = dict(ready=True, message="整备")
            probe.check_portrait(result, band)
            self.assertEqual(result["ready"], bool(band))
            self.assertEqual(result["commander"], band)
            if not band:
                self.assertIn("指挥官", result["message"])
        result = dict(ready=False, message="地图未识别")
        probe.check_portrait(result, None)
        self.assertEqual(result["message"], "地图未识别")
        probe.check_portrait(result, "band_bonus")
        self.assertFalse(result["ready"])

    def test_worker_requires_verified_commander(self):
        view = {"config": {"modeId": REQUEST["modeId"]}, "match": {"round": 1}}
        worker.check_match(REQUEST, view, "band_bonus", set())
        for wanted, seen in ((None, None), (None, "band_bonus"), ("band_bonus", None)):
            with self.assertRaisesRegex(ValueError, "指挥官"):
                worker.check_match(dict(REQUEST, commander=wanted), view, seen, set())
        with self.assertRaisesRegex(ValueError, "指挥官"):
            worker.launch(dict(REQUEST, commander=None), None, None)

    def test_preserve_settlement(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for outcome, passed, label in (("completed", 14, "已完成"), ("interrupted", 11, "中断"),
                                           ("interrupted", 0, "中断"), ("unknown", None, "未识别")):
                report = worker.Report(folder, REQUEST)
                result = dict(outcome=outcome, passedRounds=passed) if passed is not None else None
                report.observe(dict(decision="match end", round=15, result=result))
                self.assertTrue(report.done)
                report.finish()
                status = json.loads((folder / "status.json").read_text(encoding="utf8"))
                self.assertEqual(status["state"], "done")
                self.assertEqual(status["round"], 15)
                self.assertEqual(status["outcome"], outcome)
                self.assertEqual(status["passedRounds"], passed)
                self.assertIn(label, status["message"])

    @unittest.skipUnless(sys.platform == "win32", "Windows process handles")
    def test_invalid_or_missing_owner_never_launches(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(worker, "ROOT", Path(tmp)), \
                patch.object(worker, "RUNS", Path(tmp)), patch.object(worker, "launch") as launch, \
                patch.object(worker.traceback, "print_exc"):
            for pid in (None, 0, True, os.getpid(), 2**32):
                self.assertEqual(worker.run(dict(REQUEST, ownerPid=pid), Path(tmp)), 2)
            launch.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows process handles")
    def test_owner_process_exit_stops_without_a_marker(self):
        # The stand-in UI simply waits for one byte, then exits normally.
        with tempfile.TemporaryDirectory() as tmp, patch.object(worker, "ROOT", Path(tmp)), \
                patch.object(worker, "RUNS", Path(tmp)), subprocess.Popen(
                    [sys.executable, "-B", "-c", "import sys; sys.stdin.buffer.read(1)"],
                    creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.PIPE) as ui:
            def replay(req, report, guard):
                self.assertFalse(guard.event.is_set())
                ui.communicate(b"q", timeout=5)
                self.assertTrue(guard.event.wait(2))

            try:
                with patch.object(worker, "launch", side_effect=replay) as launch:
                    self.assertEqual(worker.run(dict(REQUEST, ownerPid=ui.pid), Path(tmp)), 0)
                    launch.assert_called_once()
                status = json.loads((Path(tmp) / "status.json").read_text(encoding="utf8"))
                self.assertEqual(status["state"], "stopped")
                self.assertIn("桌面助手已退出", status["message"])
            finally:
                if ui.poll() is None:
                    ui.communicate(b"q", timeout=5)


if __name__ == "__main__":
    unittest.main()
