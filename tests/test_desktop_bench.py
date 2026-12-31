"""Offline unit tests and --frames parity/timing checks for one normal-view hand slot."""
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
OUT = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment051"))/"bench"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import numpy as np
import desktop_bench as bench


class SlotTests(unittest.TestCase):
    def setUp(self):
        class FieldRecognizer:
            __module__ = "field_infer"
            hand = [[100 + i * 100, 609] for i in range(10)]

            def recognize_bench(model, rgb, **kwargs):
                self.assertIsNot(model, self.model)
                self.assertEqual(kwargs, dict(include_empty=True, view=self.view))
                self.assertEqual(model.hand, [[700, 609 if self.view=="normal" else 482]])
                if self.view!="normal":
                    self.assertEqual(model.hand_views[self.view],model.hand)
                self.assertEqual(list(rgb[600, 700]), [3, 2, 1])
                return self.rows

        self.view = "normal"
        self.rows = [dict(slot=0, occupied=True, p_empty=.003, operator="X", confidence=.93)]
        self.model = FieldRecognizer()
        self.centers = deepcopy(self.model.hand)
        self.reader = NS(slots={"hand":{"centersByView":{"normal": self.centers}}})
        self.frame = np.zeros((720,1280,3), dtype=np.uint8)
        self.frame[600,700] = (1,2,3)
        self.frame.flags.writeable = False
        self.full = dict(screenSlot=6, status="occupied", id="full")
        self.field = NS(np=np, recognizer=Mock(return_value=self.model), FIELD_CONFIDENCE=.8,
                        confident_operator=Mock(return_value=True), field_identity=Mock(return_value={"id":"x"}))
        self.hand = NS(recognizer=self.field.recognizer,
                       empty_slot_row=lambda i: dict(screenSlot=i, status="empty"),
                       bench_matches=Mock(return_value=[dict(screenSlot=3), self.full]))
        fake = {"harness.screen":NS(hand=self.hand), "harness.screen.board":NS(field=self.field)}
        self.enterContext(patch.dict(sys.modules, fake))

    def read(self):
        return bench.source_slot(self.reader, self.frame, 6)

    def test_single_occupied_and_empty_preserve_shared_centers(self):
        self.assertEqual(self.read(), dict(screenSlot=6, status="occupied", source="bench", id="x"))
        self.assertEqual(self.field.field_identity.call_args.args[1]["slot"], 6)
        self.rows = [dict(slot=0, occupied=False, p_empty=.99)]
        self.assertEqual(self.read(), dict(screenSlot=6, status="empty"))
        self.assertEqual(self.model.hand, self.centers)
        self.hand.bench_matches.assert_not_called()

    def test_expanded_geometry_is_copied_and_unknown_views_are_rejected(self):
        self.view = "shopExpanded"
        expanded = [[x,482] for x,_ in self.centers]
        self.model.hand_views = {self.view:deepcopy(expanded)}
        self.reader.slots["hand"]["centersByView"][self.view] = expanded
        row = bench.source_slot(self.reader,self.frame,6,view=self.view)
        self.assertEqual(row,dict(screenSlot=6,status="occupied",source="bench",id="x"))
        self.assertEqual(self.model.hand,self.centers)
        self.assertEqual(self.model.hand_views[self.view],expanded)
        self.assertIsNone(bench.source_slot(self.reader,self.frame,6,view="invalid"))
        self.hand.bench_matches.assert_not_called()
        expanded[6][1] += 3
        self.assertIs(bench.source_slot(self.reader,self.frame,6,view=self.view),self.full)
        self.assertEqual(self.hand.bench_matches.call_args.kwargs,{"view":self.view})

    def test_weak_or_malformed_returns_only_the_full_decision(self):
        for changes in (dict(confidence=.7999), dict(confidence=.8001), dict(p_empty=.2),
                        dict(p_empty=.8, occupied=False), dict(confidence=float("nan")), dict(slot=6)):
            with self.subTest(changes=changes), patch.dict(self.rows[0], changes):
                self.assertIs(self.read(), self.full)
        self.field.confident_operator.return_value = False
        self.assertIs(self.read(), self.full)
        self.field.confident_operator.return_value = True
        self.field.field_identity.return_value = None
        self.assertIs(self.read(), self.full)
        self.hand.bench_matches.return_value = []
        self.assertIsNone(self.read())
        self.hand.bench_matches.return_value = [self.full, self.full]
        self.assertIsNone(self.read())

    def test_mismatched_geometry_model_image_or_reporting_uses_full_path(self):
        self.reader.report_recognition = Mock()
        self.assertIs(self.read(), self.full)
        self.reader.report_recognition = None
        self.assertIs(bench.source_slot(self.reader, self.frame[1:], 6), self.full)
        self.assertIs(bench.source_slot(self.reader, self.frame.view(np.int8), 6), self.full)
        self.centers[6] = [740, 609]
        self.assertIs(self.read(), self.full)
        self.field.recognizer.return_value = None
        self.assertIs(self.read(), self.full)
        self.assertEqual(self.hand.bench_matches.call_count, 5)
        self.assertEqual(self.hand.bench_matches.call_args.kwargs, {"view":"normal"})
        self.field.field_identity.assert_not_called()

    def test_copy_failure_and_full_error_are_not_an_empty_slot(self):
        with patch.object(bench, "copy", return_value=self.model):
            self.assertIs(self.read(), self.full)
        self.assertEqual(self.model.hand, self.centers)
        self.hand.bench_matches.side_effect = RuntimeError("full bench failed")
        with patch.object(bench, "copy", side_effect=TypeError()), self.assertRaisesRegex(RuntimeError, "full bench"):
            self.read()

    def test_no_negative_slice_or_boolean_index(self):
        for invalid in (-1, 10, False, 1., None):
            self.assertIsNone(bench.source_slot(self.reader, self.frame, invalid))
        self.hand.bench_matches.assert_not_called()
        self.field.recognizer.assert_not_called()


