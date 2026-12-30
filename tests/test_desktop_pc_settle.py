"""Offline PC input timing. No controller or framework installation required."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP/"tools"))
import desktop_pc_settle as settle
from desktop_ready_dispatch import window_checks


class Controller:
    def __init__(self):
        self.held = set()
        self.image = NS(size=10)
        self.ok = True

    def touch_down(self, pointer, *args):
        self.held.add(pointer)
        return self.ok

    def touch_move(self, pointer, *args):
        return self.ok

    def touch_up(self, pointer):
        self.held.discard(pointer)
        return self.ok

    def key_down(self, key):
        return self.ok

    key_up = key_down

    def click(self, *args):
        return self.touch_down(0) and self.touch_up(0)

    def inactive(self):
        return True

    def screencap(self):
        return self.image


class SettleTests(unittest.TestCase):
    mode = "mode_multi_abyss"

    def setUp(self):
        self.now = 0
        timer = patch.object(settle, "perf_counter_ns", side_effect=lambda: self.now)
        timer.start()
        self.addCleanup(timer.stop)
        self.node = dict(action=dict(type="DoNothing"), pre_delay=0, post_delay=800, repeat=1)
        self.c = Controller()
        self.s = NS(desktop_pc_controller=self.c, desktop_dispatch_required=True,
                    resource=NS(get_node_data=lambda name: self.node))
        self.live = self.s.desktop_wait_owner = NS(
            controller=self.c, tasker=NS(screen_recognizers=self.s), guard=NS(pc=True),
            state=NS(game=1, round=9, mode_id=self.mode, stage_id="map", clock_round=9),
            observed=dict(config=dict(modeId=self.mode), match=dict(stageId="map", round=9),
                          self=dict(canReady=True)),
            facts=dict(screen="preparation"), req=dict(mode="joint", device="pc"))
        settle.install(self.live)

    def advance(self, ms):
        self.now += ms * 1_000_000

    def plan(self, options=None):
        return settle.prepare(self.s, options if options is not None else {}, 9, self.mode)

    def test_release_to_first_capture(self):
        for ms in (0, 1, 440, 799, 800, 2036, 215001):
            with self.subTest(ms=ms):
                self.c.touch_down(0)
                self.advance(3000)
                self.c.touch_move(0)
                self.c.touch_up(0)
                self.advance(ms)
                self.now += 999999
                options = {}
                p = self.plan(options)
                if ms in (0, 215001):
                    self.assertIsNone(p)
                    self.assertEqual(options, {})
                    continue
                delay = max(0, 800-ms)
                self.assertEqual(options, {settle.ENTRY: dict(post_delay=delay)})
                self.assertEqual(self.node["post_delay"], 800)
                self.assertIsNone(self.plan())
                self.advance(delay)
                self.c.screencap()
                self.advance(60)
                self.c.screencap()
                p.check(self.s)
                self.assertEqual(p.data, dict(input="touch", priorMs=ms, postDelayMs=delay,
                                              firstCaptureMs=delay))
                p.close()
                with self.assertRaises(RuntimeError):
                    p.check(self.s)

    def test_key_and_wrapper_restore(self):
        self.c.key_down(67)
        self.c.key_up(67)
        self.advance(800)
        p = self.plan()
        self.assertEqual(p.data["input"], "key")
        hooks = dict(vars(self.c))
        with window_checks(self.c, NS(relay=None)):
            self.c.screencap()
            p.check(self.s)
            self.c.click()
            with self.assertRaises(RuntimeError):
                p.check(self.s)
            p.consumed = True
            p.check(self.s)
        self.assertEqual(vars(self.c), hooks)
        p.close()
        self.advance(120)
        self.assertEqual(self.plan().data["priorMs"], 120)

    def test_unpaired_or_failed(self):
        c = self.c
        for action in (lambda: c.touch_move(0), lambda: c.touch_up(0), c.inactive,
                       lambda: (c.key_down(1), c.key_up(2)),
                       lambda: (c.touch_down(0), c.touch_down(0), c.touch_up(0)),
                       lambda: (c.touch_down(1), c.touch_up(1)),
                       lambda: (c.touch_down(0), setattr(c, "ok", False), c.touch_up(0))):
            c.click()
            action()
            self.advance(800)
            self.assertIsNone(self.plan())

    def test_reconnect_round_change_or_rebind(self):
        for attr, new in (("game", 3), ("round", 10), ("stage_id", "other"), ("mode_id", "other")):
            self.c.click()
            self.advance(800)
            with patch.object(self.live.state, attr, new):
                self.assertIsNone(self.plan())
        self.live._desktop_ready_epoch = 3
        self.assertIsNone(self.plan())
        self.c.click()
        self.advance(800)
        self.live.state.reconnecting = True
        self.assertIsNone(self.plan())
        self.live.state.reconnecting = False
        settle.install(self.live)
        self.assertIsNone(self.plan())

    def test_no_binding_or_foreign_resource(self):
        self.assertIsNone(self.plan())
        self.c.click()
        self.advance(800)
        for obj, name, val in ((self.live, "controller", Controller()), (self.s, "desktop_wait_owner", None),
                               (self.s, "desktop_dispatch_required", False), (self.live.guard, "pc", False),
                               (self.live.state, "clock_round", 8), (self.c, "held", {0}),
                               (self.c, "touch_move", lambda: None)):
            with patch.object(obj, name, val):
                self.assertIsNone(self.plan())
        for row, change in ((self.node, dict(repeat=2)), (self.node, dict(action=dict(type="Click"))),
                            (self.node, dict(post_delay=700)), (self.live.req, dict(device="adb")),
                            (self.live.req, dict(mode="solo")), (self.live.facts, dict(screen="battle")),
                            (self.live.observed["match"], dict(round=8)),
                            (self.live.observed["self"], dict(canReady=False))):
            with patch.dict(row, change):
                self.assertIsNone(self.plan())
        options = {settle.ENTRY: dict(post_delay=450)}
        self.assertIsNone(self.plan(options))
        self.assertEqual(options[settle.ENTRY]["post_delay"], 450)

    def test_failed_capture_cannot_be_replaced(self):
        for result in (None, NS(size=0), RuntimeError("capture")):
            self.c.click()
            self.advance(900)
            p = self.plan()
            with patch.object(p.tracker, "original_capture", side_effect=[result]):
                if isinstance(result, Exception):
                    with self.assertRaises(RuntimeError):
                        self.c.screencap()
                else:
                    self.c.screencap()
            self.c.screencap()
            self.assertNotIn("firstCaptureMs", p.data)
            with self.assertRaises(RuntimeError):
                p.check(self.s)
            p.close()

    def test_slow_early_capture_and_changed_input(self):
        self.c.click()
        self.advance(440)
        p = self.plan()
        self.advance(359)
        with patch.object(p.tracker, "original_capture",
                          side_effect=lambda: self.advance(100) or self.c.image):
            self.c.screencap()
        self.assertEqual(p.data["firstCaptureMs"], 359)
        with self.assertRaises(RuntimeError):
            p.check(self.s)
        p.close()
        p = self.plan()
        self.c.inactive()
        self.c.screencap()
        with self.assertRaises(RuntimeError):
            p.check(self.s)

    def test_strict_evidence(self):
        record = dict(input="touch", priorMs=799, postDelayMs=1, firstCaptureMs=1)
        self.assertTrue(settle.valid(record))
        for change in (dict(input="unknown"), dict(priorMs=0), dict(priorMs=215001),
                       dict(postDelayMs=True), dict(firstCaptureMs=1.0), dict(firstCaptureMs=0),
                       dict(extra=0), dict(postDelayMs=0), dict(firstCaptureMs=215001)):
            self.assertFalse(settle.valid(dict(record, **change)))

    def test_ordering_keeps_unknown_or_overridden_resources(self):
        for supplied in ({}, {"Shop.RefreshText": dict(roi=[1, 2, 3, 4])}):
            options = supplied.copy()
            self.assertFalse(settle.order_checks(self.s, options))
            self.assertEqual(options, supplied)
        self.s.resource.get_node_data = lambda name: dict(enabled=True, inverse=False, recognition={})
        self.assertFalse(settle.order_checks(self.s, {}))

    def test_no_reordering_for_unbound_sessions(self):
        def unexpected(name):
            self.fail("must not read resources")
        self.s.resource.get_node_data = unexpected
        for owner, field, bad in ((self.live.guard, "pc", False), (self.s, "desktop_dispatch_required", False),
                                  (self.s, "desktop_wait_owner", NS()), (self.s, "desktop_pc_controller", NS()),
                                  (self.s, "desktop_pc_inputs", None)):
            with patch.object(owner, field, bad):
                self.assertFalse(settle.order_checks(self.s, {}))
        for key, value in (("device", "adb"), ("mode", "solo")):
            with patch.dict(self.live.req, {key: value}):
                self.assertFalse(settle.order_checks(self.s, {}))
        for name in settle._PROFILE:
            self.assertFalse(settle.order_checks(self.s, {name: {}}))


def native():
    """Exercise both true and false branches against the packaged PC resources."""
    kit = APP / ".runtime/ark-full/ArkHarness"
    os.environ["PATH"] = str(kit / "runtime") + os.pathsep + os.environ["PATH"]
    sys.path.insert(0, str(kit))
    os.chdir(kit)
    sys.argv = sys.argv[:1]
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen.native import OfflineController
    from harness.screen.session import SessionRecognizers, run_sequence
    from desktop_text import warm_joint

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    for layer in ("resource", "resource_pc", "resource_pc_keys"):
        assert resource.post_bundle(kit/layer).wait().succeeded
    ctrl = OfflineController(np.zeros((720, 1280, 3), np.uint8))
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port = Tasker()
    assert port.bind(resource, ctrl)
    port.screen_recognizers = SessionRecognizers(resource)
    warm_joint(port, pc=True)
    mock = SettleTests()
    mock.setUp()
    try:
        mock.s.resource = resource
        options = {}
        assert settle.order_checks(mock.s, options)
    finally:
        mock.doCleanups()

    def draw(labels):
        canvas = Image.new("RGB", (1280, 720), "#14212d")
        painter = ImageDraw.Draw(canvas)
        for name, text, size in labels:
            x, y, w, h = resource.get_node_data(name)["recognition"]["param"]["roi"]
            font = ImageFont.truetype("msyh.ttc", size)
            painter.text((x+w//2, y+h//2), text, fill="white", font=font, anchor="mm")
        return np.asarray(canvas)[:, :, ::-1].copy()

    def check(tasks):
        hud = [("Rest.Text", "休息一下", 18), ("Prep.ReadyText", "准备就绪", 23)]
        panel = [("Command.View", "查看", 19), ("Command.Title", "【指挥官】", 19)]
        shop = [("Shop.RefreshText", "刷新", 22)]
        confirm = [("Shop.ConfirmLevelText", "确认升级", 27)]
        for node, left, right in (("Screen.CommandDetails", hud, panel), ("Scene.Obstruction", shop, confirm)):
            for a, b in ((False, False), (True, False), (False, True), (True, True)):
                frame = draw((left if a else []) + (right if b else []))
                original = tasks.context.clone().run_recognition(node, frame)
                updated = tasks.context.clone().run_recognition(node, frame, options)
                assert original and updated
                print(node, a, b, original.hit, updated.hit, original.box, updated.box)
                assert original.hit is updated.hit is (a and b)
                assert not original.hit or list(original.box) == list(updated.box)
                assert tasks.context.get_node_data(node)["recognition"] == resource.get_node_data(node)["recognition"]
    run_sequence(port, [check], name="ArkAuto.PcReadyOrder")


if __name__ == "__main__":
    native() if "--native" in sys.argv else unittest.main()
