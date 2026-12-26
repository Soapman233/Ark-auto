"""Test introductory deployment offline. The archive never contains two after frames."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
sys.path[:0]=[str(APP/"tools"),str(KIT),str(ROOT/"tests")]
from test_desktop_course import request, page
import desktop_course as course
import desktop_lesson_move as move
from desktop_worker import Report


def frames():
    from contextlib import ExitStack
    from PIL import Image
    import numpy as np
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from harness.screen.native import OfflineController
    from harness.screen import capture
    from ladder_performance import install_field_budget

    class Recorder(OfflineController):
        def screencap(self):
            if not self.keys:
                self.failed=True
                return self.image
            self.key=self.keys.pop(0)
            self.image=images[self.key]
            return self.image
        def click(self,x,y,*args):
            self.calls.append(["click",x,y])
            return True
        def touch_down(self,contact,x,y,*args):
            self.calls.append(["down",x,y])
            return True
        def touch_move(self,contact,x,y,*args):
            self.calls.append(["move",x,y])
            return True
        def touch_up(self,*args):
            self.calls.append(["up"])
            return True

    def load(name):
        with Image.open(ROOT/".runtime"/name) as image:
            return np.asarray(image.convert("RGB").resize((1280,720),Image.Resampling.BILINEAR))[:,:,::-1].copy()
    images={k:load("trial10/training034-"+k+".png") for k in [*(f"f{n}" for n in range(34,46)),"drag","status"]}
    images.update(held=load("live-steps/1797743660051.png"),picker=load("live-steps/1797743662613.png"),
                  joint=load("trial10/joint034-clear.png"))
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    capture.configure_tasker("")
    install_field_budget(2)
    ctl=Recorder(images["f40"])
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker=capture.load_ocr(ctl,KIT/"resource")
    reader=move.Reader(tasker)
    evidence={}
    for name in ("f40","f41","f42","drag"):
        obs=reader.inspect(images[name])
        assert obs,name
        evidence[name]={k:v for k,v in obs.items() if k!="chip"}
        print(name,obs["score"],obs["tile"],flush=True)
    assert evidence["f41"]["tile"] is None
    assert reader.matches(images["drag"],reader.inspect(images["f40"]),reader.inspect(images["f42"]))
    assert move._cancel(tasker,images["held"]) is None
    anchor=move._cancel(tasker,images["picker"])
    center=move._picker(images["picker"],anchor)
    assert center and 875<center[0]<935 and 405<center[1]<459,center
    print("foreign picker",center,flush=True)
    try:
        reader.picker(images["picker"])
    except move.Unconfirmed:
        pass
    else:
        raise AssertionError("accepted another mode's direction picker")
    assert not any(move._cancel(tasker,images[f]) for f in ("drag","f40","f41","f42","f43"))
    rejectedChecks={}
    if hasattr(reader,"rejected"):
        # Independently test the diagnostic filter on unmodified archives. No
        # missing lift or picker is synthesized to fill a receipt.
        for name in ("held","picker","joint","f43","f44","f45","drag"):
            reader.evidence=Mock()
            reader.rejected("after",images[name])
            calls=reader.evidence.remember.call_args_list
            assert len(calls)==int(name=="drag"),name
            if calls:
                assert calls[0].args[0]=="after" and calls[0].kwargs=={"diagnostic":True}
            rejectedChecks[name]="diagnosticOnly" if calls else "excluded"
        reader.evidence=None

    def play(keys,entry="deploy",simulated=False):
        now=[0.]
        def wait(delay):
            now[0]+=delay
        req=request(entry)
        req["firstDeployment"]=True
        ctl.keys,ctl.calls,ctl.failed=list(keys),[],False
        with TemporaryDirectory() as folder, ExitStack() as stack:
            directory=Path(folder).resolve()
            req.update(session=directory.name,lessonEvidence=True)
            report=Report(directory,req)
            guard=Mock(pc=False,token=req["token"],markers=[directory/"STOP"])
            guard.event.is_set.return_value=False
            if simulated:
                # No archived training image while held. Only this test branch
                # substitutes a camera result. Never use the foreign image as
                # evidence that it was the correct tutorial or carried card.
                stack.enter_context(patch.object(move.Reader,"held",return_value="drag"))
            status=course.run_session(ctl,tasker,req,report,guard,lambda:None,
                                      clock=lambda:now[0],wait=wait)
            doc=json.loads((Path(folder)/"status.json").read_text(encoding="utf8"))
            captured=[]
            if hasattr(move.Reader,"evidence"):
                assert "lessonFollow" not in doc
                saved=doc["lessonEvidence"]
                if saved["saved"]:
                    log=directory/saved["path"]
                    captured=[json.loads(line) for line in log.read_text(encoding="utf8").splitlines()]
                    assert len(captured)==saved["saved"]
                    for row in captured:
                        with Image.open(log.parent/row["image"]) as snap:
                            assert move._digest(np.asarray(snap)[:,:,::-1].copy())==row["bgrSha256"]
                        assert row["bgrSha256"] in {v["frame"] for v in evidence.values()}
                    assert all(row["stage"] in ("before","after") for row in captured)
                if simulated:
                    assert [row["stage"] for row in captured]==["before","before","after"]
        print(entry,status,doc["message"],ctl.calls,flush=True)
        assert not ctl.failed
        assert doc["state"]=="stopped" and status==doc["handoff"] and status!="deployed"
        return dict(entry=entry,keys=keys,simulatedHeld=simulated,controls=doc["controls"],
                    status=status,calls=ctl.calls,reason=doc["message"],log=doc["lessonSteps"],captured=captured)

    seq=[f"f{n}" for n in range(34,43)]
    foreign=play(seq+["held"],"preview_bison")
    assert foreign["controls"]==2 and foreign["calls"][-3:]==[["down",923,482],["move",923,402],["up"]]
    assert len(foreign["calls"])==7 and foreign["status"]=="inspectDeployment"
    blocked=play(["f40","f40","f41","f45"])
    assert not blocked["calls"]
    cross=play(["f40","joint"])
    assert not cross["calls"]
    later=play(["f40","f44"])
    assert not later["calls"]
    limited=play(seq+["held","drag","drag","f43"],"preview_bison",True)
    last=limited["log"][-1]
    assert limited["controls"]==2 and limited["status"]=="inspectDeployment"
    assert limited["calls"][-4:]==[["down",923,482],["move",923,402],["move",553,365],["up"]]
    assert last["state"]=="submitted" and len(set(last["before"]))==2
    assert last["after"]==[evidence["drag"]["frame"]] and last["inputs"]==["down","lift","target","up"]
    assert "作战" in limited["reason"]
    return dict(offline=True,deviceInputs=0,calibrationFrames=evidence,foreignPicker=center,
                realAfterFrames=1,verifiedLive=False,verifiedDeployment=False,
                rejectedChecks=rejectedChecks,cases=[foreign,blocked,cross,later,limited])


class DeploymentTests(unittest.TestCase):
    def test_entry_requires_explicit_new_request(self):
        req=request("deploy")
        with self.assertRaises(ValueError):
            course.validate(req)
        self.assertEqual(course.validate(dict(req,firstDeployment=True)),"deploy")
        for update in (dict(device="pc"),dict(firstDeployment=1),dict(mode="joint"),dict(replay=True),
                       dict(token="127.0.0.1:16416"),dict(entry="purchase_bison"),dict(phase="selection")):
            with self.assertRaises(ValueError):
                course.validate({**req,"firstDeployment":True,**update})

    def test_covered_bench_needs_a_clear_followup(self):
        from dataclasses import replace
        def bench(t):
            p=page("bench",t)
            return replace(p,obs=replace(p.obs,change=None,guide="bench"),name=None,covered_bench=True)
        lesson=course.Course("preview_bison",deployment=True)
        lesson.pending="purchase_bison"
        lesson.submitted("purchase_bison")
        lesson.last=1
        for t in (2,3,4):
            self.assertEqual(lesson.step(bench(t))["status"],"verify")
            self.assertEqual(lesson.completed,[])
        self.assertEqual(lesson.step(page("deploy",9))["status"],"verify")
        self.assertEqual(lesson.step(page("deploy",10))["status"],"confirmed")

    def test_legal_highlight_needs_wide_coverage(self):
        import numpy as np
        values=np.zeros((40,50,3),dtype=np.uint8)
        values[:,:25,1]=180
        self.assertFalse(move._legal_green(values,(25,20)))
        values[:,25:,1]=180
        self.assertTrue(move._legal_green(values,(25,20)))
        values[:,:,:]=220
        self.assertFalse(move._legal_green(values,(25,20)))


class GestureTests(unittest.TestCase):
    """Synthetic observations test the state machine, never a game result."""
    def setUp(self):
        self.now=0.
        self.events=[]
        self.snaps=[]
        self.stop=False
        self.fail=None
        self.timeout=None
        self.ctl=Mock()
        self.guard=Mock()
        self.guard.check.side_effect=self.check
        self.reader=Mock(source=(923,482),points={"drag":(553,365),"shopExpanded":(532,292)})
        self.reader.inspect.side_effect=self.inspect
        self.reader.held.return_value="drag"
        self.reader.picker.side_effect=lambda image:image.get("picker")
        self.reader.matches.return_value=[.85,.83]
        self.report=Mock(doc={"lessonSteps":[],"actions":7,"controls":7})
        self.report.write.side_effect=lambda *args,**kwargs:self.report.doc.update(**kwargs)
        self.ctl.post_screencap.side_effect=lambda:NS(wait=lambda:NS(succeeded=True,get=lambda:self.snaps.pop(0)))
        for method in ("touch_down","touch_move","touch_up","swipe"):
            def submit(*coords,m=method):
                self.assertEqual(self.report.doc["pendingLesson"],"deploy")
                self.events.append((m,*coords))
                if self.timeout==m:
                    self.now+=3.1
                return NS(wait=lambda:NS(succeeded=self.fail!=m))
            getattr(self.ctl,"post_"+method).side_effect=submit
        fake=patch.object(move,"_digest",side_effect=lambda image:image["key"])
        fake.start()
        self.addCleanup(fake.stop)

    @staticmethod
    def inspect(image):
        pre=image["key"].startswith("pre")
        b=move.bison
        result=dict(frame=image["key"],sourceSlot=b.SOURCE,id=b.CARD,handChecked=10,boardChecked=19,
                    tile=b.TILE,phase=b.BEFORE if pre else b.AFTER,chip=True,slope=.47,score=.88,
                    tierScore=.94,otherEmptyMin=.91,targetEmpty=.05,facing="RIGHT",facingScore=.85)
        result.update(image.get("changes",{}))
        return result

    def wait(self,seconds):
        self.now+=seconds

    def check(self):
        if self.stop:
            raise RuntimeError("stop")

    def run_case(self,*tail,follow_up=False,evidence=None):
        self.snaps=[v if isinstance(v,dict) else dict(key=v) for v in tail]
        with patch.object(move,"Reader",return_value=self.reader),patch("ladder_performance.install_field_budget"):
            return move.run_deployment(self.ctl,None,self.report,self.guard,lambda:None,dict(key="pre1"),
                                       0.,clock=lambda:self.now,wait=self.wait,started=0.,evidence=evidence,
                                       **({"follow_up":True} if follow_up else {}))

    def test_follow_is_read_only_after_confirmation(self):
        if not (APP/"tools/desktop_lesson_follow.py").exists():
            return
        result=dict(status="round2",round=2,phase="upgrade")
        with patch("desktop_lesson_follow.follow",return_value=result) as follow:
            self.assertEqual(self.run_case("pre2","held","after1","after2",follow_up=True),"deployed")
            follow.assert_called_once()
        self.assertEqual(self.report.doc["actions"],8)
        self.assertEqual(self.report.doc["controls"],8)
        self.assertEqual(self.report.doc["round"],2)
        self.assertIs(self.report.doc["lessonFollow"],result)
        self.assertEqual(len(self.events),4)

    def test_confirmed_only_after_two_new_post_observations(self):
        self.assertEqual(self.run_case("pre1","pre2","held","after1","after1","after2"),"deployed")
        self.assertEqual(self.report.doc["actions"],8)
        self.assertIsNone(self.report.doc["pendingLesson"])
        self.assertEqual(self.events,[("touch_down",923,482),("touch_move",923,402),
                                     ("touch_move",553,365),("touch_up",)])
        self.assertEqual(self.report.doc["lessonSteps"][0]["after"],["after1","after2"])

    def test_two_centered_pickers_swipe_once(self):
        prompts=[dict(key=k,picker=(552,348)) for k in ("a","b","c")]
        self.assertEqual(self.run_case("pre2","held",*prompts,"after1","after2"),"deployed")
        self.ctl.post_swipe.assert_called_once_with(552,348,734,348,260)

    def test_camera_selects_expanded_target(self):
        self.reader.held.return_value="shopExpanded"
        self.assertEqual(self.run_case("pre2","held","after1","after2"),"deployed")
        self.assertEqual(self.events[2],("touch_move",532,292))

    def test_misaligned_picker_never_swipes(self):
        first=dict(key="a",picker=(552,349))
        second=dict(key="b",picker=(581,348))
        self.assertEqual(self.run_case("pre2","held",first,second),"inspectDeployment")
        self.ctl.post_swipe.assert_not_called()
        self.assertEqual(self.report.doc["controls"],7)

    def test_same_frame_does_not_confirm(self):
        self.assertEqual(self.run_case("pre2","held",*(["after1"]*14)),"inspectDeployment")
        self.assertEqual(self.report.doc["pendingLesson"],"deploy")
        self.assertEqual(self.report.doc["lessonSteps"][0]["after"],["after1"])
        self.ctl.post_touch_down.assert_called_once()

    def test_wrong_facing_never_confirms(self):
        bad=dict(key="after2",changes=dict(facing="LEFT"))
        self.assertEqual(self.run_case("pre2","held","after1",bad),"inspectDeployment")
        self.assertEqual(self.report.doc["actions"],7)

    def test_no_manual_retry_on_lost_touch_receipt(self):
        self.fail="touch_move"
        self.assertEqual(self.run_case("pre2"),"inspectDeployment")
        self.ctl.post_touch_up.assert_called_once()
        self.ctl.post_touch_move.assert_called_once()

    def test_late_frame_releases_contact(self):
        self.timeout="touch_down"
        self.assertEqual(self.run_case("pre2"),"inspectDeployment")
        self.ctl.post_touch_up.assert_called_once()
        self.ctl.post_touch_move.assert_not_called()

    def test_stop_while_carried_releases_contact(self):
        def stopped(*_):
            self.stop=True
            return "drag"
        self.reader.held.side_effect=stopped
        with self.assertRaisesRegex(RuntimeError,"stop"):
            self.run_case("pre2","held")
        self.ctl.post_touch_up.assert_called_once()
        self.ctl.post_touch_move.assert_called_once_with(923,402)
        self.ctl.post_swipe.assert_not_called()

    def test_uncertain_camera_never_moves_to_target(self):
        self.reader.held.return_value=None
        self.assertEqual(self.run_case("pre2","held","held2","held3"),"inspectDeployment")
        self.ctl.post_touch_move.assert_called_once_with(923,402)
        self.ctl.post_touch_up.assert_called_once()

    def test_missing_lift_checks_diagnostics_only_after_release(self):
        evidence=Mock()
        self.reader.held.return_value=None
        def check_release(stage,image):
            self.assertEqual((stage,image["key"]),("lift","held3"))
            self.assertEqual(self.events[-1],("touch_up",))
            evidence.finish.assert_not_called()
        self.reader.rejected.side_effect=check_release
        self.assertEqual(self.run_case("pre2","held","held2","held3",evidence=evidence),"inspectDeployment")
        self.reader.rejected.assert_called_once()
        evidence.finish.assert_called_once()
        self.ctl.post_touch_move.assert_called_once_with(923,402)
        self.assertEqual(self.report.doc["controls"],7)

    def test_unchecked_panel_stays_diagnostic_only(self):
        evidence=Mock()
        self.reader.picker.side_effect=move.Unconfirmed("panel")
        self.assertEqual(self.run_case("pre2","held","wrong",evidence=evidence),"inspectDeployment")
        self.reader.rejected.assert_called_once_with("direction",dict(key="wrong"))
        self.assertEqual([c.args[0] for c in evidence.remember.call_args_list],["before","before"])
        self.ctl.post_swipe.assert_not_called()
        self.assertEqual(self.report.doc["lessonSteps"][-1]["after"],[])

    def test_wrong_heading_cannot_fill_second_after_slot(self):
        evidence=Mock()
        wrong=dict(key="after2",changes=dict(facing="LEFT"))
        self.assertEqual(self.run_case("pre2","held","after1",wrong,evidence=evidence),"inspectDeployment")
        self.reader.rejected.assert_called_once_with("after",wrong)
        self.assertEqual([c.args[0] for c in evidence.remember.call_args_list],["before","before","after"])
        self.assertEqual(self.report.doc["lessonSteps"][-1]["after"],["after1"])
        self.assertEqual(self.report.doc["actions"],7)

    def test_ocr_failure_keeps_previous_frames_after_release_and_propagates(self):
        evidence=Mock()
        self.reader.held.side_effect=RuntimeError("ocr unavailable")
        with self.assertRaisesRegex(RuntimeError,"ocr unavailable"):
            self.run_case("pre2","held",evidence=evidence)
        self.assertEqual(self.events[-1],("touch_up",))
        evidence.finish.assert_called_once()
        self.assertEqual(self.report.doc["controls"],7)

    def test_failed_follow_keeps_deployment_observations(self):
        evidence=Mock()
        with patch("desktop_lesson_follow.follow",side_effect=RuntimeError("capture lost")), \
                self.assertRaisesRegex(RuntimeError,"capture lost"):
            self.run_case("pre2","held","after1","after2",follow_up=True,evidence=evidence)
        evidence.finish.assert_called_once()
        self.assertNotIn("lessonFollow",self.report.doc)

    def test_weak_or_repeated_preconditions_do_not_move(self):
        weak=dict(key="pre2",changes=dict(score=.79))
        self.assertEqual(self.run_case(weak, *(["pre1"]*14)),"manual")
        self.assertEqual(self.events,[])

    def test_inconsistent_arrow_do_not_move(self):
        self.assertEqual(self.run_case(dict(key="pre2",changes=dict(slope=.45))),"manual")
        self.assertEqual(self.events,[])


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        sys.argv=sys.argv[:1]
        os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                          OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2")
        os.chdir(KIT)
        doc=frames()
        dest=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment047"))/"lesson-move"
        dest.mkdir(exist_ok=True,parents=True)
        target=dest/("source.json" if APP==ROOT else "bundle.json")
        target.write_text(json.dumps(doc,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
        print(target)
    else:
        unittest.main()
