"""Guard the scoped joint hand scanner. --replay uses archived pixels only."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns, process_time_ns
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(APP / "tools"))
import desktop_fastview as fast


@contextmanager
def fake_modules():
    """No optional dependencies for public checks of the activation gate."""
    scan = NS(__file__=__file__, empty_slots=Mock())
    hand = NS(empty_slots=scan.empty_slots)
    with patch.dict(sys.modules, {"numpy": NS(), "harness.screen": NS(hand=hand),
                                  "harness.screen.recognition": NS(slot_scan=scan)}):
        yield hand, scan


class ScopedHandScanTests(unittest.TestCase):
    def test_disabled_does_not_load_engine(self):
        with patch.dict(sys.modules, {"numpy": None, "harness.screen": None}):
            with fast.joint_hand_scan(False) as active:
                self.assertFalse(active)

    def test_unknown_or_unreadable_digest_keeps_original(self):
        with fake_modules() as (hand, scan):
            for read in (dict(return_value=b"unknown"), dict(side_effect=OSError("missing"))):
                with patch.object(Path, "read_bytes", **read), fast.joint_hand_scan(True) as active:
                    self.assertFalse(active)
                    self.assertIs(hand.empty_slots, scan.empty_slots)

    def test_exception_restores_binding_and_nested_scope_never_stacks(self):
        # Pin only the gate for this dependency-free binding test. Replay below
        # uses the selected kit's real digest, module and template data.
        digest = "62c651a7c6828c5522b195ac469b7d2c06c6d5bdc4076cdcbfc1defce8edaed6"
        with fake_modules() as (hand, scan), patch("hashlib.sha256") as hasher:
            hasher.return_value.hexdigest.return_value = digest
            original = scan.empty_slots
            with self.assertRaisesRegex(RuntimeError, "fixture"):
                with fast.joint_hand_scan(True) as active:
                    self.assertTrue(active)
                    installed = hand.empty_slots
                    self.assertIsNot(installed, original)
                    with fast.joint_hand_scan(True) as nested:
                        self.assertFalse(nested)
                        self.assertIs(hand.empty_slots, installed)
                    self.assertIs(scan.empty_slots, original)
                    raise RuntimeError("fixture")
            self.assertIs(hand.empty_slots, original)


def controls(np, hand, scan, centers):
    """Compare the installed production wrapper to the kit's actual scan."""
    original = scan.empty_slots
    assert hand.empty_slots is original
    refs = scan.empty_references("hand")
    assert refs.dtype == np.int16 and refs.shape == (1240, 288, 3)
    image = np.zeros((720, 1280, 3), np.uint8)
    assert len(centers) == 10
    with fast.joint_hand_scan(True) as active:
        assert active and hand.empty_slots is not original and scan.empty_slots is original
        for column in range(6):
            for index, (x, y) in enumerate(centers):
                image[y-86:y+38, x-24:x+24] = refs[124*index:124*(index+1), 48*column:48*(column+1)]
            for blocked in (False, True):
                if blocked:
                    for x, y in centers[::2]:
                        image[y-86:y+38, x-24:x+24] = 255
                expected = list(range(1, 10, 2) if blocked else range(10))
                assert original(image, "hand", centers) == hand.empty_slots(image, "hand", centers) == expected

        # 124 * 48 * .035 = 208.32 pixels. Exactly 16 does not count as >16.
        # The second cell is exactly mean 3, the third exceeds it by one pixel.
        synthetic = np.full_like(refs, 127)
        image.fill(127)
        for index, (x, y) in enumerate(centers):
            cell = image[y-86:y+38, x-24:x+24]
            if index in (1, 2):
                cell[:, :, 0] = 130
                if index == 2:
                    cell[-1, -1, 0] = 131
            elif index == 3:
                cell[:, :, 1] = 123
            elif index in (4, 5, 6, 7):
                count = 208 if index == 4 else 209
                diff = {4: 17, 5: 17, 6: 16, 7: -17}[index]
                cell[:, :, index % 3].flat[:count] = 127 + diff
            elif index == 8:
                cell[:] = 125
            elif index == 9:
                cell[:, :, 2] = 142
        with patch.object(scan, "empty_references", return_value=synthetic):
            hits = hand.empty_slots(image, "hand", centers)
            assert hits == original(image, "hand", centers) == [0, 1, 4, 6, 8]
    assert hand.empty_slots is original

    # Sentinel distinguishes a fallback from a coincidentally equal result.
    native = Mock(return_value=object())
    with patch.object(hand, "empty_slots", native), patch.object(scan, "empty_slots", native), \
            fast.joint_hand_scan(True) as active:
        assert active

        def fallback(pixels=image, area="hand", points=centers, indices=None):
            native.reset_mock()
            assert hand.empty_slots(pixels, area, points, indices) is native.return_value
            native.assert_called_once_with(pixels, area, points, indices)

        fallback(area="rack")
        fallback(pixels=image[:-1])
        fallback(pixels=image.astype(np.int16))
        fallback(points=centers[:-1])
        fallback(indices=[3, 7])
        fallback(indices=[])
        with patch.dict(scan.PATCHES, hand=(-24, -85, 24, 38)):
            fallback()
        for other in (None, refs[:, :-48], refs.astype(np.float32)):
            with patch.object(scan, "empty_references", return_value=other):
                fallback()
    assert scan.empty_slots is hand.empty_slots is original
    return dict(slots=10, templates=6, atlasComparisons=12, thresholdHits=hits, fallbacks=10)


