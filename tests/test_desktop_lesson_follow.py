"""Independent post-deployment observations, never a substitute for the two R1 receipts."""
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
KIT = APP / ".runtime/ark-full/ArkHarness"
OUTPUT = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT / "runs/desktop/assessment049")).resolve()
sys.path[:0] = [str(APP / "tools"), str(KIT)]
import desktop_lesson_follow as lesson


def simulated_report(**overrides):
    # The archive has only one post-deployment R1 frame. This is a test gate,
    # never an assertion that deployment actually succeeded.
    step = dict(page="deploy", kind="deployment", state="confirmed", round=1,
                facing="RIGHT", after=["a"*64, "b"*64])
    return NS(doc=dict(lessonSteps=[{**step, **overrides}], actions=1, controls=1))


class FollowTests(unittest.TestCase):
    """Synthetic timing and state inputs only. Native images are tested separately."""

    def setUp(self):
        self.now = 0.
        self.frames = []
        self.guard = Mock()
        self.report = simulated_report()
        self.foreground = Mock()
        self.controller = NS(post_screencap=Mock(side_effect=self.capture))

    def capture(self):
        name = self.frames.pop(0)
        frame = NS(shape=(720, 1280, 3), dtype="uint8", tobytes=name.encode, name=name)
        return NS(done=True, succeeded=True, get=lambda: frame)

    @staticmethod
    def classify(image, ocr):
        phase = image.name.split("-")[0]
        result = dict(kind="trainingHud", round=1, phase=phase,
                      frame=sha256(image.tobytes()).hexdigest())
        if phase in ("refresh", "upgrade"):
            result.update(round=2, funds=9, remaining=7, cost=1)
            if phase == "upgrade":
                result.update(funds=4, remaining=6, cost=4)
            if image.name == "refresh-wrong":
                result.update(funds=8)
        if phase in ("joint", "trainingMenu", "exitPrompt", "interrupted"):
            result.update(kind=phase, phase=None, round=None)
        return result

    def wait(self, delay):
        self.now += delay

    def play(self, *frames):
        self.frames = list(frames)
        with patch.object(lesson, "frame_ocr"), patch.object(lesson, "observe", self.classify):
            result = lesson.follow(self.controller, None, self.report, self.guard, self.foreground,
                                   clock=lambda: self.now, wait=self.wait, started=0.)
        self.assertEqual((self.report.doc["actions"], self.report.doc["controls"]), (1, 1))
        return result

    def test_no_read_before_existing_deployment_proof(self):
        for changes in (dict(state="submitted"), dict(after=["a"*64]), dict(after=["a"*64]*2),
                        dict(page="bench"), dict(round=2), dict(facing="LEFT")):
            self.report = simulated_report(**changes)
            self.assertEqual(self.play()["status"], "manual")
        self.controller.post_screencap.assert_not_called()

    def test_handoff_as_soon_as_the_r1_guide_needs_a_player(self):
        result = self.play("deployed_trait", "battle_transition")
        self.assertEqual((result["status"], result["reads"], result["durationMs"]), ("manual", 1, 0))

    def test_only_two_fresh_matching_observations_confirm_the_same_prompt(self):
        for name in ("refresh", "upgrade"):
            result = self.play("battle_transition", name+"-1", name+"-2")
            self.assertEqual((result["status"], result["round"], result["phase"]), ("round2", 2, name))
            self.assertEqual(len({r["frame"] for r in result["samples"]}), 3)

    def test_no_credit_for_duplicate_changed_or_reversed_prompt(self):
        for tail in ("refresh", "upgrade", "refresh-wrong", "battle_transition", "unresolved"):
            result = self.play("refresh", tail)
            self.assertEqual((result["status"], result["round"]), ("manual", None))

    def test_terminals_preempt_followup(self):
        for kind in ("joint", "trainingMenu", "exitPrompt", "interrupted"):
            self.assertEqual(self.play("refresh", kind)["status"], kind)

    def test_pending_capture_is_bounded_by_both_deadlines(self):
        self.controller.post_screencap = Mock(return_value=NS(done=False))
        for begin, duration in ((0., 8.), (178., 2.), (180., 0.)):
            self.now = begin
            result = self.play()
            self.assertEqual(result["status"], "timeout")
            self.assertAlmostEqual(self.now, begin + duration)

    def test_stop_and_lost_foreground_are_not_swallowed(self):
        self.foreground.side_effect = [None, RuntimeError("lost")]
        with self.assertRaisesRegex(RuntimeError, "lost"):
            self.play("refresh-1", "refresh-2")
        self.controller.post_screencap = Mock(return_value=NS(done=False))
        self.foreground.side_effect = None
        self.wait = lambda _: setattr(self.guard.check, "side_effect", RuntimeError("stop"))
        with self.assertRaisesRegex(RuntimeError, "stop"):
            self.play()

    def test_confirmation_must_still_be_fresh_after_foreground_check(self):
        self.foreground.side_effect = lambda: self.wait(2.1)
        self.assertEqual(self.play("refresh-1", "refresh-2")["status"], "timeout")


