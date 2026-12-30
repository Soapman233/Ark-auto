"""Offline PC joint obstruction checks. --frames needs the local replay archive."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_pc_timer as timer


class TimerTests(unittest.TestCase):
    def test_unknown_profile_is_not_modified(self):
        for raw in (None, {}, dict(enabled=True, inverse=False, recognition={})):
            resource = Mock()
            resource.get_node_data.return_value = raw
            self.assertFalse(timer.install(resource))
            resource.register_custom_recognition.assert_not_called()
            resource.override_pipeline.assert_not_called()

    def test_exact_positive_label(self):
        for text, score, count, expected in (("准备就绪", .99, 1, True), ("准备就绪", .89, 1, False),
                ("取消准备", .99, 1, False), ("准备就绪", 1.1, 1, False),
                ("准备就绪", float("nan"), 1, False), ("准备就绪", .97, 2, False), ("", .99, 0, False)):
            frame = NS(rows=lambda name: [NS(text=text, score=score)] * count)
            self.assertIs(timer._label(frame, "Prep.ReadyText", "准备就绪"), expected)

    def test_callback_errors_and_missing_pixels_block(self):
        for image in (None, NS(shape=(1080,1920,3)), NS(shape=(720,1280,3), dtype=NS(name="float32"))):
            self.assertIsNotNone(timer._conflict(None, image))
        with patch.object(timer, "_badge", side_effect=RuntimeError("image unavailable")):
            self.assertIsNotNone(timer._conflict(None, None))

    def test_registration_failure_never_overrides(self):
        with patch.dict(sys.modules, {"maa.custom_recognition": NS(CustomRecognition=object)}), \
                patch.object(timer, "_profile", return_value=({}, timer._PC)):
            resource = Mock(node_list=[])
            resource.register_custom_recognition.return_value = False
            self.assertFalse(timer.install(resource))
            resource.override_pipeline.assert_not_called()


def replay():
    kit = APP / ".runtime/ark-full/ArkHarness"
    sys.path[:0] = [str(kit), str(ROOT / "tests")]
    os.environ["PATH"] = str(kit/"runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(kit)
    sys.argv = sys.argv[:1]
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen.native import Frame, OfflineController
    from harness.screen.session import SessionRecognizers, run_sequence
    from test_desktop_pc_settle import SettleTests
    from desktop_text import warm_joint
    import desktop_pc_settle
    import desktop_joint
    import ladder_vision

    class Passive(OfflineController):
        calls = 0

        def deny(self, *args, **kwargs):
            Passive.calls += 1
            return False

        click = click_key = press_key = swipe = touch_down = touch_move = touch_up = deny
        key_down = key_up = scroll = relative_move = start_app = stop_app = input_text = shell = deny

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(kit/"resource").wait().succeeded
    assert not timer.install(resource)
    for layer in ("resource_pc", "resource_pc_keys"):
        assert resource.post_bundle(kit/layer).wait().succeeded
    ctrl = Passive(np.zeros((720,1280,3), np.uint8))
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port = Tasker()
    assert port.bind(resource, ctrl)
    port.screen_recognizers = SessionRecognizers(resource)
    frozen = (timer.CROSS, timer.TITLE, "Screen.MatchInfoPanel", "Screen.PrepSeconds",
              "Scene.CloseMatchInfo", "Panel.CloseMatchInfo", "Scene.BoardAccess", "Scene.PrepAccess",
              "Scene.RackAccess", "Screen.OperatorDetailsVisible", "Scene.DirectionPicker")
    before = {n:resource.get_node_data(n) for n in frozen}

    def branches():
        return resource.get_node_data(timer.OBSTRUCTION)["recognition"]["param"]["any_of"]

    original = branches()
    assert timer.install(resource) and not timer.install(resource)
    assert desktop_joint.install(resource)
    assert all(warm_joint(port, pc=True).values())
    assert branches() == original[:2] + [timer.GUARD] + original[3:]
    assert before == {n:resource.get_node_data(n) for n in frozen}
    mock = SettleTests()
    mock.setUp()
    try:
        mock.s.resource = resource
        options = {}
        assert desktop_pc_settle.order_checks(mock.s, options)
        assert options[timer.OBSTRUCTION]["any_of"][:-1] == branches()[:-1]
        for name in timer.TIMER_PROFILE:
            assert not desktop_pc_settle.order_checks(mock.s, {name:{}})
    finally:
        mock.doCleanups()

    corpus = ROOT/"runs/vision/joint077"
    sources = json.loads((corpus.parent/"joint081"/"recipe.json").read_bytes())["sources"]

    def load(prefix, t):
        cid, = [k for k in sources if k.startswith(prefix)]
        folder = (corpus/"wide" if "view" in sources[cid] else corpus)/cid
        index = (folder/"index.jsonl").read_bytes()
        assert sha256(index).hexdigest() == sources[cid]["indexSha"]
        source = folder/f"{t:05}.jpg"
        assert sha256(source.read_bytes()).hexdigest() == json.loads(index.splitlines()[t])["sha256"]
        with Image.open(source) as im:
            return np.asarray(im.convert("RGB"))[:,:,::-1].copy()

    ready = load("442", 185)
    panel = load("442", 385)

    def check(tasks):
        def expect(tag, image, guard, blocker):
            frame = Frame(tasks.context, image)
            assert frame.hit(timer.CROSS) and frame.hit(timer.GUARD) is guard, tag
            actual = frame.first_hit(timer.OBSTRUCTION)
            assert actual == blocker, (tag, actual)
            old = tasks.context.clone().run_recognition(timer.OBSTRUCTION, image,
                    {timer.OBSTRUCTION:dict(any_of=original)})
            ordered = tasks.context.clone().run_recognition(timer.OBSTRUCTION, image, options)
            assert old and old.hit and ordered and ordered.hit is (blocker is not None), tag
            if blocker == timer.GUARD:
                assert list(ordered.box) == list(old.box), tag
            print(tag, "guard", guard, "obstruction", actual)
            return frame

        for prefix, t in (("442",185), ("442",588), ("442",1247), ("444",301), ("444",2755)):
            frame = expect(f"{prefix}-{t}", load(prefix,t), False, None)
            assert not frame.hit("Screen.MatchInfoPanel") and not frame.hit("Scene.CloseMatchInfo")
            assert not frame.text("Screen.PrepSeconds", min_score=.95)
        info = expect("panel", panel, True, timer.GUARD)
        assert info.hit("Screen.MatchInfoPanel") and info.hit("Scene.CloseMatchInfo")
        expect("operator", load("444",1053), True, "Screen.OperatorDetailsVisible")
        expect("uncertain", load("444",683), True, timer.GUARD)
        for prefix, t in (("442",1865), ("442",2180), ("442",2600), ("444",580),
                          ("444",868), ("444",1894), ("444",2693)):
            image = load(prefix,t)
            assert not timer._uncovered(image)
            expect(f"detail-or-drag-{prefix}-{t}", image, True, timer.GUARD)
        wide = ready.copy()
        wide[596:636,482:800] = load("448",1454)[596:636,482:800]
        assert expect("wide", wide, True, timer.GUARD).hit("Multi.Spectating")
        for tag, prefix, t, area, node in (
                ("enemy", "442", 281, (728,64,1132,430), "Screen.EnemyPanel"),
                ("prompt", "441", 506, (100,210,1280,505), "Battle.ReadyPrompt")):
            overlay = ready.copy()
            x,y,x2,y2 = area
            overlay[y:y2,x:x2] = load(prefix,t)[y:y2,x:x2]
            assert expect(tag, overlay, True, timer.GUARD).hit(node)
        small = ready.copy()
        for x,y,size in ((1204,35,11), (1196,25,10), (1216,45,10)):
            small[y:y+size,x:x+size] = panel[y:y+size,x:x+size]
        expect("fragments", small, True, timer.GUARD)
        for tag, area in (("title", (1016,283,86,38)), ("rest", (620,15,78,25)),
                          ("ready", (1115,93,148,44)), ("cross", (1186,14,52,52))):
            probe = ready.copy()
            x,y,w,h = area
            probe[y:y+h,x:x+w] = panel[y:y+h,x:x+w]
            frame = expect(tag, probe, True, timer.GUARD)
            if tag == "title":
                assert timer._badge(probe) and frame.hit(timer.TITLE)
        with patch("desktop_spectator.is_spectator", return_value=True):
            expect("spectator", ready, True, timer.GUARD)
        with patch.object(timer, "_label", side_effect=RuntimeError("OCR error")):
            expect("failure", ready, True, timer.GUARD)

    vision = ladder_vision.install()
    try:
        run_sequence(port, [check], name="ArkAuto.PcTimerReplay")
    finally:
        vision.uninstall()
    assert not Passive.calls
    print("Offline only, inputs", Passive.calls)


if __name__ == "__main__":
    replay() if "--frames" in sys.argv else unittest.main()
