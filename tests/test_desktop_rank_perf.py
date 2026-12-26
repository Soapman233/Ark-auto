"""Offline only. --frames compares archived pixels and ONNX rows, --integration runs the native timing fixture."""
from contextlib import redirect_stdout
from functools import lru_cache
from io import StringIO
import json
import os
from pathlib import Path
from statistics import median, quantiles
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = BUNDLE/".runtime/ark-full/ArkHarness"
OUT = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment046"))/"rankperf"
sys.path[:0] = [str(BUNDLE/"tools"), str(KIT), str(ROOT/"tests")]
import desktop_rank as rank
import numpy as np

TILE, POINT = (9, 8), (904, 439)
STAGE = "act3autochess_m01"


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        class FieldRecognizer:
            __module__ = "field_infer"
            gc = {TILE: POINT}
            is_validated = staticmethod(lambda stage: False)

        self.rec = NS(tile=TILE, points={TILE: POINT}, stage=STAGE)
        self.frame = np.arange(720 * 1280 * 3, dtype=np.uint8).reshape(720, 1280, 3)
        self.field = NS(__name__="harness.screen.board.field", np=np,
                        recognizer=lru_cache(maxsize=1)(FieldRecognizer), field_rows=Mock())
        self.model = self.field.recognizer()

    def test_original_bgr_survives_buffer_reuse(self):
        snap = rank._snapshot(self.rec, self.frame, self.field)
        self.assertEqual(snap.pixels.nbytes, 72 * 128 * 3)
        expected = self.frame[331:459, 868:940, ::-1].copy()
        self.frame.fill(0)
        rgb = snap[:, :, ::-1]
        np.testing.assert_array_equal(rgb[331:459, 868:940], expected)
        with self.assertRaises(rank._MissingPixels):
            rgb[331:459, 867:939]
        with self.assertRaises(rank._MissingPixels):
            np.asarray(rgb)

    def test_original_copy_for_clipped_nonstandard_or_cold(self):
        def full(image):
            snap = rank._snapshot(self.rec, image, self.field)
            self.assertIs(type(snap), np.ndarray)
            self.assertFalse(np.shares_memory(snap, image))
            np.testing.assert_array_equal(image, snap)

        full(self.frame[1:])
        full(self.frame.view(np.int8))
        with patch.dict(self.rec.points, {TILE: (10, 90)}):
            full(self.frame)
        self.field.recognizer.cache_clear()
        full(self.frame)
        self.assertEqual(self.field.recognizer.cache_info().misses, 0)
        with patch.object(self.field, "recognizer", Mock()):
            full(self.frame)
            self.field.recognizer.assert_not_called()

    def test_different_model_or_crop_cannot_confirm(self):
        snap = rank._snapshot(self.rec, self.frame, self.field)
        self.field.field_rows.side_effect = lambda model, image, *a, **kw: image[:, :, ::-1][331:459, 869:941]
        self.assertIsNone(rank._confirm(self.rec, None, {}, snap, self.field))
        self.field.field_rows.assert_called_once()
        self.field.recognizer.cache_clear()
        self.assertIsNone(rank._confirm(self.rec, None, {}, snap, self.field))
        self.field.field_rows.assert_called_once()

    def test_validated_geometry_follows_model_even_if_foot_differs(self):
        self.model.is_validated = lambda stage: True
        self.model._stage = lambda stage: "m02"
        self.model._anchor = Mock(return_value=(924, 429))
        snap = rank._snapshot(self.rec, self.frame, self.field)
        self.model._anchor.assert_called_once_with("m02", TILE, "normal")
        np.testing.assert_array_equal(snap[:, :, ::-1][321:449, 888:960], self.frame[321:449, 888:960, ::-1])
        with self.assertRaises(rank._MissingPixels):
            snap[:, :, ::-1][331:459, 868:940]


def report(doc, suffix=""):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT/(("source" if ROOT == BUNDLE else "bundle") + suffix + ".json")
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(path, doc)


def measure(samples, field):
    # Alternate ordering, and discard each result immediately as a normal
    # resolved read would. Excludes OCR, controller delays and model inference.
    times = {"full": [], "tile": []}
    for i in range(1200 + 50):
        rec, image = samples[i % len(samples)]
        for name in (("full", "tile") if i % 2 else ("tile", "full")):
            start = perf_counter_ns()
            if name == "full":
                image.copy()
            else:
                rank._snapshot(rec, image, field)
            elapsed = perf_counter_ns() - start
            if i >= 50:
                times[name].append(elapsed / 1000)
    return {name: dict(samples=len(values), p50Us=round(median(values), 3),
                       p95Us=round(quantiles(values, n=20)[18], 3))
            for name, values in times.items()}


