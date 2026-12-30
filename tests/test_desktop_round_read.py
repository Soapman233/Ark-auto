"""PC joint round evidence. --frames uses local replay data and no device."""
from contextlib import ExitStack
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
import desktop_round_read as rr
import desktop_sale_guard as sale


def row(text, area, score=.99):
    return NS(box=area, text=text, score=score)


class Fixture:
    def __init__(self):
        self.image = NS(shape=(720,1280,3), dtype="uint8")
        self.raw = "回合1"
        self.wide = [row("回合11", rr._WIDE)]
        self.digits = [row("11", rr._DIGITS)]
        self.calls = []

    def text(self, name, **options):
        return self.raw

    def data(self, name):
        model, area = ("digits", [1096,21,101,54]) if name == rr._TIMER else ("", rr._STANDARD)
        spec = dict(model=model, roi=area, only_rec=True, roi_offset=[0,0,0,0])
        return dict(enabled=True, inverse=False, recognition=dict(type="OCR", param=spec))

    def rows(self, name, **opts):
        self.calls.append((name, opts))
        if not opts:
            return [row(self.raw, rr._STANDARD)]
        return self.wide if name == rr._ROUND else self.digits


class RoundReadTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.frame = Fixture()
        stack.enter_context(patch.dict(sys.modules, {"harness.screen.native": NS(Frame=Fixture)}))
        self.visual = stack.enter_context(patch.object(rr, "_double_stroke", return_value=True))
        self.original = Fixture.text
        stack.enter_context(rr.pc_joint(enabled=True))

    def read(self, **options):
        return self.frame.text("Round.Number", **options)

    def test_same_frame_only(self):
        self.assertEqual(self.read(min_score=.6, confirm_below=.75), "回合11")
        self.assertEqual(self.frame.calls, [
            ("Round.Number", {}), ("Round.Number", dict(roi=[443,21,92,24])),
            ("Screen.PrepSeconds", dict(roi=[499,21,29,17]))])
        self.frame.digits = []
        self.assertEqual(self.read(), "")
        self.assertEqual(self.frame.raw, "回合1")

    def test_original_and_caller_thresholds(self):
        self.frame.raw = "回合 1"
        self.assertEqual(self.read(), "回合11")
        self.assertEqual(self.read(min_score=.999), "")
        self.frame.wide[0].score = .979
        self.assertEqual(self.read(), "")
        self.frame.wide[0].score = .98
        self.frame.digits[0].score = .98
        self.assertEqual(self.read(), "回合11")

    def test_uncertain_or_mismatched_crops_abstain(self):
        for name, value in (("wide", []), ("digits", []), ("wide", [row("回合1", rr._WIDE)]),
                            ("digits", [row("11", rr._DIGITS)]*2),
                            ("digits", [row("11", rr._DIGITS, float("nan"))]),
                            ("digits", [row("11", rr._DIGITS, 1.01)]),
                            ("digits", [row("11", rr._WIDE)]), ("digits", [row("1", rr._DIGITS)])):
            with self.subTest(name=name), patch.object(self.frame, name, value):
                self.assertEqual(self.read(), "")

    def test_never_promote_by_ocr_alone(self):
        self.visual.return_value = False
        self.assertEqual(self.read(), "")
        self.frame.wide = [row("回合1", rr._WIDE, .75)]
        self.assertEqual(self.read(), "回合1")
        self.frame.wide[0].score = .749
        self.assertEqual(self.read(), "")

    def test_pale_badge_only_recovers_a_bare_label(self):
        self.visual.return_value = False
        wide = row("回合", rr._WIDE)
        crop = row("回合1", [443,21,78,24])
        digit = row("1", [489,21,33,17])
        def rows(name, **opts):
            if not opts:
                return [row("回合1", rr._STANDARD)]
            if opts["roi"] == rr._WIDE:
                return [wide] if opts.get("fallback_unfiltered") else []
            return [crop] if name == rr._ROUND else [digit]
        with patch.object(rr, "_pale_one", return_value=True) as pale, patch.object(self.frame, "rows", rows):
            self.assertEqual(self.read(), "回合1")
            for part in (wide, crop, digit):
                with patch.object(part, "score", .979):
                    self.assertEqual(self.read(), "")
                with patch.object(part, "text", "回合11" if part != digit else "11"):
                    self.assertEqual(self.read(), "")
            pale.return_value = False
            self.assertEqual(self.read(), "")

    def test_missing_secondary_result_does_not_rescue_a_valid_original(self):
        self.visual.return_value = False
        with patch.object(rr, "_pale_one", return_value=True):
            self.frame.wide = []
            self.assertEqual(self.read(), "")
            self.frame.wide = [row("回合11", rr._WIDE)]
            self.assertEqual(self.read(), "")

    def test_other_short_rounds_only_agreement(self):
        for digit in range(2,6):
            self.frame.raw = f"回合{digit}"
            self.frame.wide = [row(f"回合1{digit}", rr._WIDE)]
            self.assertEqual(self.read(), "")
            self.frame.wide = [row(self.frame.raw, rr._WIDE)]
            self.assertEqual(self.read(), self.frame.raw)
        self.visual.assert_not_called()

    def test_keep_other_nodes_and_layouts(self):
        for value in ("", "回合6", "回合11", "回合15", "回合??"):
            self.frame.raw = value
            self.assertEqual(self.read(), value)
        self.frame.raw = "回合1"
        self.assertEqual(self.read(roi=[1,2,3,4]), self.frame.raw)
        self.assertEqual(self.frame.text("Screen.Mode"), self.frame.raw)
        self.frame.image.shape = (1080,1920,3)
        self.assertEqual(self.read(), self.frame.raw)
        self.assertFalse(self.frame.calls)

    def test_changed_resource_or_failed_read_is_not_confirmation(self):
        with patch.object(self.frame, "rows", side_effect=RuntimeError("ocr")):
            self.assertEqual(self.read(), "")
        node = self.frame.data(rr._ROUND)
        node["recognition"]["param"]["roi_offset"][0] += 1
        with patch.object(self.frame, "data", return_value=node):
            self.assertEqual(self.read(), "")

    def test_no_narrow_sale_fallback(self):
        for value in ("1","2","3","4","5","11"):
            self.frame.raw = value
            self.assertEqual(self.read(roi=[479,23,35,20], expected="^[0-9]+$", replace=[]), "")
        self.assertEqual(self.read(roi=[1,2,3,4]), "11")

    def test_scoped_install_is_nested_and_restores_on_error(self):
        active = Fixture.text
        with rr.pc_joint(enabled=True):
            self.assertIs(Fixture.text, active)
        with patch.object(Fixture, "text", self.original):
            with rr.pc_joint(enabled=False):
                self.assertEqual(self.read(), "回合1")
            with self.assertRaises(RuntimeError), rr.pc_joint(enabled=True):
                self.assertEqual(self.read(), "回合11")
                raise RuntimeError("interrupted")
            self.assertIs(Fixture.text, self.original)


class HandRoundTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        class Sale:
            inspect = False
            expected_round = 11
            def analyze(self, ctx, args):
                return args.result
        self.sale = Sale()
        self.args = NS(result=NS(detail={"round":11}), image=None)
        self.read = Mock(return_value=11)
        self.guard = NS(check=Mock())
        stack.enter_context(patch.dict(sys.modules, {
            "harness.screen.hand_sale": NS(HandSaleRecognition=Sale),
            "harness.screen.native": NS(Frame=lambda ctx, image: self),
            "harness.screen.read": NS(screen_integer=self.read),
            "desktop_spectator": NS(require_own=Mock())}))
        stack.enter_context(sale.pc_hand_rounds(self.guard))

    def check(self, kind):
        self.args.custom_recognition_param = json.dumps(kind)
        return self.sale.analyze(None, self.args)

    def test_filled_in_open_receipt_cannot_replace_missing_frame(self):
        self.read.return_value = None
        self.assertIsNone(self.check("open"))
        self.read.return_value = 11
        self.assertIsNone(self.check("sell"))
        self.guard.check.assert_not_called()

    def test_correct_sale_requires_both_reads(self):
        for kind in ("open", "sell"):
            self.assertIs(self.check(kind), self.args.result)
        self.assertEqual(self.read.call_count, 2)
        self.assertEqual(self.guard.check.call_count, 2)

    def test_changed_round_before_sale_is_terminal(self):
        self.assertIsNotNone(self.check("open"))
        self.read.return_value = 1
        self.assertIsNone(self.check("sell"))
        self.read.return_value = 11
        self.assertIsNone(self.check("sell"))

    def test_clicked_target_does_not_override_stop(self):
        self.guard.check.side_effect = RuntimeError("stopped")
        self.assertIsNone(self.check("sell"))
        self.assertEqual(self.sale.reason, "stopped")

    def test_reject_wrong_receipt_even_if_text_is_correct(self):
        self.args.result.detail["round"] = 1
        self.assertIsNone(self.check("open"))

    def test_never_create_a_target(self):
        self.args.result = None
        self.assertIsNone(self.check("sell"))
        self.read.assert_not_called()


