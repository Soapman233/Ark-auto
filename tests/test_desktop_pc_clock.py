"""PC joint timer supplement. --frames uses verified private archives and no inputs."""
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
import desktop_pc_clock as clock
import desktop_pc_timer as timer
import desktop_probe as probe
from desktop_round_read import pc_joint


class ClockTests(unittest.TestCase):
    def test_original_read_wins_and_only_pc_joint_default_miss_is_considered(self):
        class Reader:
            def text(self, node, **kwargs):
                return self.raw

        frame = Reader()
        frame.raw = ""
        original = Reader.text
        with patch.dict(sys.modules, {"harness.screen.native": NS(Frame=Reader)}), \
                patch.object(clock, "supplement", return_value="15") as extra:
            with pc_joint(enabled=False):
                self.assertEqual(frame.text(clock.NODE, min_score=.95), "")
            with pc_joint(enabled=True):
                for options in ({}, {"min_score": .9}, {"min_score": .95, "roi": clock.BOX},
                                {"min_score": .95, "fallback_unfiltered": True}):
                    self.assertEqual(frame.text(clock.NODE, **options), "")
                self.assertEqual(frame.text("Other", min_score=.95), "")
                for frame.raw in ("0", "5", "9", "123", "no", None):
                    self.assertEqual(frame.text(clock.NODE, min_score=.95), frame.raw)
                extra.assert_not_called()
                frame.raw = ""
                with pc_joint(enabled=True):
                    self.assertEqual(frame.text(clock.NODE, min_score=.95), "15")
                extra.assert_called_once_with(frame)
            self.assertIs(Reader.text, original)

    def test_raw_read_must_be_one_unfiltered_miss_in_the_same_box(self):
        p = dict(model="digits", only_rec=True, roi=clock.BOX, roi_offset=[0]*4, threshold=.3,
                 replace=[], expected=["^[0-9]{1,3}$"])
        profile = dict(enabled=True, inverse=False, recognition=dict(type="OCR", param=p))
        row = NS(box=clock.BOX, score=.29)
        raw = NS(name=clock.NODE, hit=False, algorithm="OCR", best_result=None,
                 filtered_results=[], all_results=[row])
        frame = NS(data=lambda _: profile, node=lambda _: raw)
        self.assertTrue(clock._missing(frame))
        for obj, changes in ((p, dict(roi=[0]*4, model="", threshold=.2, expected=[])),
                             (profile, dict(enabled=False, inverse=True)),
                             (vars(raw), dict(hit=None, algorithm="Or", filtered_results=[row],
                                              all_results=[row,row], best_result=row)),
                             (vars(row), dict(score=.30, box=[0]*4))):
            for key, value in changes.items():
                with patch.dict(obj, {key:value}):
                    self.assertFalse(clock._missing(frame))
        row.score = float("nan")
        self.assertFalse(clock._missing(frame))

    def test_conflicting_low_clock_bad_or_failed_ocr_vetoes_second_view(self):
        def result(value, score=.99):
            row = NS(text=value, score=score, box=[0,0,6,3])
            return NS(algorithm="OCR", name=clock.NODE, hit=True, best_result=row,
                      filtered_results=[row], all_results=[row])

        reader = Mock()
        crop = NS(shape=(3,6,3))
        with patch.dict(sys.modules, {"harness.screen.native": NS(Frame=reader)}), \
                patch.object(clock, "_crops", return_value=[crop, crop]):
            for first, ok in ((None, False), (result("5", .94), False), (result("0", .3), False),
                              (result("51"), False), (result("15", float("nan")), False),
                              (result("15", .8), True), (result("15", .95), True)):
                reader.return_value.node.side_effect = [first, result("15")]
                self.assertIs(clock._confirmed(NS(image=None, context=None), 15), ok)

    def test_deadline_and_round_ceiling_kept(self):
        mode = {"rounds":{"1":{"prepTime":60}}}
        for raw, expected in (("0", dict(clockSeconds=0,clockWarning="short")),
                              ("5", dict(clockSeconds=5,clockWarning="short")),
                              ("6", dict(clockSeconds=6)), ("60", dict(clockSeconds=60)),
                              ("61", dict(clockWarning="unreadable")), ("", dict(clockWarning="unreadable"))):
            self.assertEqual(probe.pc_clock_reading(NS(text=Mock(return_value=raw)), mode, 1), expected)

    def test_conflict_at_either_earlier_view_prevents_fallback(self):
        def read(text, score):
            row = NS(text=text, score=score, box=[0,0,6,3])
            return NS(name=clock.NODE, algorithm="OCR", hit=True, best_result=row,
                      filtered_results=[row], all_results=[row])

        frame = NS(image=None, context=None)
        reader = Mock()
        crop = NS(shape=(3,6,3))
        with patch.dict(sys.modules, {"harness.screen.native": NS(Frame=reader)}), \
                patch.object(clock, "_crops", return_value=[crop]*3):
            for first, second, accepted, calls in (
                    (read("4", .30), read("94", .99), False, 1),
                    (read("34", .99), read("94", .99), False, 1),
                    (read("94", .94), read("4", .94), False, 2),
                    (read("94", .94), read("94", .94), True, 3)):
                reader.reset_mock()
                reader.return_value.node.side_effect = [first, second, read("94", .95)]
                self.assertIs(clock._confirmed(frame, 94), accepted)
                self.assertEqual(reader.return_value.node.call_count, calls)