def replay():
    os.environ["PATH"] = str(KIT/"runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(KIT)
    from PIL import Image
    from harness.screen.board import field
    from harness.screen.board_read import board_points
    from harness.screen.deploy import deployment_tiles, read_board
    from harness.screen.device.hud import read_json
    from harness.screen.read import CATALOG, Reader
    from ladder_performance import install_field_budget
    install_field_budget(2)
    model = field.recognizer()
    reader = Reader(CATALOG, read_json(KIT/"calib/slots.json"))
    frames = []
    for name in ("clear", "r9late"):
        with Image.open(ROOT/".runtime/trial10"/f"joint034-{name}.png") as source:
            rgb = source.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR)
            frames.append(np.asarray(rgb)[:, :, ::-1].copy())

    def points(stage):
        board = read_board(KIT/"calib"/f"board.{model._stage(stage)}.json")
        return board_points(board, deployment_tiles(reader.stages[stage], "normal"))

    samples, occupied = [], 0
    legal = points(STAGE)
    for tile, point in legal.items():
        rec = NS(stage=STAGE, tile=tile, points=legal)
        for image in frames:
            snap = rank._snapshot(rec, image, field)
            assert isinstance(snap, rank._TileImage) and not np.shares_memory(snap.pixels, image)
            opts = dict(include_empty=True, all_points=True)
            old = field.field_rows(model, image, STAGE, {tile: point}, {}, **opts)
            new = field.field_rows(model, snap, STAGE, {tile: point}, {}, **opts)
            assert new == old and len(new) == 1, (tile, old, new)
            occupied += int(new[0]["occupied"])
            assert np.array_equal(model._crop(image[:, :, ::-1], *point), model._crop(snap[:, :, ::-1], *point))
            samples.append((rec, image))

    # Check validated maps' native offsets on the same pixels. No occupancy
    # or strategy claim on other maps follows from these geometry checks.
    offsets = checked = 0
    for key in sorted(model.validated):
        stage = "act3autochess_" + key
        calibrated = points(stage)
        for tile in calibrated.keys() & model.gc.keys():
            rec = NS(stage=stage, tile=tile, points=calibrated)
            snap = rank._snapshot(rec, frames[0], field)
            center = model._anchor(key, tile, "normal")
            assert isinstance(snap, rank._TileImage)
            assert np.array_equal(model._crop(frames[0][:, :, ::-1], *center),
                                  model._crop(snap[:, :, ::-1], *center))
            checked += 1
            offsets += int(center != calibrated[tile])
    assert checked and occupied and len(samples) > occupied
    report(dict(offline=True, deviceInputs=0, archivedM01Frames=len(frames),
                identicalM01RowsAndCrops=len(samples), occupied=occupied,
                validatedMapCropChecksOnly=checked, differentAnchors=offsets,
                fullBytes=frames[0].nbytes, tileBytes=snap.pixels.nbytes,
                snapshotOnly=measure(samples, field)))


def integration():
    import test_desktop_read_timing as timing
    saved, stream = [], StringIO()
    original = rank._snapshot

    def observe(*args):
        result = original(*args)
        saved.append(isinstance(result, rank._TileImage))
        return result

    with TemporaryDirectory() as tmp, patch.object(rank, "_snapshot", observe), redirect_stdout(stream):
        directory = Path(tmp).resolve()/"trial"
        directory.mkdir()
        timing.replay(directory)
    doc = json.loads(stream.getvalue().splitlines()[-1])
    assert saved and all(saved) and doc["evidenceReads"] == 9 and not doc["evidenceErrors"]
    doc["rankTilePicks"] = len(saved)
    doc["comparison"] = "ReadTiming off vs on. Both paths include the rank snapshot optimization."
    report(doc, "-integration")


if __name__ == "__main__":
    if sys.argv[1:] in (["--frames"], ["--integration"]):
        flag = sys.argv.pop()
        if Path(sys.executable).resolve().parent != KIT/"runtime":
            raise SystemExit("Use the selected ArkHarness portable Python for offline replays")
        (replay if flag == "--frames" else integration)()
    else:
        unittest.main()