def replay():
    if not __debug__ or Path(fast.__file__).resolve().parent != APP / "tools":
        raise RuntimeError("Select the desktop build and run with assertions enabled")
    out = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT / "runs/desktop/assessment062")).resolve() / "hand-scan"
    sys.path.insert(0, str(KIT))
    os.environ.update(PATH=str(KIT / "runtime") + os.pathsep + os.environ["PATH"],
                      OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", OMP_WAIT_POLICY="PASSIVE")
    import numpy as np
    from PIL import Image
    from harness.screen import hand
    from harness.screen.recognition import slot_scan
    from harness.screen.read import CATALOG, Reader
    from harness.screen.device.hud import read_json
    from ladder_performance import install_field_budget

    install_field_budget(1)
    assert hand.recognizer() is not None
    reader = Reader(CATALOG, read_json(KIT / "calib/slots.json"))
    reader.stage_hint = "act3autochess_m01"
    centers = reader.slots["hand"]["centersByView"]["normal"]
    checks = controls(np, hand, slot_scan, centers)
    frames = {
        "r9late": "b42dcb1a2e38afcd4ef871899496a1fe3243c729dd8f803768be3d5062bfa3ab",
        "clear": "95cb31e2506e58cb7a5466123528511b1b5eaf10959655094366456e965bbce5",
    }
    timings = []
    results = {}
    for index, (tag, digest) in enumerate(frames.items()):
        path = ROOT / f".runtime/trial10/joint034-{tag}.png"
        assert sha256(path.read_bytes()).hexdigest() == digest
        with Image.open(path) as image:
            pixels = np.asarray(image.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR))[:, :, ::-1].copy()
        pixels.flags.writeable = False
        hud = dict(round=10, funds=11, remaining=1, stageId=reader.stage_hint)
        truth = hand.bare_hand(reader, pixels, dict(hud))
        assert set(truth) == {"hud", "empty", "bench", "variants"} and truth["bench"]
        results[tag] = dict(sha256=digest, output=truth)
        # Cold reloads the atlas, not the model. Startup and wrapper install
        # are once per worker and excluded from individual scan timings.
        for cold in (True, False):
            for iteration in range(8):
                row = dict(frame=tag, cold=cold, iteration=iteration)
                for enabled in ((False, True) if (iteration + index) % 2 == 0 else (True, False)):
                    if cold:
                        slot_scan.empty_references.cache_clear()
                    with fast.joint_hand_scan(enabled) as active:
                        assert active is enabled
                        start, cpu = perf_counter_ns(), process_time_ns()
                        observed = hand.bare_hand(reader, pixels, dict(hud))
                        elapsed = (perf_counter_ns() - start) / 1e6
                        cpu_ms = (process_time_ns() - cpu) / 1e6
                    assert hand.empty_slots is slot_scan.empty_slots
                    assert observed == truth, (tag, cold, iteration, enabled)
                    row["enabled" if enabled else "original"] = dict(wallMs=elapsed, cpuMs=cpu_ms)
                timings.append(row)
    summary = {}
    for label, cold in (("cold", True), ("warm", False)):
        samples = [r for r in timings if r["cold"] is cold]
        base = [r["original"]["wallMs"] for r in samples]
        trial = [r["enabled"]["wallMs"] for r in samples]
        summary[label] = dict(pairs=len(samples), originalMs=median(base), enabledMs=median(trial),
                              pairedSavedMs=median(a-b for a, b in zip(base, trial)),
                              faster=sum(a>b for a, b in zip(base, trial)))
    report = dict(offline=True, deviceInputs=0, enabled=True, equal=True, controls=checks,
                  frames=results, atlasOnlyCold=True, summary=summary, timings=timings)
    out.mkdir(parents=True, exist_ok=True)
    label = "source" if APP == ROOT else "bundle"
    (out / (label + ".json")).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print("PASS", label, "hand scan", json.dumps(summary))


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        replay()
    else:
        unittest.main()