def frames():
    import time
    from PIL import Image
    import numpy as np
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from maa.resource import Resource
    from harness.screen.native import OfflineController
    from ladder_performance import install_field_budget
    import desktop_text

    class Passive(OfflineController):
        attempts = 0

        def refuse(self, *args):
            self.attempts += 1
            return False

        click = touch_down = touch_move = touch_up = swipe = press_key = refuse

    def original(name):
        filename = "joint034-clear.png" if name == "joint" else f"training034-{name}.png"
        with Image.open(ROOT / ".runtime/trial10" / filename) as source:
            assert source.size == (1920, 1080)
            return np.asarray(source.convert("RGB"))[:, :, ::-1].copy()

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    install_field_budget(2)
    ctl = Passive(original("drag"))
    assert ctl.set_screenshot_target_long_side(1280) and ctl.post_connection().wait().succeeded
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT / "resource").wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, ctl)
    assert desktop_text.warm(tasker, tutorial=True)
    assert desktop_text.attach(tasker, KIT)

    evidence = {}
    negative = {}
    for name in ("f42", "drag", "f43", "r1b", "f44", "f45", "status", "joint", "select"):
        ctl.image = original(name)
        job = ctl.post_screencap().wait()
        assert job.succeeded
        frame = job.get().copy()
        assert frame.shape == (720, 1280, 3)
        read = lesson.frame_ocr(tasker, frame)
        obs = evidence[name] = lesson.observe(frame, read)
        assert obs["frame"] == sha256(frame.tobytes()).hexdigest()
        if name in ("r1b", "f44"):
            missing = [[443, 21, 74, 24], [591, 12, 112, 33], [140, 16, 94, 35],
                       [1185, 512, 42, 35], [1246, 371, 28, 36], [1164, 97, 84, 34]]
            missing += ([[1130, 440, 128, 37], [1185, 420, 24, 22]] if name == "r1b"
                        else [[339, 636, 98, 46], [367, 522, 40, 24]])
            for area in missing:
                def without(roi, single):
                    return [] if roi == area else read(roi, single)
                assert lesson.observe(frame, without)["phase"] is None, (name, area)
            negative[name] = len(missing)
    assert evidence["f42"]["phase"] is None
    assert evidence["drag"]["phase"] == "deployed_trait"
    assert evidence["f43"]["phase"] == "battle_transition"
    for key, expected in (("r1b", ("refresh", 9, 1, 7)), ("f44", ("upgrade", 4, 4, 6))):
        assert evidence[key]["round"] == 2
        assert tuple(evidence[key][k] for k in ("phase", "funds", "cost", "remaining")) == expected
    for name, kind in (("f45", "exitPrompt"), ("status", "interrupted"),
                       ("joint", "joint"), ("select", "trainingMenu")):
        assert evidence[name]["kind"] == kind and evidence[name]["phase"] is None

    # Exercise real native screenshots on a compressed schedule. The actual
    # archived pictures are seconds apart, with unrecorded actions between them.
    def play(*keys):
        seq = [original(k) for k in keys]
        def capture():
            ctl.image = seq.pop(0)
            return ctl.post_screencap()
        report = simulated_report()
        start = time.monotonic()
        result = lesson.follow(NS(post_screencap=capture), tasker, report, Mock(), lambda: None,
                               clock=time.monotonic, wait=time.sleep, started=start)
        assert not seq and result["round"] is None, keys
        assert all(sample["frame"] == evidence[k]["frame"] for k, sample in zip(keys, result["samples"]))
        return result

    cases = dict(manual=play("drag"), mixed=play("f43", "r1b", "f44"),
                 duplicate=play("r1b", "r1b"), exit=play("f44", "f45"))
    assert [r["status"] for r in cases.values()] == ["manual", "manual", "manual", "exitPrompt"]
    assert [len(r["samples"]) for r in cases.values()] == [1, 3, 1, 2]
    assert ctl.attempts == 0
    out = dict(offline=True, deviceInputs=0, resize="Maa 1920x1080 -> 1280x720",
               source="trial10/training034 and joint034-clear", observations=evidence,
               maskedOcrRejections=negative, injectedDeploymentAndCompressedTiming=cases,
               verifiedDeployment=False, verifiedRound2Pair=False, verifiedLive=False)
    dest = OUTPUT / "lesson-follow"
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / ("source.json" if APP == ROOT else "bundle.json")
    target.write_text(json.dumps(out, indent=2) + "\n", encoding="utf8")
    return out


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        sys.argv = sys.argv[:1]
        os.environ.update(PATH=str(KIT / "runtime") + os.pathsep + os.environ["PATH"],
                          OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="2",
                          OMP_WAIT_POLICY="PASSIVE", KMP_BLOCKTIME="0", OPENCV_FOR_THREADS_NUM="1")
        os.chdir(KIT)
        print(json.dumps(frames(), ensure_ascii=False))
    else:
        unittest.main()
