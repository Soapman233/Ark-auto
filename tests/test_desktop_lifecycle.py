"""Desktop handoff and lifecycle tests. No emulator or game connection."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_control as control
import desktop_probe as probe
import desktop_worker as worker


REQUEST = dict(device="adb", token="127.0.0.1:16384", mode="solo", modeId="mode_single_17",
               session="offline", style="court", round=1, commander="band_bonus")


class LifecycleTests(unittest.TestCase):
    def test_phase_entry_rechecks_stop_before_dispatch(self):
        calls = []

        class Sink:
            def io_phase_entry(self, entry, override=None):
                calls.append((entry, override))

        class Session(worker.DesktopLive, Sink):
            pass

        with tempfile.TemporaryDirectory() as home:
            directory = Path(home)
            session = Session()
            session.facts = {}
            session.guard = worker.Guard(REQUEST, directory)
            session.guard.markers = (directory / "STOP",)
            session.io_phase_entry("Shop.EnterExpanded")
            (directory / "STOP").touch()
            for task in ("Shop.EnterExpanded", "Draft.MultiPhase", "Joint.Wait"):
                with self.subTest(task=task), self.assertRaisesRegex(RuntimeError, "停止"):
                    session.io_phase_entry(task)
            self.assertEqual(calls, [("Shop.EnterExpanded", None)])

    def test_supply_stop_race_preserves_original_handoff_without_credit(self):
        peer = "道具补给由队友决策中，已占 2 格，余 15 秒。尚未验证本人确认页，请接手"
        unknown = "道具补给未核实本人回合，未点击，请手动接手选择并确认到账"
        stop = "已收到停止请求"
        for device,mode,reason,logged in (("adb","joint",peer,True), ("adb","joint",unknown,False),
                                          ("adb","joint","",False), ("adb","solo",peer,True),
                                          ("pc","joint",peer,True)):
            def replay(req, report, guard):
                guard.reason = stop
                if logged:
                    report.observe(dict(screen="equipmentSelection",decision="stop",error=reason))
                raise RuntimeError(stop if logged or not reason else reason)
            with self.subTest(device=device,mode=mode,reason=reason), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(worker.Guard, "check"), patch.object(worker.Guard, "watch_owner"), \
                    patch.object(worker.desktop_control,"claim"), patch.object(worker,"launch",side_effect=replay):
                self.assertEqual(worker.run(dict(REQUEST,device=device,mode=mode),Path(tmp)),0)
                row=json.loads((Path(tmp)/"status.json").read_bytes())
                preserve = device=="adb" and mode=="joint" and reason
                self.assertEqual(row["state"],"stopped")
                self.assertEqual(row["message"],reason if preserve else stop)
                self.assertEqual(row.get("stopReason"),stop if preserve else None)
                self.assertFalse(row.get("supplyHandoffs"))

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
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,LOCALAPPDATA=tmp), \
                patch.object(worker, "ROOT", Path(tmp)), \
                patch.object(worker, "RUNS", Path(tmp)), patch.object(worker, "launch") as launch, \
                patch.object(worker.traceback, "print_exc"):
            for pid in (None, 0, True, os.getpid(), 2**32):
                self.assertEqual(worker.run(dict(REQUEST, ownerPid=pid), Path(tmp)), 2)
            launch.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows process handles")
    def test_owner_creation_time_must_match_the_open_process(self):
        import _winapi
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,LOCALAPPDATA=tmp), \
                patch.object(worker,"ROOT",Path(tmp)), patch.object(worker,"RUNS",Path(tmp)), \
                patch.object(worker,"launch") as launch, patch.object(worker.traceback,"print_exc"):
            owner = os.getppid()
            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE | 0x1000, False, owner)
            try:
                created = control.created_at(handle)
            finally:
                _winapi.CloseHandle(handle)
            for value in (None, True, str(created), created-1, created+1, 0, float(created)):
                req = dict(REQUEST,ownerPid=owner,ownerCreatedUtcFileTime=value)
                with self.subTest(value=value):
                    self.assertEqual(worker.run(req,Path(tmp)),2)
            with patch.object(control,"created_at",side_effect=PermissionError):
                self.assertEqual(worker.run(dict(REQUEST,ownerPid=owner,ownerCreatedUtcFileTime=created),Path(tmp)),2)
            launch.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows file handles")
    def test_existing_legacy_lock_or_other_package_prevents_launch(self):
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,LOCALAPPDATA=tmp):
            root = Path(tmp)/"client"
            home = Path(tmp)/"ArkAuto"
            runs = root/"runs/desktop"
            runs.mkdir(parents=True)
            home.mkdir()
            other = Path(tmp)/"another-package"
            old_runs = other/"runs/desktop"
            old_runs.mkdir(parents=True)
            old_lock = home/"packs"/("A"*16)/"runs/desktop/worker.lock"
            old_lock.parent.mkdir(parents=True)
            with control.exclusive(old_lock), ExitStack() as stack:
                with self.assertRaisesRegex(RuntimeError, "另一任务"):
                    control.claim(stack,runs,root)
            with ExitStack() as first:
                control.claim(first,old_runs,other)
                with ExitStack() as second, self.assertRaisesRegex(RuntimeError,"另一任务"):
                    control.claim(second,runs,root)
            # Locks disappear with the handles even though their files remain.
            with ExitStack() as retry:
                control.claim(retry,runs,root)
                self.assertTrue((home/"worker.lock").is_file())

    @unittest.skipUnless(sys.platform == "win32", "Windows process handles")
    def test_input_gate_stops_on_ui_exit_without_watchdog_poll(self):
        with subprocess.Popen([sys.executable, "-B", "-c", "import sys; sys.stdin.buffer.read(1)"],
                              creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.PIPE) as ui:
            guard = worker.Guard(REQUEST, Path("."))
            guard.markers = ()
            try:
                with patch.object(guard, "watch", return_value=None), \
                        guard.watch_owner(ui.pid, control.created_at(int(ui._handle))):
                    guard.check()
                    ui.communicate(b"q", timeout=5)
                    self.assertFalse(guard.event.is_set())
                    with self.assertRaisesRegex(RuntimeError, "桌面助手已退出"):
                        guard.check()
                    self.assertTrue(guard.event.is_set())
            finally:
                if ui.poll() is None:
                    ui.communicate(b"q", timeout=5)

    @unittest.skipUnless(sys.platform == "win32", "Windows process handles")
    def test_owner_query_error_latches_stop_and_never_reuses_closed_handle(self):
        import _winapi
        guard = worker.Guard(REQUEST, Path("."))
        guard.markers = ()
        guard.check()  # Standalone offline checks have no owner.
        with patch.object(_winapi, "OpenProcess", return_value=99), \
                patch.object(control, "created_at", return_value=42), \
                patch.object(_winapi, "CloseHandle") as close, \
                patch.object(_winapi, "WaitForSingleObject", side_effect=[_winapi.WAIT_TIMEOUT, OSError()]) as wait, \
                patch.object(guard, "watch", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "无法核对桌面助手状态"):
                with guard.watch_owner(os.getppid(), 42):
                    guard.check()
            close.assert_called_once_with(99)
            guard._check_owner()
            with self.assertRaisesRegex(RuntimeError, "无法核对桌面助手状态"):
                guard.check()
            self.assertEqual(wait.call_count, 2)

    @unittest.skipUnless(sys.platform == "win32", "Windows process handles")
    def test_owner_teardown_drains_concurrent_input_check_before_closing(self):
        import _winapi
        guard = worker.Guard(REQUEST, Path("."))
        guard.markers = ()
        started = threading.Event()
        calls = []

        def query(handle, timeout):
            calls.append(("wait", handle, timeout))
            if len(calls) == 2:
                started.set()
                if guard.event.wait(3):
                    calls.append("drained")
            return _winapi.WAIT_TIMEOUT

        def attempt():
            try:
                guard.check()
                calls.append("input")
            except RuntimeError:
                pass

        with patch.object(_winapi, "OpenProcess", return_value=99), \
                patch.object(control, "created_at", return_value=42), \
                patch.object(_winapi, "CloseHandle", side_effect=lambda h: calls.append(("close", h))), \
                patch.object(_winapi, "WaitForSingleObject", side_effect=query), \
                patch.object(guard, "watch", return_value=None):
            with guard.watch_owner(os.getppid(), 42):
                thread = threading.Thread(target=attempt)
                thread.start()
                self.assertTrue(started.wait(3))
            thread.join(3)
            self.assertFalse(thread.is_alive())
            guard._check_owner()
            self.assertEqual(calls, [("wait", 99, 0), ("wait", 99, 0), "drained", ("close", 99)])

    @unittest.skipUnless(sys.platform == "win32", "Windows process handles")
    def test_owner_process_exit_stops_without_a_marker(self):
        # The stand-in UI simply waits for one byte, then exits normally.
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,LOCALAPPDATA=tmp), \
                patch.object(worker, "ROOT", Path(tmp)), \
                patch.object(worker, "RUNS", Path(tmp)), subprocess.Popen(
                    [sys.executable, "-B", "-c", "import sys; sys.stdin.buffer.read(1)"],
                    creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.PIPE) as ui:
            def replay(req, report, guard):
                self.assertFalse(guard.event.is_set())
                ui.communicate(b"q", timeout=5)
                self.assertTrue(guard.event.wait(2))

            try:
                with patch.object(worker, "launch", side_effect=replay) as launch:
                    req = dict(REQUEST,ownerPid=ui.pid,ownerCreatedUtcFileTime=control.created_at(int(ui._handle)))
                    self.assertEqual(worker.run(req, Path(tmp)), 0)
                    launch.assert_called_once()
                status = json.loads((Path(tmp) / "status.json").read_text(encoding="utf8"))
                self.assertEqual(status["state"], "stopped")
                self.assertIn("桌面助手已退出", status["message"])
            finally:
                if ui.poll() is None:
                    ui.communicate(b"q", timeout=5)


if __name__ == "__main__":
    unittest.main()
