"""Exercise introductory training with an in-memory controller only."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(BUNDLE/"tools")]
import desktop_course as course
from desktop_tutorial import Observation
from desktop_worker import Report, Guard, KIT

sys.path.insert(0, str(KIT))


def request(entry="briefing_ready"):
    return dict(session="in-memory", mode="training", start="trainingLesson",
                confirmed=True, device="adb", token=course.TOKEN, modeId="mode_training_2",
                entry=entry, phase=course.PHASE[entry])


def page(name, i):
    import numpy as np
    phase = course.PHASE[name]
    change = dict(selection="strategy_screen", squad="empty_squad", preparation="initial_shop").get(phase)
    if name in ("squad_count","squad_ready"):
        change = "wisadel_selected"
    if name in ("trait","purchase_bison"):
        change = "purchase_preview"
    if name in ("bench","deploy"):
        change = "slot_empty_funds_1"
    obs = Observation(str(i), "trainingGuide", phase, phase, 1 if phase=="preparation" else None,
                      cue=name if name in course.CONTROLS else None, change=change,
                      portrait=np.arange(36).reshape(6,6) if phase=="preparation" else None)
    return course.Page(obs, name, i, None if name in course.CONTROLS else 45)


class CourseTests(unittest.TestCase):
    def test_only_current_guide_on_primary_mumu(self):
        req = request()
        self.assertEqual(course.validate(req),"briefing_ready")
        for change in (dict(confirmed=1), dict(device="pc"), dict(token="127.0.0.1:16416"),
                       dict(modeId="mode_multi_funny"), dict(replay=True), dict(source="image"),
                       dict(mode="joint"), dict(start="jointBriefing"), dict(phase="selection"),
                       dict(entry="purchase_bison",phase="preparation"),dict(entry="bench",phase="preparation"),
                       dict(entry="deploy"), dict(style="court")):
            with self.assertRaises(ValueError):
                course.validate(dict(req, **change))

    def test_synthetic_all_pages_separate_before_and_after(self):
        # This checks state transitions only, not OCR quality or an actual game.
        c = course.Course("environment")
        clicks = []
        for n,name in enumerate(course.PAGES):
            for i in range(3):
                p = page(name,3*n+i+1)
                e = c.step(p)
                if e["status"] == "intent":
                    self.assertEqual(len(set(e["before"])),2)
                    c.submitted(name)
                    clicks.append(name)
            if c.closed:
                break
        self.assertEqual(clicks,list(course.PAGES[:-2]))
        self.assertEqual(c.completed,clicks)
        self.assertEqual(c.step(page("deploy",90))["status"],"stopped")

    def test_rejection_does_not_allow_new_input(self):
        for kind in ("joint", "trainingMenu", "interrupted", "exitPrompt"):
            c = course.Course("preview_bison")
            p=page("preview_bison",1)
            c.step(p)
            self.assertEqual(c.step(replace(p,obs=replace(p.obs,kind=kind)))["status"],"stopped")
            self.assertEqual(c.step(page("preview_bison",3))["status"],"stopped")

    def test_same_or_replayed_images_cannot_create_or_confirm_input(self):
        c = course.Course("preview_bison")
        p = page("preview_bison",1)
        for _ in range(10):
            self.assertNotEqual(c.step(p)["status"],"intent")
        c.step(page("preview_bison",2))
        self.assertEqual(c.step(page("preview_bison",3))["status"],"intent")
        c.submitted("preview_bison")
        for i in range(4,15):
            self.assertEqual(c.step(page("preview_bison",i))["status"],"wait")
        for _ in range(3):
            c.step(page("purchase_bison",17))
        self.assertEqual(c.completed,[])
        with self.assertRaises(RuntimeError):
            c.submitted("preview_bison")

    def test_cannot_skip_control_or_card_check(self):
        c = course.Course("order")
        self.assertEqual(c.step(page("confirm_strategy",1))["status"],"stopped")
        for fault in ("funds", "card", "round", "missing"):
            c=course.Course("preview_bison")
            c.step(page("preview_bison",1))
            c.step(page("preview_bison",2))
            if fault != "missing":
                c.submitted("preview_bison")
            p=page("purchase_bison",3)
            changes={"funds":dict(change=None), "round":dict(rnd=2),
                     "card":dict(portrait=-p.obs.portrait), "missing":{}}[fault]
            self.assertEqual(c.step(replace(p,obs=replace(p.obs,**changes)))["status"],"stopped")

    def test_local_stop_flag_before_transport(self):
        with TemporaryDirectory() as d:
            req=request()
            guard=Guard(req,Path(d))
            guard.markers=(Path(d)/"STOP",)
            guard.markers[0].touch()
            controller=Mock()
            with self.assertRaisesRegex(RuntimeError,"停止"):
                course.run_session(controller,None,req,Report(Path(d),req),guard,Mock())
            controller.post_screencap.assert_not_called()
            controller.post_click.assert_not_called()

    def test_input_guard_and_ambiguous_result_never_retried(self):
        for fault in ("deadline","foreground","lateStop","failed","timeout"):
            with TemporaryDirectory() as d:
                req=request()
                guard,controller = Mock(),Mock()
                now=[0]
                def wait(_):
                    now[0]+=1
                def foreground():
                    if fault=="deadline":now[0]+=3
                    if fault=="foreground":raise RuntimeError("wrong window")
                    if fault=="lateStop":guard.check.side_effect=RuntimeError("stop")
                def read(t,img,at):
                    return page("briefing_ready",at)
                controller.post_click.return_value.wait.return_value.succeeded=fault!="failed"
                report=Report(Path(d),req)
                def run():
                    return course.run_session(controller,None,req,report,guard,foreground,clock=lambda:now[0],
                                              wait=wait,reader=read)
                if fault=="timeout":
                    self.assertEqual(run(),"manual")
                else:
                    with self.assertRaises(RuntimeError):
                        run()
                self.assertEqual(controller.post_click.call_count,int(fault in ("failed","timeout")))
                self.assertEqual(report.doc["actions"],0)
                self.assertEqual(report.doc["pendingLesson"],"briefing_ready")


def native_replay():
    os.chdir(KIT)
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"], OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1")
    sys.argv=sys.argv[:1]
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from harness.screen.native import OfflineController
    from harness.screen import capture

    class Recorder(OfflineController):
        def screencap(self):
            if not self.frames:
                raise AssertionError("No remaining archive frames")
            self.index=self.frames.pop(0)
            return images[self.index]
        def click(self,x,y,*args):
            self.taps.append((self.index,x,y))
            return True
        def touch_down(self,contact,x,y,*args):
            return self.click(x,y)
        def touch_up(self,*args):
            return True

    images={}
    for n in [*range(8,41),45]:
        with Image.open(ROOT/f".runtime/trial10/training034-f{n}.png") as im:
            assert im.width*9==im.height*16
            images[n]=np.asarray(im.convert("RGB").resize((1280,720),Image.Resampling.BILINEAR))[:,:,::-1].copy()
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    capture.configure_tasker("")
    ctl=Recorder(images[8])
    ctl.frames=[8]
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker=capture.load_ocr(ctl,KIT/"resource")
    def play(start,frames,expected):
        ctl.taps,ctl.frames=[],list(frames)
        t=[0]
        def wait(seconds):
            t[0]+=1
        req=request(start)
        with TemporaryDirectory() as directory:
            report=Report(Path(directory),req)
            status=course.run_session(ctl,tasker,req,report,Mock(),lambda:None,clock=lambda:t[0],wait=wait)
            doc=json.loads((Path(directory)/"status.json").read_text(encoding="utf8"))
        assert ctl.taps==expected,(start,ctl.taps,doc)
        assert doc["actions"]==len(expected) and doc["state"]=="stopped",doc
        assert all(e["state"]=="confirmed" and len(set(e["before"]+e["after"]))==4 for e in doc["lessonSteps"])
        return dict(start=start,taps=ctl.taps,handoff=status,steps=doc["lessonSteps"])
    rows=[play("briefing_ready",[*range(8,21),45],[(9,1098,656)]),
          play("confirm_strategy",range(22,41),[(23,1103,660),(28,585,475),(31,1098,654),
                                                (35,1014,604),(38,1014,682)]),
          play("preview_strategy",[20,20,45],[]),
          play("preview_bison",[34,45],[])]
    assert rows[1]["handoff"]=="deployment"
    print(json.dumps(dict(offline=True,deviceInputs=0,controller="Maa OfflineController",segments=rows,
                          limitation="Recorded transitions are externally supplied. Single-frame lessons cannot demonstrate a click or server response.")))


if __name__=="__main__":
    native_replay() if sys.argv[1:]==["--frames"] else unittest.main()
