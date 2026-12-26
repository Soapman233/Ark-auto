"""Read-only second-round shop and payment evidence."""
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
OUTPUT = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT / "runs/desktop/assessment052")).resolve()
sys.path[:0] = [str(APP / "tools"), str(KIT)]
import desktop_lesson_follow as lesson


from copy import deepcopy
import desktop_lesson_economy as eco


def packet(action="refresh"):
    funds,remaining,cost=eco._PROMPTS[action]
    cards=[dict(sold=False,name=v,price=1 if i==0 else 2)
           for i,v in enumerate(("维式重锤","艾丝黛尔","慕斯","角峰"))]
    rows=[]
    for i in range(4):
        after=i>=2
        slots=deepcopy(cards)
        if after:
            slots[1]["name"]="雪猎"
            if action=="upgrade":
                slots.append(dict(sold=False,name="拜松",price=2))
        rows.append(dict(kind="trainingHud",modeId=eco.TRAINING,frame=str(i)*64,round=2,
                         phase="shop" if after else action,funds=funds-cost if after else funds,
                         remaining=remaining,cost=None if after else cost,
                         level=2 if after and action=="upgrade" else 1,slots=slots,
                         sequence=i,atMs=1000+i*350,session="lesson",actionId="once"))
    return rows


def check(rows,action="refresh",seen=None):
    return eco.verify(rows[:2],rows[2:],session="lesson",action_id="once",action=action,issued_ms=1500,
                      seen=set() if seen is None else seen)


class Evidence(unittest.TestCase):
    def test_synthetic_transition_once_per_action_and_frame(self):
        for action in eco._PROMPTS:
            seen=set()
            rows=packet(action)
            r=check(rows,action,seen)
            self.assertTrue(r["visualOnly"])
            self.assertEqual(r["spent"],1 if action=="refresh" else 4)
            self.assertIsNone(check(rows,action,seen))
            for row in rows:
                row["actionId"]="other"
            self.assertIsNone(eco.verify(rows[:2],rows[2:],session="lesson",action_id="other",action=action,
                                         issued_ms=1500,seen=seen))

    def test_wrong_context_and_duplicate_capture_never_consumes_action(self):
        for i in range(4):
            for key,value in (("session","x"),("actionId","old"),("kind","joint"),("modeId","mode_multi_funny"),
                              ("round",3),("atMs",True),("sequence",6),("frame","bad"),
                              ("atMs",30000),("cost",True),("frame",str((i+1)%4)*64)):
                rows=packet()
                rows[i][key]=value
                seen=set()
                self.assertIsNone(check(rows,seen=seen),(i,key,value))
                self.assertFalse(seen)

    def test_unpaid_extra_spend_capacity_change_and_unchanged_goods(self):
        for change in (dict(funds=4),dict(funds=9),dict(remaining=6),dict(phase="upgrade"),
                       dict(level=2),dict(slots=packet()[0]["slots"])):
            rows=packet()
            for row in rows[2:]:
                row.update(change)
            self.assertIsNone(check(rows),change)
        rows=packet("upgrade")
        for row in rows[2:]:
            row.update(level=1,slots=row["slots"][:4])
        self.assertIsNone(check(rows,"upgrade"))

    def test_no_mixing_prompts_or_incomplete_records(self):
        self.assertIsNone(check(packet()[:2]+packet("upgrade")[2:]))
        self.assertIsNone(check(packet()[:3]))
        for key in list(packet()[0]):
            rows=packet()
            del rows[1][key]
            self.assertIsNone(check(rows),key)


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

    observations, timing, rejections = {}, {}, {}
    shots = {}
    for name in ("r1b","f44","f43","drag","f45","joint","status","select"):
        ctl.image=original(name)
        job=ctl.post_screencap().wait()
        assert job.succeeded
        image=job.get().copy()
        read=lesson.frame_ocr(tasker,image)
        earlier=lesson.observe(image,read)
        start=time.perf_counter()
        obs=eco.observe(image,read,observation=earlier)
        timing[name]=round((time.perf_counter()-start)*1000,2)
        if name not in ("r1b","f44"):
            assert obs is None,name
            continue
        assert obs==eco.observe(image,read)
        assert obs["frame"]==sha256(image.tobytes()).hexdigest()
        assert obs["level"]==1 and obs["round"]==2
        assert (obs["funds"],obs["remaining"],obs["cost"])==eco._PROMPTS[obs["phase"]]
        expected=(["维式重锤","艾丝黛尔","慕斯","角峰"] if name=="r1b" else ["坚守盾牌","雪猎",None,None])
        assert [s["name"] for s in obs["slots"]]==expected
        observations[name]=obs
        shots[name]=earlier
        missing=[[140,16,94,35],[443,21,74,24],[1185,512,42,35],[1246,371,28,36],[339,558,98,31],
                 [339,636,98,46],[482,662,133,42],[676,520,26,24]]
        if name=="f44":
            missing.extend([[800,588,104,60],[961,588,104,60]])
        for roi in missing:
            def without(area,single):
                return [] if area==roi else read(area,single)
            assert eco.observe(image,without,observation=earlier) is None,(name,roi)
        rejections[name]=len(missing)
        if name=="f44":
            assert eco.observe(image,read,observation=shots["r1b"]) is None
    assert ctl.attempts==0
    rows=packet()
    for index,record in enumerate(rows):
        record.update(observations["r1b" if index<2 else "f44"])
    assert check(rows) is None
    out=dict(offline=True,deviceInputs=0,verifiedLive=False,verifiedTransition=False,
             observations=observations,maskedRejections=rejections,
             incrementalMs=timing,attemptedMixedReplayRejected=True)
    dest=OUTPUT/"lesson-economy"
    dest.mkdir(exist_ok=True,parents=True)
    target=dest/("source.json" if ROOT==APP else "bundle.json")
    target.write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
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
