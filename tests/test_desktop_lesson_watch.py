"""Round-two economic monitoring. All observations are static or OfflineController captures."""
from copy import deepcopy
from hashlib import sha256
import json, os, sys
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
OUT = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment053")).resolve()/"watch"
sys.path[:0] = [str(APP/"tools"),str(KIT),str(ROOT/"tests")]
from test_desktop_lesson_economy import packet
import desktop_lesson_watch as monitor


def events(action="refresh"):
    rows = packet(action)
    event = dict(session="lesson",actionId="once",action=action,issuedMs=1500)
    return [*rows[:2],event,*rows[2:]]


class Watch(unittest.TestCase):
    def setUp(self):
        self.now = 0.
        self.guard = Mock()
        self.focus = Mock()
        self.record = Mock(side_effect=self.issue)
        self.capture = Mock(side_effect=self.job)
        self.ctrl = NS(post_screencap=self.capture)
        self.calls = 0
        self.latency = .08
        self.rows = packet()
        self.seen = set()
        self.started = 0.
        self.images = ["shot"+str(i) for i in range(4)]

    def wait(self,dt):
        self.now += dt

    def issue(self,intent):
        self.assertEqual(self.calls,2)
        self.assertEqual(len(intent["before"]),2)
        self.assertEqual(intent["latestMs"]+1000,intent["expiresMs"])
        self.assertEqual(intent["before"][1]["atMs"],intent["latestMs"])
        self.assertEqual(intent["before"][0]["phase"],intent["action"])
        intent["before"][0]["funds"] = -10  # application callback only gets a copy
        return dict(session="lesson",actionId=intent["actionId"],action=intent["action"],
                    issuedMs=round(self.now*1000))

    def job(self):
        idx = self.calls
        self.calls += 1
        def image():
            return NS(tobytes=self.images[idx].encode,idx=idx)
        return NS(done=True,succeeded=True,get=image)

    def read(self,tasker,image,*,after):
        self.assertEqual(after,image.idx>=2)
        self.wait(self.latency)
        return dict(self.rows[image.idx],frame=sha256(image.tobytes()).hexdigest())

    def play(self,callback=True):
        self.calls = 0
        with patch.object(monitor,"observe",side_effect=self.read):
            return monitor.watch(self.ctrl,None,self.guard,self.focus,session="lesson",
                                 clock=lambda:self.now,wait=self.wait,started=self.started,
                                 action=self.record if callback else None,seen=self.seen)

    def test_both_operations_need_four_real_reads_and_only_one_callback(self):
        for phase,level,funds in (("refresh",1,8),("upgrade",2,0)):
            self.rows=packet(phase)
            self.seen=set()
            self.record.reset_mock()
            r=self.play()
            self.assertEqual((r["status"],r["reads"],len(r["samples"])),("confirmed",4,4))
            self.assertEqual((r["economy"]["funds"],r["economy"]["level"]),(funds,level))
            self.assertTrue(r["verifiedTransition"] and r["visualOnly"])
            self.assertEqual(r["receipt"]["frames"],[s["frame"] for s in r["samples"]])
            self.assertEqual(r["recordedAction"]["action"],phase)
            self.assertEqual(r["samples"][0]["funds"],self.rows[0]["funds"])
            self.assertEqual(self.play()["reason"],"repeat")
            self.record.assert_called_once()

    def test_no_record_only_exposes_prompt(self):
        result=self.play(callback=False)
        self.assertEqual((result["status"],result["reason"],result["round"],result["phase"]),
                         ("manual","prompt",2,"refresh"))
        self.assertEqual(result["reads"],2)
        self.assertEqual(result["economy"],result["samples"][1])
        self.assertFalse(result["verifiedTransition"])
        self.record.assert_not_called()
        self.assertFalse(self.seen)

    def test_no_second_attempt_after_lost_or_invalid_action_receipt(self):
        for changes in (None,dict(session="old"),dict(actionId="other"),dict(action="upgrade"),
                        dict(issuedMs=0),dict(issuedMs=9999),dict(issuedMs=True),dict(submitted=False)):
            self.seen=set()
            self.record=Mock(side_effect=lambda req: None if changes is None else {**self.issue(req),**changes})
            self.assertEqual(self.play()["reason"],"action")
            self.images=[x+"b" for x in self.images]
            self.assertEqual(self.play()["reason"],"repeat")
            self.record.assert_called_once()
        self.seen=set()
        self.record.side_effect=RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError,"interrupted"):
            self.play()
        self.assertEqual(self.play()["reason"],"repeat")

    def test_unchanged_or_unpaid_action_cannot_be_acknowledged(self):
        for change in (dict(funds=9),dict(funds=7),dict(remaining=6),dict(phase="upgrade"),
                       dict(level=2),dict(slots=packet()[0]["slots"])):
            self.rows=packet()
            self.seen=set()
            for row in self.rows[2:]:
                row.update(change)
            r=self.play()
            self.assertFalse(r["verifiedTransition"])
            self.assertNotIn("receipt",r)
            self.assertNotIn("economy",r)
            self.assertEqual(self.play()["reason"],"repeat")

    def test_duplicate_or_conflicting_prompt_is_never_issued(self):
        self.images[1]=self.images[0]
        self.assertEqual(self.play()["reason"],"repeat")
        self.images[1]="other"
        for changes in (dict(funds=8),dict(modeId="mode_multi_funny"),dict(round=3),
                        dict(slots=packet()[2]["slots"]),dict(cost=True),dict(phase="upgrade")):
            self.rows=packet()
            self.rows[1].update(changes)
            self.assertEqual(self.play()["status"],"manual")
        self.record.assert_not_called()
        self.assertFalse(self.seen)

    def test_terminal_preempts_input_and_receipt(self):
        for phase in ("joint","trainingMenu","interrupted","exitPrompt"):
            for index in (0,1,2,3):
                self.seen=set()
                self.record.reset_mock()
                self.rows=packet()
                self.rows[index]={"kind":phase}
                r=self.play()
                self.assertEqual((r["status"],r["reason"],r["reads"]),("terminal",phase,index+1))
                self.assertEqual(self.record.call_count,int(index>=2))
                self.assertFalse(r["verifiedTransition"])

    def test_bounded_capture_freshness_focus_and_stop(self):
        self.now=180.
        self.assertEqual(self.play()["status"],"timeout")
        self.capture.assert_not_called()
        self.now=178.
        self.assertEqual(self.play()["status"],"timeout")
        self.record.assert_not_called()
        self.now=0.
        self.latency=1.1
        self.assertEqual(self.play()["status"],"timeout")
        self.record.assert_not_called()
        self.latency=.1
        self.focus.side_effect=[None,None,RuntimeError("focus lost")]
        with self.assertRaisesRegex(RuntimeError,"focus lost"):
            self.play()
        self.record.assert_not_called()
        self.focus.side_effect=None
        def early(_):
            self.guard.check.side_effect=RuntimeError("STOP")
        self.record.side_effect=early
        with self.assertRaisesRegex(RuntimeError,"STOP"):
            self.play()
        self.assertEqual(self.calls,2)

    def test_capture_timeout_and_late_action_cannot_be_retried(self):
        self.capture.side_effect=None
        self.capture.return_value=NS(done=False)
        self.assertEqual(self.play()["reason"],"timeout")
        self.assertLessEqual(self.now,2.02)
        self.record.assert_not_called()
        self.capture.side_effect=self.job
        def late(intent):
            event=self.issue(intent)
            self.wait(1.)
            return event
        self.record.side_effect=late
        self.assertEqual(self.play()["reason"],"timeout")
        self.assertEqual(self.calls,2)
        self.assertEqual(self.play()["reason"],"repeat")
        self.record.assert_called_once()

    def test_no_implicit_clock_or_mixed_session_in_audit(self):
        for phase in ("refresh","upgrade"):
            seen=set()
            rows=events(phase)
            result=monitor.audit(rows,session="lesson",seen=seen)
            self.assertTrue(result["verifiedTransition"])
            self.assertFalse(monitor.audit(rows,session="lesson",seen=seen)["verifiedTransition"])
            self.assertFalse(monitor.audit(rows[:2]+rows[3:],session="lesson")["verifiedTransition"])
            for idx in range(5):
                for key in ("session","actionId"):
                    changed=deepcopy(rows)
                    changed[idx][key]="other"
                    self.assertFalse(monitor.audit(changed,session="lesson")["verifiedTransition"])
            for idx,key,val in ((1,"sequence",2),(3,"sequence",0),(3,"frame","0"*64),
                                (2,"issuedMs",False),(2,"issuedMs",1000),(2,"submitted",False),
                                (2,"action","other"),(4,"atMs",7000),(0,"atMs",-1)):
                changed=deepcopy(rows)
                changed[idx][key]=val
                self.assertFalse(monitor.audit(changed,session="lesson")["verifiedTransition"])

    def test_panel_free_shop_is_only_eligible_after_a_prompt(self):
        image=NS(shape=(720,1280,3),dtype="uint8",tobytes=lambda:b"frame")
        obs=dict(kind="trainingHud",round=2,phase=None,frame=sha256(b"frame").hexdigest())
        labels={(128,16):"入门协议",(140,16):"入门协议",(443,21):"回合2",(591,12):"休息一下",
                (791,20):"25",(1164,97):"准备就绪",(1130,440):"刷新",(1185,512):"8"}
        def read(roi,single):
            text=labels.get(tuple(roi[:2]))
            return [NS(score=1.,text=text)] if text else []
        e=monitor.eco
        with (patch.object(monitor.lesson,"observe",return_value=obs),
              patch.object(monitor.lesson,"frame_ocr",return_value=read),
              patch.object(e,"observe",return_value=None),patch.object(e,"_training_badge",return_value=True),
              patch.object(e,"_panel",return_value=False),patch.object(e,"_outlined",return_value=False),
              patch.object(e,"_level",return_value=1),patch.object(e,"_capacity",return_value=7),
              patch.object(e,"_slot",return_value=dict(sold=False,name="雪猎",price=2)) as slot):
            self.assertEqual(monitor.observe(None,image),obs)
            self.assertEqual(monitor.observe(None,image,after=True)["funds"],8)
            slot.return_value=dict(sold=False,name="确认购买",price=2)
            self.assertEqual(monitor.observe(None,image,after=True)["kind"],"unresolved")
            del labels[(443,21)]
            self.assertEqual(monitor.observe(None,image,after=True),obs)

    def test_replay_rejects_missing_files_diagnostic_frames_and_traversal(self):
        for name in ("../outside.png","C:/other.png","https://bad.url","none.jpg","NUL.txt"):
            rows=events()
            rows[0]["image"]=name
            self.assertEqual(monitor.audit_images(rows,session="lesson",folder=ROOT,tasker=None)["reason"],"image")
        rows=events()
        rows[0].update(image="sample.png",diagnosticOnly=True)
        self.assertEqual(monitor.audit_images(rows,session="lesson",folder=ROOT,tasker=None)["reason"],"image")