def replay():
    kit = APP / ".runtime/ark-full/ArkHarness"
    sys.path.insert(0, str(kit))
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
    import desktop_joint
    import ladder_vision
    from desktop_text import warm_joint

    class Passive(OfflineController):
        calls = 0

        def deny(self, *args, **kwargs):
            Passive.calls += 1
            return False

        click = click_key = press_key = swipe = touch_down = touch_move = touch_up = deny
        key_down = key_up = scroll = relative_move = start_app = stop_app = input_text = shell = deny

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

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    assert sha256(clock.FILE.read_bytes()).hexdigest() == clock.DIGEST
    counts, weights = clock._model()
    assert counts.sum() == 1314 and (counts >= 2).sum() == 169 and not weights.flags.writeable
    with patch.object(clock, "FILE", Path(__file__)):
        clock._model.cache_clear()
        assert clock._model() is None
    clock._model.cache_clear()
    positive = load("442", 136)
    x = clock.features(positive)
    assert clock._match(x, (counts, weights)) == 52
    assert clock._match(x, (np.ones_like(counts), weights)) is None
    assert clock._match(x, (counts, np.zeros_like(weights))) is None
    assert clock._match(x, None) is None

    def check(tasks):
        def expect(tag, image, expected):
            frame = Frame(tasks.context, image)
            assert frame.text(clock.NODE, min_score=.95) == "", tag
            with pc_joint(enabled=True):
                got = frame.text(clock.NODE, min_score=.95)
                assert got == expected, (tag, got, expected)
            assert frame.text(clock.NODE, min_score=.95) == "", tag
            print(tag, got or "abstain")
            return frame

        frame = expect("442-136", positive, "52")
        with pc_joint(enabled=True):
            for limit, result in ((60, dict(clockSeconds=52)), (50, dict(clockWarning="unreadable"))):
                mode = {"rounds":{"1":{"prepTime":limit}}}
                assert probe.pc_clock_reading(frame, mode, 1) == result
        for prefix, t, value in (("444",439,"56"), ("444",1814,"108"), ("442",185,""),
                                 ("444",683,""), ("442",385,""), ("444",580,"")):
            expect(f"{prefix}-{t}", load(prefix,t), value)
        for prefix, t, value in (("442",1392,"97"), ("444",685,"90"), ("444",1212,"99"),
                                 ("444",1217,"94"), ("444",2278,"177"),
                                 ("444",485,""), ("444",494,""), ("444",770,"")):
            expect(f"{prefix}-{t}", load(prefix,t), value)
        for t in (446,991,1613):
            image = load("444",t)
            assert clock._transition(image)
            expect(f"transition-444-{t}", image, "")
        for name, prefix, t, rect in (
                ("Screen.EnemyPanel", "442", 281, (728,64,1132,430)),
                ("Battle.ReadyPrompt", "441", 506, (100,210,1280,505)),
                (timer.TITLE, "442", 30, (1016,283,1102,321))):
            combined = positive.copy()
            x,y,x2,y2 = rect
            combined[y:y2,x:x2] = load(prefix,t)[y:y2,x:x2]
            assert expect(name, combined, "").hit(name)
        with patch.object(clock, "_model", side_effect=OSError("missing")):
            expect("missing-weights", positive, "")
        with patch.object(timer, "_clear", side_effect=RuntimeError("missing detail")):
            expect("missing-veto", positive, "")
        with patch("desktop_spectator.is_spectator", return_value=True):
            expect("spectator", positive, "")

    def run(worker):
        resource = Resource()
        assert resource.use_cpu()
        for layer in ("resource","resource_pc") + (("resource_pc_keys",) if worker else ()):
            assert resource.post_bundle(kit/layer).wait().succeeded
        ctrl = Passive(np.zeros((720,1280,3), np.uint8))
        assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
        port = Tasker()
        assert port.bind(resource, ctrl)
        port.screen_recognizers = SessionRecognizers(resource)
        if worker:
            assert timer.install(resource) and desktop_joint.install(resource)
            assert all(warm_joint(port, pc=True).values())
        print("worker" if worker else "probe")
        run_sequence(port, [check], name="ArkAuto.PcClockReplay")

    run(False)
    vision = ladder_vision.install()
    try:
        run(True)
    finally:
        vision.uninstall()
    assert not Passive.calls
    print("Offline only, inputs", Passive.calls)


if __name__ == "__main__":
    replay() if "--frames" in sys.argv else unittest.main()
