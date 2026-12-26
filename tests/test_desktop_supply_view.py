"""Real PC supply grid, native readers and in-memory fault injection only."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_supply_view as view

FILE = (ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark/maa/on_error"
        / "2026.12.21-22.39.36.979942_DeviceCache.png")
NAMES = ("瓶装烈性反应", "驮兽储蓄罐", "寻呼模块", "动能单手弩", "盟约之币", "天马之枪")
CODES = ("5_10", "3_11", "4_01", "4_13", "1_03", "6_01")
KINDS = (None, "consume_on_equip", "consume_on_equip", None, "consume_on_equip", "passive")
EXPECTED = [dict(idx=i, id=f"chess_item_{code}_e_a", name=name, tier=int(code[0]), kind=kind)
            for i, (code, name, kind) in enumerate(zip(CODES, NAMES, KINDS))]


def image(path):
    import numpy as np
    from PIL import Image
    with Image.open(path) as src:
        return np.asarray(src.convert("RGB").resize((1280, 720)))[:, :, ::-1].copy()


class Fixture:
    def __init__(self):
        self.image = image(FILE)
        self.scene = lambda: "equipmentSelection"
        self.hit = lambda name: name == "Supply.Screen"
        self.reader = NS(shop_names={c["name"]: [("item", c["id"], c)] for c in EXPECTED})
        self.data = {(158, 23): "机密商店", (971, 24): "当前轮到你决策",
                     (1156, 365): "收起", (1141, 18): "28"}
        self.data.update({(316+i%3*308, 154+i//3*267): name for i, name in enumerate(NAMES)})

    def rows(self, name, *, roi):
        value = self.data.get(tuple(roi[:2]))
        return [NS(text=value, score=.99)] if value else []


class SupplyTests(unittest.TestCase):
    def test_item_resolution(self):
        f = Fixture()
        self.assertEqual(view.read_grid(f, f.reader), EXPECTED)
        f.reader.shop_names[NAMES[1]].append(("item", "gold", dict(isGolden=True)))
        self.assertEqual(view.read_grid(f, f.reader), EXPECTED)
        f.reader.shop_names[NAMES[1]].append(("item", "duplicate", dict(tier=3)))
        self.assertIsNone(view.read_grid(f, f.reader))

    def test_hidden_or_changed_turn(self):
        f = Fixture()
        for key in list(f.data):
            if key == (1141, 18):
                continue
            old = f.data.pop(key)
            self.assertIsNone(view.read_grid(f, f.reader))
            f.data[key] = old
        for bad in ("Recovery.Notice", "Result.EndPanel", "Scene.Obstruction"):
            f.hit = lambda name: name in ("Supply.Screen", bad)
            self.assertIsNone(view.read_grid(f, f.reader))
        f.hit = lambda name: name == "Supply.Screen"
        f.scene = lambda: "tacticSelection"
        self.assertIsNone(view.read_grid(f, f.reader))

    def test_conflicting_clock(self):
        f = Fixture()
        self.assertEqual(view.read_seconds(f), 28)
        for bad in ("18", "028", "2B", "", "8"):
            f.data[1141, 18] = bad
            self.assertIsNone(view.read_seconds(f))
        f.data[1141, 18] = "28"
        for y, x, value in [(43, 1160, [255,255,255]), (29,1134,[196,255,0]), (32,1169,[10,80,255])]:
            f.image = image(FILE)
            f.image[y:y+4,x-1:x+3] = value
            self.assertIsNone(view.read_seconds(f))
        f.image = f.image[1:]
        self.assertIsNone(view.read_seconds(f))
        self.assertIsNone(view.read_grid(f, f.reader))


def frames():
    out = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment058")).resolve()/"supply-view"
    assert __debug__ and Path(view.__file__).resolve().is_relative_to(APP)
    os.environ["PATH"] = str(KIT/"runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(KIT)
    from harness.screen.native import OfflineController, Frame
    from harness.screen.session import SessionRecognizers, task_recognition, run
    from harness.screen.read import Reader
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker

    source = image(FILE)
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    controller = OfflineController(source)
    assert controller.set_screenshot_use_raw_size(True) and controller.post_connection().wait().succeeded
    reader = Reader(KIT/"engines/newsim-lifted/data/versions/act3autochess-v3_1_1",
                    json.loads((KIT/"calib/slots.json").read_bytes()))
    res = Resource()
    assert res.use_cpu()
    for folder in ("resource", "resource_pc", "resource_pc_keys"):
        assert res.post_bundle(KIT/folder).wait().succeeded
    tasker = Tasker()
    assert tasker.bind(res, controller)
    tasker.screen_recognizers = SessionRecognizers(res)
    doc = dict(offline=True, deviceInputs=0, realConfirmationObserved=False,
               archive=str(FILE.relative_to(ROOT)), sha256=hashlib.sha256(FILE.read_bytes()).hexdigest(),
               negatives=[], reads=[])

    class Observe:
        completed = False

        def analyze(self, context, args):
            doc["nativeThreeSlot"] = reader.read(Frame(context, args.image)).get("equipmentOffers")
            for _ in range(3):
                t = time.perf_counter()
                frame = Frame(context, args.image)
                cards = view.read_grid(frame, reader)
                seconds = view.read_seconds(frame)
                doc["reads"].append(dict(seconds=seconds, cards=cards,
                                         ms=round((time.perf_counter()-t)*1000, 2)))
                assert cards == EXPECTED and seconds == 28
            masks = dict(turn=(971,24,147,32), title=(158,23,157,50), collapsed=(1156,365,50,28))
            for i in range(6):
                x, y = 220+i%3*308, 120+i//3*267
                masks[f"hiddenName{i}"] = (x+96, y+34, 157, 37)
                masks[f"hiddenIcon{i}"] = (x+17, y+20, 64, 65)
                masks[f"inverted{i}"] = (x+96, y+71, 139, 16)
                masks[f"dimmed{i}"] = (x, y, 258, 217)
            for key, (x, y, w, h) in masks.items():
                sample = source.copy()
                region = sample[y:y+h, x:x+w]
                if key.startswith("dimmed"):
                    region //= 2
                else:
                    region[:] = 190 if key.startswith("inverted") else 0
                assert view.read_grid(Frame(context, sample), reader) is None, key
                doc["negatives"].append(key)
            for key in ("joint034-r9late", "joint034-mid3", "joint034-r3end"):
                sample = image(ROOT/".runtime/trial10"/(key+".png"))
                assert view.read_grid(Frame(context, sample), reader) is None, key
                doc["negatives"].append(key)
            self.completed = True
            return (0, 0, 1, 1)

    probe = Observe()
    with task_recognition(tasker, "ArkNavigation", probe):
        label = "Test.ObserveOnly"
        job = run(tasker, label, {label: dict(recognition="Custom", custom_recognition="ArkNavigation",
                  custom_recognition_param=label, action="DoNothing", pre_delay=0, post_delay=0)})
    assert job.succeeded and probe.completed and len(doc["negatives"]) == 30
    out.mkdir(parents=True, exist_ok=True)
    dest = out/("source.json" if APP == ROOT else "bundle.json")
    dest.write_text(json.dumps(doc, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    print(dest, "1 original, 3 reads", [r["ms"] for r in doc["reads"]], "30 negatives")


if __name__ == "__main__":
    frames() if "--frames" in sys.argv else unittest.main()
