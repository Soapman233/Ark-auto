"""Offline stop event and worker gate. No game, device or live stop markers."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_stop_channel as channel
import desktop_worker as worker


def request():
    return dict(device="adb", session="offline", token="offline", mode="joint", style="court",
                stopChannel=uuid.uuid4().hex)


class StopChannelTests(unittest.TestCase):
    def test_only_scoped_event_names(self):
        req = request()
        self.assertEqual(channel.event_name(req), "Local\\ArkAuto.Stop.offline." + req["stopChannel"])
        for defect in (dict(session=""), dict(session="../test"), dict(session="a\\x"),
                       dict(stopChannel=None), dict(stopChannel="F"*32), dict(stopChannel="0"*31)):
            with self.assertRaises(ValueError):
                channel.event_name(dict(req, **defect))

    def test_no_launch_if_event_unavailable(self):
        with TemporaryDirectory() as tmp, patch.object(worker, "ROOT", Path(tmp)), \
                patch.object(worker, "launch") as launch, \
                patch.object(channel, "StopChannel", side_effect=OSError("offline test")), \
                patch.object(worker.desktop_control, "claim") as claim:
            import contextlib, io
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(worker.run(request(), Path(tmp)), 2)
            launch.assert_not_called()
            claim.assert_not_called()
            status = json.loads((Path(tmp)/"status.json").read_bytes())
            self.assertEqual(status["state"], "error")

    def test_check_before_disk_and_focus(self):
        with TemporaryDirectory() as tmp, patch.object(worker, "ROOT", Path(tmp)):
            for device in ("pc", "adb"):
                for failure in (False,True):
                    guard = worker.Guard(dict(request(), device=device), Path(tmp))
                    gate = unittest.mock.Mock()
                    guard.stop_channel = gate
                    gate.signaled.return_value = True
                    if failure:
                        gate.signaled.side_effect = OSError("closed")
                    guard.foreground = unittest.mock.Mock()
                    with patch.object(Path, "exists", side_effect=AssertionError("Unexpected disk access")), \
                         self.assertRaisesRegex(RuntimeError, "停止通道" if failure else "已收到停止"):
                        guard.check()
                    guard.foreground.assert_not_called()
                    self.assertTrue(guard.event.is_set())

    def test_signal_arriving_during_owner_probe_vetoes_same_input(self):
        with TemporaryDirectory() as tmp, patch.object(worker, "ROOT", Path(tmp)):
            for device in ("pc", "adb"):
                guard = worker.Guard(dict(request(), device=device), Path(tmp))
                pulse = threading.Event()
                guard.stop_channel = unittest.mock.Mock()
                guard.stop_channel.signaled.side_effect = pulse.is_set
                guard._check_owner = pulse.set
                with self.assertRaisesRegex(RuntimeError, "已收到停止"):
                    guard.check()

    def test_idle_watcher_retires_before_close(self):
        pulse = threading.Event()
        with TemporaryDirectory() as tmp, patch.object(worker, "ROOT", Path(tmp)), \
                patch.object(channel, "StopChannel") as event:
            guard = worker.Guard(request(), Path(tmp))
            gate = event.return_value
            gate.signaled.side_effect = pulse.is_set
            with ExitStack() as resources:
                guard.bind_stop_channel(request(), resources)
                guard.check()
                pulse.set()
                self.assertTrue(guard.event.wait(2))
                self.assertEqual(guard.reason, "已收到停止请求")
            gate.close.assert_called_once_with()

    def test_file_fallback_remains_independent(self):
        with TemporaryDirectory() as tmp, patch.object(worker, "ROOT", Path(tmp)):
            guard = worker.Guard(request(), Path(tmp))
            guard.stop_channel = unittest.mock.Mock()
            guard.stop_channel.signaled.return_value = False
            (Path(tmp)/"STOP").touch()
            with self.assertRaisesRegex(RuntimeError, "已收到停止"):
                guard.check()


def receiver():
    # Invoked by the C# interop test. Signal transport is the production
    # Windows event. A private scratch folder stands in for the session root.
    req = json.loads(sys.stdin.readline())
    with TemporaryDirectory() as tmp, patch.object(worker, "ROOT", Path(tmp)), ExitStack() as resources:
        if req.pop("reportTest", False):
            # Only the device launch and global device lock are replaced.
            # Verify owner identity, event delivery and actual terminal status.
            req.update(mode="joint", style="court", clientVersion="v0.8.0")
            directory = Path(tmp)
            def wait_for_stop(_request, report, guard):
                guard.check()
                report.write("running", "offline")
                print("armed", flush=True)
                assert sys.stdin.readline().strip() == "report"
                assert guard.event.wait(3)
                guard.check()
            with patch.object(worker.desktop_control, "claim"), patch.object(worker, "launch", wait_for_stop):
                code = worker.run(req, directory)
            status = json.loads((directory/"status.json").read_bytes())
            assert code == 0 and status["state"] == "stopped" and status["message"] == "已收到停止请求"
            assert status["session"] == req["session"] and not (directory/"STOP").exists()
            print("stopped", flush=True)
            return
        guard = worker.Guard(req, Path(tmp))
        try:
            guard.bind_stop_channel(req, resources)
        except OSError:
            print("unavailable", flush=True)
            return
        if not guard.event.is_set():
            guard.check()
            print("armed", flush=True)
            if sys.stdin.readline().strip() == "idle":
                assert guard.event.wait(3)
        try:
            guard.check()
        except RuntimeError:
            assert guard.reason == "已收到停止请求"
            assert not any(p.exists() for p in guard.markers)
            print("stopped", flush=True)
            return
        raise AssertionError("Expected a stop before input")


if __name__ == "__main__":
    if sys.argv[1:] == ["--receiver"]:
        receiver()
    else:
        unittest.main()