def replay():
    """Check the original and scoped callbacks on the same archived frames."""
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
    from harness.screen.hand_sale import HandSaleRecognition
    from harness.screen.native import Frame, OfflineController
    from harness.screen.read import screen_integer
    from harness.screen.session import SessionRecognizers, run_sequence
    from desktop_text import warm_joint
    import ladder_vision

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    for layer in ("resource", "resource_pc", "resource_pc_keys"):
        assert resource.post_bundle(kit/layer).wait().succeeded
    ctrl = OfflineController(np.zeros((720,1280,3), np.uint8))
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port = Tasker()
    assert port.bind(resource, ctrl)
    port.screen_recognizers = SessionRecognizers(resource)
    warm_joint(port, pc=True)
    corpus = ROOT/"runs/vision/joint077"
    sources = json.loads((corpus/"development.json").read_bytes())["sources"]
    records = []
    for prefix, cases in [
        ("441", [(151,1,1), (152,1,1), (153,1,1), (163,1,1), (164,1,1), (173,1,1),
                 (217,2,2), (1690,10,10), (1939,11,11), (2223,12,12), (2963,15,15)]),
        ("442", [(136,1,1), (147,1,1), (1589,1,None), (1620,1,11), (1713,1,11), (1715,1,11)]),
        ("444", [(128,1,1), (1716,1,11), (1724,1,11), (1725,1,None)])]:
        cid, = [key for key in sources if key.startswith(prefix)]
        index = (corpus/cid/"index.jsonl").read_bytes()
        assert sha256(index).hexdigest() == sources[cid]["indexSha"]
        for t, raw, after in cases:
            source = corpus/cid/f"{t:05}.jpg"
            assert sha256(source.read_bytes()).hexdigest() == json.loads(index.splitlines()[t])["sha256"]
            with Image.open(source) as im:
                image = np.asarray(im.convert("RGB"))[:,:,::-1].copy()
            records.append((prefix, t, raw, after, image))

    def number(frame):
        return screen_integer(frame, "Round.Number", r"回合([0-9]+)")

    orig_text, orig_sale = Frame.text, HandSaleRecognition.analyze

    def check(tasks):
        guard = NS(check=lambda: None)
        for prefix, t, raw, after, image in records:
            frame = Frame(tasks.context, image)
            assert number(frame) == raw, (prefix, t)
            first = frame.node("Round.Number")
            with rr.pc_joint(enabled=True), sale.pc_hand_rounds(guard):
                observed = number(frame)
                print(prefix, t, raw, observed, flush=True)
                assert observed == after and frame.node("Round.Number") is first
                if (prefix == "442" and t in (136,1589,1713)) or (prefix == "441" and t in (164,1939)):
                    # Invoke the actual recognizer without scheduling a click.
                    for expected in (1,11):
                        recognizer = HandSaleRecognition((100,500),"fixture",1,expected_round=expected)
                        args = NS(image=image,custom_recognition_param=json.dumps("open"))
                        result = recognizer.analyze(tasks.context, args)
                        assert (result is not None) == (expected == after), (t,expected,recognizer.reason)
            assert Frame.text is orig_text and HandSaleRecognition.analyze is orig_sale
            assert number(frame) == raw

    vision = ladder_vision.install()
    try:
        run_sequence(port,[check],name="ArkAuto.PcRoundReplay")
    finally:
        vision.uninstall()
    print("Offline round checks",len(records),"hand opening checks",10)


if __name__ == "__main__":
    replay() if "--frames" in sys.argv else unittest.main()