def measure(reader, image, slot, hand):
    def full():
        return next((r for r in hand.bench_matches(reader, image) if r["screenSlot"] == slot), None)
    def single():
        return bench.source_slot(reader, image, slot)
    expected = full()
    assert single() == expected
    timings = {full:[], single:[]}
    for i in range(20):
        for fn in ((full, single) if i % 2 else (single, full)):
            start = perf_counter_ns()
            row = fn()
            timings[fn].append((perf_counter_ns() - start) / 1e6)
            assert row == expected
    return dict(slot=slot, status=expected["status"] if expected else "unknown",
                **{fn.__name__:dict(p50ms=round(median(t),3), p95ms=round(sorted(t)[18],3)) for fn,t in timings.items()})


def frames():
    os.environ["PATH"] = str(KIT/"runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(KIT)
    from desktop_probe import decode_frame
    from harness.screen.read import CATALOG, Reader
    from harness.screen.device.hud import read_json
    from harness.screen import hand
    from harness.screen.board import field
    from ladder_performance import install_field_budget
    install_field_budget(2)
    reader = Reader(CATALOG, read_json(KIT/"calib/slots.json"))
    model = field.recognizer()
    original = deepcopy(model.hand)
    # The first four have a visible, folded bench. Stress frames with wrong
    # views test equality only. None of these authorize a game action.
    names = ("r4b", "9go", "clear", "r9late", "game5", "r1b", "bought", "r4c", "err7", "mid3")
    archive = {key:ROOT/".runtime/trial10"/f"joint034-{key}.png" for key in names}
    extra = ROOT/".runtime/court-mumu-01/1797770281487.png"
    if extra.is_file():
        archive["solo13"] = extra
    count = Counter()
    timing = {}
    for key, path in archive.items():
        image = decode_frame(path)
        expected = {r["screenSlot"]:r for r in hand.bench_matches(reader,image)}
        with patch.object(hand, "bench_matches", wraps=hand.bench_matches) as fallback:
            for index in range(10):
                before = fallback.call_count
                got = bench.source_slot(reader,image,index)
                assert got == expected.get(index), (key,index,got,expected.get(index))
                count["matched"] += 1
                count[got["status"] if got else "unknown"] += 1
                count["fullFallbacks"] += fallback.call_count - before
                if got is None:
                    assert fallback.call_count == before + 1
            assert model.hand == original and hand.recognizer() is model
        if key == "r4b":
            assert expected[6]["name"] == "镜匠" and expected[0]["status"] == "empty"
            timing["occupied"] = measure(reader,image,6,hand)
            timing["empty"] = measure(reader,image,0,hand)
        elif key == "clear":
            assert 8 not in expected
            timing["unknown"] = measure(reader,image,8,hand)
    assert count["matched"] == 10*len(archive) and 0 < count["fullFallbacks"] < count["matched"]
    result = dict(offline=True, deviceInputs=0, frames=list(archive), **count,
                  timing=timing, repetitions=20, fieldThreads=2,
                  scope="Desktop BILINEAR pixels. Row parity, not scene or deployment correctness.")
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT/("source.json" if APP == ROOT else "bundle.json")
    dest.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
    print(dest, result)


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        sys.argv.pop()
        if Path(sys.executable).resolve().parent != KIT/"runtime":
            raise SystemExit("Run --frames with the selected ArkHarness portable Python")
        frames()
    else:
        unittest.main()
