"""Offline supply confirmation checks. In-memory composites are not gameplay evidence."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT), str(ROOT/"tests")]
import desktop_supply_confirm as confirm
from test_desktop_supply_view import FILE, Fixture, image

SINGLE = ROOT / ".runtime/court-mumu-01/1797769470464.png"
OTHER = [ROOT/".runtime/court-mumu-01/1797769468396.png", SINGLE,
         ROOT/".runtime/live-steps/1797748641215.png",
         *(ROOT/".runtime/trial10"/f"joint034-{n}.png" for n in ("r3", "pick", "9check", "11a"))]


def synthetic(image, slot, *, offset=0):
    """Return a new BGR fixture with the solo button below one original PC card."""
    import numpy as np
    from PIL import Image
    assert image.shape == (720, 1280, 3) and 0 <= slot < 6 and -15 <= offset <= 4
    result = image.copy()
    with Image.open(SINGLE) as source:
        bar = source.convert("RGB").crop((514, 459, 803, 513)).resize((258, 48))
    x, y = 220 + slot % 3 * 308, 333 + slot // 3 * 267 + offset
    result[y:y+48, x:x+258] = np.asarray(bar)[:, :, ::-1]
    return result


class Sample(Fixture):
    def __init__(self, slot=0, offset=0):
        super().__init__()
        self.labels = []
        if slot is not None:
            self.image = synthetic(self.image, slot, offset=offset)
            box = (286 + slot%3*308, 340 + slot//3*267 + offset, 121, 31)
            self.labels.append(NS(text="☑确认选择", box=box, score=.923472))

    def rows(self, name, *, roi):
        if roi[0] == 214:
            return [r for r in self.labels if roi[1] == (556 if r.box and r.box[1] >= 556 else 289)]
        return super().rows(name, roi=roi)


class Confirmation(unittest.TestCase):
    def test_reuse_only_for_identical_unselected_labels(self):
        f, names, seen = Sample(None), [], []
        origin = f.rows
        def rows(name, *, roi):
            seen.append(tuple(roi))
            out = origin(name, roi=roi)
            if roi[2:] == [157,37] and out:
                out[0].box = tuple(roi)
            return out
        f.rows = rows
        offers, boxes, clear = confirm.observe(f, f.reader, names=names)
        self.assertTrue(clear)
        self.assertEqual(len(names), 6)
        self.assertEqual(seen.count((971,24,147,32)), 1)
        seen.clear()
        f.image[157, 317, 0] ^= 1
        self.assertEqual(confirm.observe(f, f.reader, names=names, selected=5), (offers,boxes,True))
        self.assertEqual([r[:2] for r in seen if r[2:] == (157,37)], [(316,154),(932,421)])
        self.assertEqual(seen.count((971,24,147,32)), 1)
        f.data[932,421] = "未知"
        self.assertIsNone(confirm.observe(f, f.reader, names=names, selected=5)[0])
        f.data[971,24] = "正在决策"
        self.assertIsNone(confirm.observe(f, f.reader, names=names, selected=5)[0])

    def test_wait_requires_other_turn_on_same_screen(self):
        f = Sample(None)
        f.data[971,42] = "正在决策…"
        self.assertFalse(confirm.grid.wait_for_teammate(f))
        del f.data[971,24]
        self.assertTrue(confirm.grid.wait_for_teammate(f))
        f.data[158,23] = "道具补给"
        self.assertFalse(confirm.grid.wait_for_teammate(f))
        f.hit = lambda key: key in ("Supply.Screen","Recovery.Notice")
        with self.assertRaisesRegex(RuntimeError, "离页"):
            confirm.grid.wait_for_teammate(f)

    def test_only_original_clear_page_passes_preselection(self):
        f = Sample(None)
        self.assertTrue(confirm.no_confirm(f))
        for slot in range(6):
            self.assertIsNone(confirm.confirm_box(f, slot))
        f.labels = [NS(text="确认", box=(593,340,121,31), score=.42)]
        self.assertFalse(confirm.no_confirm(f))
        f.labels.clear()
        f.image[353:371, 280:370] = 202  # A partially drawn button with no OCR.
        self.assertFalse(confirm.no_confirm(f))

    def test_each_observed_box_and_vertical_shift(self):
        for slot in range(6):
            for offset in (0, -12, 3):
                with self.subTest(slot=slot, offset=offset):
                    f = Sample(slot, offset)
                    self.assertFalse(confirm.no_confirm(f))
                    self.assertEqual(confirm.confirm_box(f, slot), f.labels[0].box)
                    self.assertIsNone(confirm.confirm_box(f, (slot+1)%6))
        for s in (True, False, 1.0, -1, 6, None):
            self.assertIsNone(confirm.confirm_box(f, s))

    def test_reject_partial_duplicate_and_foreign_labels(self):
        f = Sample()
        target = f.labels[0]
        for text in ("确认", "确认领取", "确认选择其他", "✔", "取消", "确认 选择", None):
            target.text = text
            self.assertIsNone(confirm.confirm_box(f, 0))
            self.assertFalse(confirm.no_confirm(f))
        target.text = "确认选择"
        for score in (.84, None, float("nan"), 1.01):
            target.score = score
            self.assertIsNone(confirm.confirm_box(f, 0))
        target.score = .98
        f.labels.append(NS(text="✓ 确认选择", score=.99, box=(901,607,121,31)))
        self.assertIsNone(confirm.confirm_box(f, 0))
        f.labels.pop()
        for wrong in ((590,340,121,31), (286,319,121,31), (286,340,121,3),
                      (286,340,12,31), (286,340,0,0), (286,340,True,31), None):
            target.box = wrong
            self.assertIsNone(confirm.confirm_box(f, 0))

    def test_wrong_page_or_changed_grid(self):
        for path in OTHER:
            f = Sample()
            f.image = image(path)  # Even a false title and turn OCR cannot override the geometry.
            self.assertIsNone(confirm.confirm_box(f, 0))
            self.assertFalse(confirm.no_confirm(f))
        for change in ("scene", "notice", "turn", "title", "otherCard", "moved", "shape"):
            f = Sample()
            if change == "scene": f.scene = lambda: "tacticSelection"
            if change == "notice": f.hit = lambda key: key in ("Supply.Screen", "Recovery.Notice")
            if change == "turn": f.data[971,24] = "正在决策"
            if change == "title": f.data[158,23] = "道具补给"
            if change == "otherCard": f.image[400:494,540:618] = 60
            if change == "moved": f.image[120:132,220:478] = 15
            if change == "shape": f.image = f.image[:-1]
            self.assertFalse(confirm.no_confirm(f), change)
            self.assertIsNone(confirm.confirm_box(f, 0), change)

    def test_real_ink_and_only_one_button_required(self):
        for change in ("blank", "dark", "red", "wide", "second", "partial", "missing"):
            f = Sample()
            if change == "blank": f.image[333:381,220:478] = 245
            if change == "dark": f.image[333:381,220:478] //= 2
            if change == "red": f.image[333:381,220:478] = (30,30,240)
            if change == "wide": f.image[333:381,470:530] = 238
            if change == "second": f.image = synthetic(f.image, 5)
            if change == "partial": f.image[336:364,220:265] = 85
            if change == "missing": f.labels.clear()
            self.assertFalse(confirm.no_confirm(f), change)
            self.assertIsNone(confirm.confirm_box(f, 0), change)


def frames():
    assert __debug__ and Path(confirm.__file__).resolve().is_relative_to(APP)
    out = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment058")).resolve()/"supply-confirm"
    os.environ["PATH"] = str(KIT/"runtime")+os.pathsep+os.environ["PATH"]
    os.chdir(KIT)
    from harness.screen.native import OfflineController, Frame
    from harness.screen.session import SessionRecognizers, task_recognition, run
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker

    source = image(FILE)
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    ctrl = OfflineController(source)
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    res = Resource()
    assert res.use_cpu()
    for folder in ("resource", "resource_pc", "resource_pc_keys"):
        assert res.post_bundle(KIT/folder).wait().succeeded
    tasker = Tasker()
    assert tasker.bind(res, ctrl)
    tasker.screen_recognizers = SessionRecognizers(res)
    doc = dict(offline=True, deviceInputs=0, realConfirmationObserved=False,
               originals=[dict(file=p.relative_to(ROOT).as_posix(), sha256=sha256(p.read_bytes()).hexdigest())
                          for p in [FILE]+OTHER], synthetic=[], rejected=[])

    class Check:
        done = False

        def analyze(self, context, args):
            frame = Frame(context, args.image)
            assert confirm.no_confirm(frame)
            assert confirm.confirm_box(frame, 0) is None
            for slot in range(6):
                sample = synthetic(source, slot)
                frame = Frame(context, sample)
                box = confirm.confirm_box(frame, slot)
                if not box:
                    print("Miss", slot, list(confirm._bands(sample)), confirm._page(frame),
                          [(r.text, r.score, tuple(r.box)) for r in confirm._labels(frame)], flush=True)
                assert box and not confirm.no_confirm(frame), slot
                assert confirm.confirm_box(frame, (slot+1)%6) is None
                doc["synthetic"].append(dict(slot=slot, box=box))
            for path in OTHER:
                frame = Frame(context, image(path))
                assert not confirm.no_confirm(frame) and confirm.confirm_box(frame, 1) is None, path
                doc["rejected"].append(path.name)
            self.done = True
            return (0, 0, 1, 1)

    probe = Check()
    with task_recognition(tasker, "ArkNavigation", probe):
        label = "Test.SupplyConfirmObserve"
        job = run(tasker, label, {label: dict(recognition="Custom", custom_recognition="ArkNavigation",
                  custom_recognition_param=label, action="DoNothing", pre_delay=0, post_delay=0, timeout=150)})
    assert job.succeeded and probe.done and len(doc["synthetic"]) == 6
    out.mkdir(parents=True, exist_ok=True)
    dest = out/("source.json" if APP == ROOT else "bundle.json")
    dest.write_text(json.dumps(doc, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    print(dest, "1 clear grid, 6 synthetic positives, 6 wrong-slot negatives,", len(OTHER), "other pages")


if __name__ == "__main__":
    frames() if "--frames" in sys.argv else unittest.main()