def frames():
    from time import monotonic,sleep
    from PIL import Image
    import numpy as np
    folder=ROOT/".runtime/trial10"
    tasker,ctl,resource=monitor._offline()
    snapshots={}
    files={}
    for name in ("r1b","f44","f43","f45","status","joint","select"):
        file=folder/("joint034-clear.png" if name=="joint" else "training034-"+name+".png")
        with Image.open(file) as img:
            files[name]=np.asarray(img.convert("RGB"))[:,:,::-1].copy()
        ctl.image=files[name]
        j=ctl.post_screencap().wait()
        assert j.succeeded
        frame=j.get().copy()
        row=monitor.observe(tasker,frame,after=True)
        assert row["frame"]==sha256(frame.tobytes()).hexdigest()
        snapshots[name]=row
    assert snapshots["r1b"]["phase"]=="refresh" and snapshots["r1b"]["funds"]==9
    assert snapshots["f44"]["phase"]=="upgrade" and snapshots["f44"]["remaining"]==6
    assert snapshots["f43"]["round"]==1
    for name,kind in (("f45","exitPrompt"),("status","interrupted"),("joint","joint"),("select","trainingMenu")):
        assert snapshots[name]["kind"]==kind
    trials={}
    for names in (("r1b","r1b"),("r1b","f44"),("r1b","joint"),("f44","status"),("f44","f45")):
        order=list(names)
        def capture():
            ctl.image=files[order.pop(0)]
            return ctl.post_screencap()
        action=Mock(side_effect=AssertionError("unverified input"))
        started=monotonic()
        result=monitor.watch(NS(post_screencap=capture),tasker,Mock(),lambda:None,session="archive",
                             clock=monotonic,wait=sleep,started=started,action=action)
        assert not order and not action.called and not result["verifiedTransition"]
        assert result["reason"]==dict(r1b="repeat",f44="promptMismatch",joint="joint",
                                      status="interrupted",f45="exitPrompt")[names[-1]],result
        trials["+".join(names)]=result
    assert ctl.attempts==0
    out=dict(offline=True,deviceInputs=0,verifiedLive=False,verifiedTransition=False,
             note="The R2 screenshots are separate prompts, about 18 seconds apart. Timings in trials are replay only.",
             snapshots=snapshots,trials=trials)
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/("source.json" if ROOT==APP else "bundle.json")).write_text(
        json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print({k:v["reason"] for k,v in trials.items()})


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        sys.argv=sys.argv[:1]
        os.environ.update(OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2",
                          OMP_WAIT_POLICY="PASSIVE",KMP_BLOCKTIME="0",OPENCV_FOR_THREADS_NUM="1")
        frames()
    else:
        unittest.main()
