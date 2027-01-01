"""Offline PC input timing and PC/ADB recognition ordering. No device required."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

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
        for name in settle._PROFILE + settle._DIRECTION:
            self.assertFalse(settle.order_checks(self.s, {name: {}}))

    def test_adb_rejects_unbound_or_overridden_orders(self):
        session = NS(desktop_dispatch_required=True, resource=NS(get_node_data=lambda _: self.fail("unexpected read")))
        live = session.desktop_wait_owner = NS(tasker=NS(screen_recognizers=session), guard=NS(pc=False),
                                                req=dict(mode="joint", device="adb"))
        for owner, name, value in (
                (live.guard, "pc", True), (session, "desktop_wait_owner", None),
                (session, "desktop_dispatch_required", False), (session, "desktop_pc_controller", self.c),
                (session, "desktop_pc_inputs", self.s.desktop_pc_inputs), (live.tasker, "screen_recognizers", NS())):
            with patch.object(owner, name, value, create=True):
                self.assertFalse(settle.order_checks(session, {}))
        for name, value in (("mode", "solo"), ("device", "pc")):
            with patch.dict(live.req, {name: value}):
                self.assertFalse(settle.order_checks(session, {}))
        for name in settle._ADB_PROFILE:
            options = {name: {}}
            self.assertFalse(settle.order_checks(session, options))
            self.assertEqual(options, {name: {}})

    def test_prep_reuse_requires_same_task_pixels_config_and_step(self):
        task = NS(task_id=91, entry=settle.ENTRY)
        resource = NS(hash="first")
        hits = {"Battle.ReadyOnce": 0, "Battle.ClickReady": 0}
        context = NS(_handle=17, tasker=NS(resource=resource), get_hit_count=hits.get)
        image = NS(shape=(720, 1280, 3), dtype=NS(name="uint8"), tobytes=lambda: b"input")
        argv = NS(custom_recognition_name="ArkNavigation", node_name="Battle.RememberRound",
                  task_detail=task, image=image)
        hud = NS(context=context, image=image, hit=Mock(side_effect=lambda n: n=="Shop.ExpandText"))
        def check(expected):
            hud.hit.reset_mock()
            self.assertIs(settle.board_visible(hud, argv, key), expected)
            hud.hit.assert_called_once_with("Shop.ExpandText" if expected else "Scene.BoardVisible")
        with patch("desktop_pc_timer._profile", return_value=({}, settle._HUD_HASHES[0])) as profile:
            key = settle._identity(context, argv, argv.node_name)
            self.assertIsNotNone(key)
            check(True)
            for obj, name, other in (
                    (task, "task_id", 92), (task, "entry", "Battle.WaitBattle"),
                    (context, "_handle", 18), (resource, "hash", "second"),
                    (argv, "node_name", "Rest.Active"), (argv, "custom_recognition_name", "other"),
                    (image, "tobytes", lambda: b"inpuT"), (image, "shape", (1280, 720, 3)),
                    (hud, "image", NS())):
                with self.subTest(field=name), patch.object(obj, name, other):
                    check(False)
            for name in hits:
                with patch.dict(hits, {name: 1}):
                    check(False)
            with patch.object(settle, "get_ident", return_value=-1):
                check(False)
            for other in ("unrecognized", settle._HUD_HASHES[1]):
                profile.return_value = {}, other
                check(False)
            profile.side_effect = RuntimeError("no config")
            check(False)

    def test_incomplete_or_overridden_prep_cannot_attest(self):
        image = NS(tobytes=lambda: b"frame")
        argv = NS(image=image)
        raw = {"best":{"score": .999}}
        pause = NS(name="Rest.Text", reco_id=12, raw_detail=raw, hit=True, algorithm="OCR")
        button = NS(name="Prep.ReadyText", reco_id=13, raw_detail=raw)
        scene = NS(name="Screen.Scene", reco_id=11)
        context = NS(run_recognition=lambda name, img, *a: pause if name == "Rest.Text" else scene,
                     run_recognition_direct=lambda *a: scene)
        hit = (0, 0, 1, 1)
        key = (b"frame",)
        def inspect(raw, expected=None):
            def read(c, a):
                c.run_recognition("Rest.Text", a.image)
                return raw(c, a.image)
            self.assertEqual(settle.observe_prep(read, context, argv)[1], expected)
        def scene_read(c, img):
            c.run_recognition("Screen.Scene", img)
            return hit
        with patch.object(settle, "_identity", return_value=key), \
                patch("ladder_vision._prep_labels", return_value=(pause, button)) as labels:
            inspect(scene_read, key)
            inspect(lambda c, img: hit)
            inspect(lambda c, img: c.run_recognition("Screen.Scene", img, {}) and hit)
            inspect(lambda c, img: c.run_recognition_direct("Or", NS(any_of=[{}]), img) and hit)
            inspect(lambda c, img: c.run_recognition("Screen.Scene", img) and None)
            with patch.object(button, "raw_detail", {"best":{"score": .94}}):
                inspect(scene_read)
            labels.return_value = (pause,)
            inspect(scene_read)


def native(pc):
    """Exercise both true and false branches against each packaged resource."""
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
    layers = ("resource", "resource_pc", "resource_pc_keys") if pc else ("resource",)
    for layer in layers:
        assert resource.post_bundle(kit/layer).wait().succeeded
    ctrl = OfflineController(np.zeros((720, 1280, 3), np.uint8))
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port = Tasker()
    assert port.bind(resource, ctrl)
    port.screen_recognizers = SessionRecognizers(resource)
    warm_joint(port, pc=pc)
    mock = SettleTests()
    mock.setUp()
    try:
        if pc:
            mock.s.resource = resource
        else:
            mock.s = port.screen_recognizers
            mock.s.desktop_dispatch_required = True
            mock.s.desktop_wait_owner = NS(tasker=port, guard=NS(pc=False), req=dict(mode="joint", device="adb"))
        options = {}
        assert settle.order_checks(mock.s, options)
        assert options["Scene.DirectionPicker"] == dict(
            all_of=["Board.FacingCancelIcon", "Rest.Text"], box_index=1)
        assert not settle.order_checks(mock.s, dict(options))
        # Each individual profile change must leave the original order intact.
        for changed in settle._ADB_PROFILE:
            def mismatch(name):
                node = resource.get_node_data(name)
                return dict(node, inverse=not node["inverse"]) if name == changed else node
            with patch.object(mock.s, "resource", NS(get_node_data=mismatch)):
                untouched = {}
                assert not settle.order_checks(mock.s, untouched) and not untouched, changed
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
        checks = [("Screen.CommandDetails", hud, panel), ("Scene.Obstruction", shop, confirm)]
        icon_path = resource.get_node_data("Board.FacingCancelIcon")["recognition"]["param"]["template"][0]
        with Image.open(kit/"resource/image"/icon_path) as image:
            icon = np.asarray(image.convert("RGB"))[:, :, ::-1].copy()
        checks.append(("Scene.DirectionPicker", hud[:1], []))
        for node, left, right in checks:
            for a, b in ((False, False), (True, False), (False, True), (True, True)):
                frame = draw((left if a else []) + (right if b else []))
                if node == "Scene.DirectionPicker" and b:
                    h, w = icon.shape[:2]
                    frame[260:260+h, 550:550+w] = icon
                original = tasks.context.clone().run_recognition(node, frame)
                updated = tasks.context.clone().run_recognition(node, frame, options)
                assert original and updated
                print("pc" if pc else "adb", node, a, b, original.hit, updated.hit, original.box, updated.box)
                assert original.hit is updated.hit is (a and b)
                assert not original.hit or list(original.box) == list(updated.box)
                assert tasks.context.get_node_data(node)["recognition"] == resource.get_node_data(node)["recognition"]
        # Feed the same image through the real Rest.Active callback and the
        # original BoardVisible. Only the custom callback identifiers are scripted.
        from harness.screen.flow import Frame, NavigationRecognition
        nav = NavigationRecognition({}, "ready-battle", None, None, 1)
        active = tasks.context.clone()
        assert active.override_pipeline({**options, "Battle.ClickReady": dict(
            recognition="And", all_of=["Rest.Active", "Prep.ReadyText", "Battle.RememberRound"])})
        for expanded in (False, True):
            pixels = draw(hud + ([] if expanded else [("Shop.ExpandText", "展开", 17 if pc else 23)]))
            args = NS(image=pixels, node_name="Rest.Active", custom_recognition_name="ArkNavigation",
                      task_detail=NS(entry=settle.ENTRY, task_id=93), custom_recognition_param='"preparation"')
            original = Frame(active, pixels).hit("Scene.BoardVisible")
            result, proof = settle.observe_prep(nav.analyze, active, args)
            assert result and proof
            args.node_name = "Battle.RememberRound"
            frame = Frame(active, pixels)
            with patch.object(frame, "hit", wraps=frame.hit) as observed:
                visible = settle.board_visible(frame, args, proof)
                observed.assert_called_once_with("Shop.ExpandText")
            print("pc" if pc else "adb", "Scene.BoardVisible", expanded, original, visible)
            assert original is visible is (not expanded)
            pixels[-1, -1, 0] ^= 1
            frame = Frame(active, pixels)
            with patch.object(frame, "hit", wraps=frame.hit) as observed:
                assert settle.board_visible(frame, args, proof) is original
                observed.assert_called_once_with("Scene.BoardVisible")
    run_sequence(port, [check], name="ArkAuto.PcReadyOrder" if pc else "ArkAuto.AdbReadyOrder")


if __name__ == "__main__":
    if "--native" in sys.argv:
        native(pc=True)
        native(pc=False)
    else:
        unittest.main()
