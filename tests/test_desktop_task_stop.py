"""Simulate stop requests at the last ArkHarness task boundary. No device."""
from importlib.util import find_spec
import os
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_task_stop as stop


class Guard:
    def __init__(self):
        self.event = Event()
        self.checks = 0

    def check(self):
        self.checks += 1
        if self.event.is_set():
            raise RuntimeError("已收到停止请求")


class TaskStopTests(unittest.TestCase):
    def setUp(self):
        self.original = Mock()
        self.session = NS(_run=self.original)
        self.guard = Guard()
        self.tasker = NS(screen_recognizers=NS())
        stop._install(self.session, self.guard)

    def test_normal_dispatch_is_forwarded_once_even_if_registered_twice(self):
        original = self.session._run
        stop._install(self.session, self.guard)
        self.assertIs(self.session._run, original)
        override = {"Board.Deploy":{"next":["Board.Begin"]}}
        result = self.session._run(self.tasker, "Board.Deploy", override)
        self.assertIs(result, self.original.return_value)
        self.original.assert_called_once_with(self.tasker, "Board.Deploy", override)
        self.assertEqual(self.guard.checks, 1)

    def test_stopped_dispatch_has_no_entry_name_or_override_bypass(self):
        self.guard.event.set()
        for entry in ("Panel.ClosePanel", "Live.Step", "Battle.ReadyBattle", "EquipmentRead.Release"):
            with self.subTest(entry=entry), self.assertRaisesRegex(RuntimeError, "停止"):
                self.session._run(self.tasker, entry, {entry:{"action":"Click"}})
        self.original.assert_not_called()

    def test_recheck_every_submission_and_preserve_inflight_receipt(self):
        events = []
        def drag(*args):
            events.append("TouchDown")
            self.guard.event.set()
            events.append("TouchUp")
            return "receipt"
        self.original.side_effect = drag
        self.assertEqual(self.session._run(self.tasker, "Board.Deploy", None), "receipt")
        with self.assertRaisesRegex(RuntimeError, "停止"):
            self.session._run(self.tasker, "Board.Deploy", None)
        self.assertEqual(events, ["TouchDown","TouchUp"])

    def test_no_retry_on_native_failure(self):
        self.original.side_effect = ValueError("native error")
        with self.assertRaisesRegex(ValueError, "native error"):
            self.session._run(self.tasker, "Panel.ClosePanel", None)
        self.original.assert_called_once()

    def test_old_tasks_and_nested_callbacks_cannot_reuse_a_new_guard(self):
        router = NS()
        for tasker in (self.tasker, router):
            self.session._run(tasker, "Live.Step", None)
        fresh = Guard()
        with self.assertRaises(RuntimeError):
            stop._install(self.session, fresh)
        self.guard.event.set()
        stop._install(self.session, fresh)
        self.original.reset_mock()
        for old in (self.tasker, router, NS(screen_recognizers=self.tasker.screen_recognizers)):
            with self.assertRaisesRegex(RuntimeError, "停止"):
                self.session._run(old, "Live.Step", None)
        self.original.assert_not_called()
        self.session._run(NS(), "Live.Step", None)
        self.original.assert_called_once()
        self.assertEqual(fresh.checks, 1)


@unittest.skipUnless((KIT/"harness/screen/session.py").is_file() and find_spec("maa"),
                     "Requires local ArkHarness and MaaFramework Python bindings")
class HarnessStopTests(unittest.TestCase):
    def setUp(self):
        from harness.screen import session
        self.session = session
        self.guard = Guard()
        self.enterContext(patch.object(session, "_run", session._run))
        stop.install(self.guard)

    def test_ordinary_and_nested_job_submission(self):
        detail = NS(nodes=[NS(name="Complete")], status=NS(succeeded=True))
        job = NS(wait=lambda:NS(succeeded=True, get=lambda:detail))
        tasker = NS(post_task=Mock(return_value=job))
        ctx = NS(run_task=Mock(return_value=detail))
        nested = self.session._NestedTasks(ctx, None)
        for target in (tasker, nested):
            self.assertTrue(self.session.run(target, "Panel.ClosePanel").finished("Complete"))
        self.guard.event.set()
        for target in (tasker, nested):
            with self.assertRaisesRegex(RuntimeError, "停止"):
                self.session.run(target, "Panel.ClosePanel")
        tasker.post_task.assert_called_once_with("Panel.ClosePanel")
        ctx.run_task.assert_called_once_with("Panel.ClosePanel", None)

    def test_stop_while_binding_facing_and_sequence_finally(self):
        guard = self.guard
        pending = NS(active=None)
        class Bindings:
            _recognizers = {"ArkPendingFacing":pending}
            sequence = NS(active=None)
            @property
            def pending_facing(self):
                return (object(), {"target":[0,0]})
            @pending_facing.setter
            def pending_facing(self, value):
                guard.event.set()
        tasker = NS(screen_recognizers=Bindings(), post_task=Mock())
        with self.assertRaisesRegex(RuntimeError, "停止"):
            self.session.run(tasker, "Board.Deploy")
        self.assertIsNone(pending.active)
        with self.assertRaisesRegex(RuntimeError, "停止"):
            self.session.run_sequence(tasker, [Mock()], name="Layout.DeploySequence")
        self.assertIsNone(tasker.screen_recognizers.sequence.active)
        tasker.post_task.assert_not_called()

    def test_original_graceful_stop_still_drains_touch_and_swipe(self):
        from harness.screen.device.stopper import GracefulStop
        for kind, finish in (("TouchDown","TouchUp"),("Swipe","Swipe")):
            with self.subTest(kind=kind):
                events = []
                router = NS(post_stop=lambda:events.append("router"))
                tasker = NS(screen_recognizers=NS(router=router), post_stop=lambda:events.append("device"))
                watcher = GracefulStop(tasker)
                ctx = NS(get_node_data=lambda name:dict(action=dict(type=kind, param=dict(contact=0))))
                watcher.on_raw_notification(ctx,"Node.Action.Starting",dict(name="Test",action_id=1))
                self.guard.event.set()
                def release(idle, timeout):
                    self.assertFalse(idle())
                    events.append(finish)
                    watcher.on_raw_notification(ctx,"Node.Action.Succeeded",
                        dict(action_id=1, action_details=dict(action=finish, detail=dict(contact=0))))
                    self.assertTrue(idle())
                    return True
                with patch.object(watcher.changed, "wait_for", release):
                    watcher.watch(self.guard.event)
                self.assertEqual(events, [finish,"device","router"])


if __name__ == "__main__":
    unittest.main()
