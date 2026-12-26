"""Verify the tutorial's sold slot and deployment evidence on native Maa captures."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP / "tools"), str(KIT)]
import desktop_lesson_move as move


class SoldTests(unittest.TestCase):
    def accepts(self, *, change=None, guide="deploy", rnd=1, price=.33, funds="1",
                label="", color=1.1, marker="[ NO INFO ]", score=.95):
        # Numerical OCR and colour statistics only. The replay below uses original images.
        obs = NS(change=change, guide=guide, rnd=rnd)
        rows = {
            ((1002,522,24,21),True): [NS(text="7",score=price)],
            ((1185,512,42,35),True): [NS(text=funds,score=.99)],
            ((942,667,139,36),False): [NS(text=label,score=.99)] if label else [],
            ((964,586,104,64),False): [NS(text=marker,score=score)]
        }
        image = MagicMock()
        image.__getitem__.return_value.std.return_value.mean.return_value = color
        return move._sold(image, lambda roi,single: rows[(tuple(roi),single)], obs)

    def test_weak_price_requires_independent_empty_slot_evidence(self):
        self.assertTrue(self.accepts())
        for case in (dict(price=.5), dict(price=-.1), dict(price=float("nan")),
                     dict(funds="2"), dict(label="拜松"), dict(color=3.),
                     dict(marker="[ NO INFO 1"), dict(score=.899)):
            with self.subTest(case=case):
                self.assertFalse(self.accepts(**case))

    def test_fallback_is_scoped_to_deployment(self):
        for case in (dict(guide="bench"), dict(guide="shop"), dict(rnd=2),
                     dict(change="purchase_preview")):
            with self.subTest(case=case):
                self.assertFalse(self.accepts(**case))


def frames(*, benchmark=False, fast=True):
    from ladder_performance import install_field_budget
    install_field_budget(2)
    from PIL import Image
    import numpy as np
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from maa.resource import Resource
    from harness.screen.native import OfflineController

    class Passive(OfflineController):
        attempts = 0

        def refuse(self, *args):
            self.attempts += 1
            return False

        click = touch_down = touch_move = touch_up = swipe = press_key = refuse

    def original(name):
        filename = "joint034-clear.png" if name == "joint" else f"training034-{name}.png"
        with Image.open(ROOT / ".runtime/trial10" / filename) as src:
            assert src.size == (1920,1080), (filename,src.size)
            return np.asarray(src.convert("RGB"))[:,:,::-1].copy()

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    ctl = Passive(original("f39"))
    assert ctl.set_screenshot_target_long_side(1280) and ctl.post_connection().wait().succeeded
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT / "resource").wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource,ctl)
    from time import perf_counter, process_time
    start = perf_counter()
    if fast:
        import desktop_text
        accelerated=desktop_text.attach(tasker,KIT)
        assert accelerated is not None
        assert desktop_text.warm(tasker,tutorial=True)
    reader = move.Reader(tasker)
    init_ms = round((perf_counter()-start)*1000,3)

    def capture(name):
        ctl.image = original(name)
        job = ctl.post_screencap().wait()
        assert job.succeeded, name
        frame = job.get().copy()
        assert frame.shape == (720,1280,3), name
        return frame

    premature = ("f36","f37","f38","f39")
    for name in premature:
        assert reader.inspect(capture(name)) is None, name

    evidence = {}
    for name in ("f40","f41","f42","drag"):
        image = capture(name)
        item = reader.inspect(image)
        assert item and item["frame"] == sha256(image.tobytes()).hexdigest(), name
        assert item["id"] == "chess_char_1_14_a" and item["sourceSlot"] == 9, name
        assert item["handChecked"] == 10 and item["boardChecked"] == 19, name
        assert all(.8 <= item[k] <= 1 for k in ("score","tierScore","otherEmptyMin")), name
        assert 0 <= item["targetEmpty"] <= .2, name
        assert item["tile"] == (None if name == "f41" else (10,4)), name
        if name == "drag":
            assert item["phase"] == "deployed_bonds" and item["facing"] == "RIGHT"
            assert .8 <= item["facingScore"] <= 1
            similarity = reader.matches(image,evidence["f40"],evidence["f42"])
            assert similarity and len(similarity) == 2
        else:
            assert item["phase"] == "deploy_prompt" and item["facing"] is None, name
        evidence[name] = item
    assert len({v["frame"] for v in evidence.values()}) == 4

    rejected = ("f43","r1b","f44","f45","status","joint")
    for name in rejected:
        image = capture(name)
        try:
            reader.inspect(image)
        except move.Unconfirmed:
            continue
        raise AssertionError(f"Expected Unconfirmed on {name}")
    if benchmark:
        # Repeated archive observations measure cost only. Never use them to
        # supply a second receipt or to measure independent recognition accuracy.
        from statistics import median
        from math import ceil
        raw={k:original(k) for k in evidence}
        measures={k:[] for k in raw}
        cpu,wall=process_time(),perf_counter()
        for _ in range(10):
            for name,frame in raw.items():
                t=perf_counter()
                ctl.image=frame
                job=ctl.post_screencap().wait()
                assert job.succeeded
                image=job.get()
                move._digest(image)
                if name=="drag":
                    assert reader.picker(image) is None
                result=reader.inspect(image)
                if name=="drag":
                    assert reader.matches(image,evidence["f40"],evidence["f42"])==similarity
                elapsed=(perf_counter()-t)*1000
                assert result and result["frame"]==evidence[name]["frame"]
                measures[name].append(round(elapsed,3))
        duration=perf_counter()-wall
        processing=process_time()-cpu
        assert ctl.attempts==0
        def summary(values):
            return dict(n=len(values),medianMs=round(median(values),3),
                        p95Ms=sorted(values)[ceil(len(values)*.95)-1],maxMs=max(values))
        out=dict(offline=True,deviceInputs=0,realAfterFrames=1,verifiedLive=False,
                 included="Maa resize / digest / OCR / board / picker and appearance on post image",
                 excluded="disk decode / emulator capture / game animation / transport / foreground / network",
                 samples=measures,summary={k:summary(v) for k,v in measures.items()},
                 overall=summary(sum(measures.values(),[])),wallSec=round(duration,3),
                 cpuSec=round(processing,3),cpuCores=round(processing/duration,3),readerInitMs=init_ms)
        out["text"]=accelerated.stats if fast else None
        dest=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment048"))/"lesson-move"
        dest.mkdir(parents=True,exist_ok=True)
        target=dest/(("latency-" if fast else "baseline-")+("source.json" if APP==ROOT else "bundle.json"))
        target.write_text(json.dumps(out,indent=2)+"\n",encoding="utf8")
        return out
    assert ctl.attempts == 0
    return dict(offline=True,deviceInputs=0,resize="Maa 1920x1080 -> 1280x720",
                noPrompt=premature,rejected=rejected,appearance=similarity,
                evidence={n:{k:v for k,v in item.items() if k!="chip"} for n,item in evidence.items()},
                realAfterFrames=1,verifiedDeployment=False,verifiedLive=False)


if __name__ == "__main__":
    if sys.argv[1:] in (["--frames"],["--latency"],["--baseline"]):
        benchmark=sys.argv[1]!="--frames"
        fast=sys.argv[1]!="--baseline" and (APP/"tools/desktop_text.py").is_file()
        sys.argv = sys.argv[:1]
        os.environ.update(PATH=str(KIT / "runtime")+os.pathsep+os.environ["PATH"],
                          OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2",
                          OMP_WAIT_POLICY="PASSIVE",KMP_BLOCKTIME="0",OPENCV_FOR_THREADS_NUM="1")
        os.chdir(KIT)
        print(json.dumps(frames(benchmark=benchmark,fast=fast),ensure_ascii=False))
    else:
        unittest.main()
