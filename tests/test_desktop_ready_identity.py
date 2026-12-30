"""Offline joint ready checks. All pictures are unmodified. Transitions are scripted."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
sys.path[:0]=[str(APP/"tools"),str(KIT)]
import desktop_recovery as recovery

MODE="mode_multi_funny"


def mock_frame(seconds=34, label="标准模拟", score=.99):
    return NS(text=lambda name,**kw:seconds, rows=lambda name,**kw:[NS(score=score,text=label)])


class Identity(unittest.TestCase):
    def test_four_modes_require_exact_current_title(self):
        from harness.core.modes import MODE_BY_LABEL
        for label,mode in MODE_BY_LABEL.items():
            recovery._joint_mode(mock_frame(label=label),mode)
            for wrong in (None, "", "mode_single_20", "mode_training_2", *set(MODE_BY_LABEL.values())-{mode}):
                with self.subTest(label=label,wrong=wrong),self.assertRaisesRegex(RuntimeError,"多人模式"):
                    recovery._joint_mode(mock_frame(label=label),wrong)
        for title in ("", "其他标准模拟", "入门协议", "规程等级15"):
            with self.assertRaises(RuntimeError):
                recovery._joint_mode(mock_frame(label=title),MODE)

    def test_low_score_or_conflicting_labels_rejected(self):
        for rows in ([],[NS(text="标准模拟",score=.94)],[NS(text="标准模拟",score=float("nan"))],
                     [NS(text="标准模拟",score=1),NS(text="险境模拟",score=1)]):
            with self.assertRaises(RuntimeError):
                recovery._joint_mode(NS(rows=lambda *a,**kw:rows),MODE)

    @patch.object(recovery,"perf_counter",return_value=100.)
    def test_hud_cannot_extend_or_restart_local_deadline(self,_now):
        flow=NS(integer=lambda s:s)
        clock=lambda seconds,at,deadline,prior=None:recovery._joint_ready_clock(
            flow,mock_frame(seconds),MODE,at,deadline,prior)
        self.assertEqual(clock(32,99.5,None),(32,131.5))
        self.assertEqual(clock(32,99.5,110),(32,110))
        self.assertEqual(clock(8,99.5,110,32),(8,107.5))
        self.assertEqual(clock(8,99.5,107,8),(8,107))
        for bad in (None,True,-1,0,1,2,3,4.,216,"39",float("nan")):
            with self.assertRaises(RuntimeError):
                clock(bad,99.5,160)
        for value in ((8,99.5,103),(4,99,160),(9,99.5,130,8)):
            with self.assertRaises(RuntimeError):
                clock(*value)

    def test_no_close_in_a_different_mode(self):
        flow=NS(Frame=lambda *_:mock_frame(label="入门协议"),integer=Mock())
        for waiting in (True,False):
            with self.assertRaisesRegex(RuntimeError,"多人模式"):
                recovery._close_ready_panel(flow,None,NS(image=None),1,Mock(),None,mode=MODE,waiting=waiting)
        flow.integer.assert_not_called()

    def test_prompt_inherits_the_shorter_click_deadline_and_checks_mode(self):
        # A dimmed dialog can still show a readable round. It cannot reset
        # either the deadline or the identity of the game that was clicked.
        def trial(seconds=9,delay=.6,mode="标准模拟",task=17):
            now=[100.]
            nav=NS(expected_round=1,analyze=lambda *_: NS(detail={"readyRound":1}))
            session=NS(desktop_expected_ready=1,desktop_ready_mode=MODE,desktop_ready_deadline=160.,
                       _recognizers={"ArkNavigation":NS(active=nav)})
            session.resource=NS(get_node_data=lambda name:dict(next=[]))
            def task_body(port,entry,options):
                def observe(kind,image,job=17):
                    return nav.analyze(None,NS(custom_recognition_param=json.dumps(kind),
                                               task_detail=NS(task_id=job,nodes=[]),image=image))
                for t in (100.,100.25):
                    now[0]=t
                    frame=mock_frame(seconds)
                    observe("preparation",frame)
                    self.assertIsNotNone(observe("rememberRound",frame))
                now[0]+=delay
                dialog=mock_frame(None,label=mode)
                dialog.hit=lambda label:label=="Battle.ReadyPrompt"
                return observe("rememberRound",dialog,task)
            flow=NS(run_task=task_body,Frame=lambda _,image:image,integer=lambda x:x)
            recovery._install_ready(flow,Mock())
            with patch.object(recovery,"perf_counter",side_effect=lambda:now[0]), \
                 patch("desktop_ready.receipt",return_value={}):
                return flow.run_task(NS(screen_recognizers=session),"Battle.ReadyBattle")

        self.assertEqual(trial().detail["readyRound"],1)
        for case,reason in ((dict(seconds=4,delay=.8),"剩余时间"),
                            (dict(delay=2.1),"确认框"),(dict(task=18),"任务已变化"),
                            (dict(mode="入门协议"),"多人模式")):
            with self.subTest(case=case),self.assertRaisesRegex(RuntimeError,reason):
                trial(**case)


def replay(prior=False):
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                      OMP_NUM_THREADS="2",MKL_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",
                      OMP_WAIT_POLICY="PASSIVE",KMP_BLOCKTIME="0",OPENCV_FOR_THREADS_NUM="1")
    os.chdir(KIT)
    sys.argv=sys.argv[:1]
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from maa.resource import Resource
    from harness.screen.native import OfflineController
    from harness.screen.session import SessionRecognizers
    from harness.screen import flow
    from desktop_worker import DesktopLive
    from desktop_probe import decode_frame

    files={"start":"joint034-attach","bought":"joint034-bought","battle":"joint034-r1b",
           "training":"training034-f40","trainingBattle":"training034-f43",
           "panel":"joint034-f","closed":"joint034-clear","end":"joint034-10end"}
    images={key:decode_frame(ROOT/".runtime/trial10"/(name+".png")) for key,name in files.items()}

    class Recorder(OfflineController):
        def screencap(self):
            if self.taps:
                name=self.after
            elif self.switch and len(self.caps)+1>=self.switch:
                name=self.second
            else:
                name=self.first
            self.caps.append(name)
            return images[name]

        def click(self,x,y,*_):
            self.taps.append(dict(capture=len(self.caps),name=self.caps[-1],point=[x,y]))
            return len(self.taps)==1

        def touch_down(self,contact,x,y,*_):
            return self.click(x,y)
        def touch_up(self,*_):
            return True

    class Native:
        def flow(self,action,*,screen_tasks=None,**kwargs):
            return flow.execute(screen_tasks or self.tasker,{"buttons":{}},action,None,None,3000,**kwargs)

    class Worker(DesktopLive,Native):
        pass

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource=Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    ctrl=Recorder(images["start"])
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port=Tasker()
    assert port.bind(resource,ctrl)
    session=port.screen_recognizers=SessionRecognizers(resource)
    module=recovery
    if prior:
        # Optional source-only comparison. Never load this archived module in
        # the release verifier, which uses the fresh extraction exclusively.
        from importlib.util import spec_from_file_location,module_from_spec
        assert APP==ROOT
        spec=spec_from_file_location("previous_recovery",ROOT/"dist/ArkAuto-Joint047-win-x64/tools/desktop_recovery.py")
        module=module_from_spec(spec)
        spec.loader.exec_module(module)
    module._install_ready(flow,lambda:None)
    cases={}
    def run(name,first="start",after="battle",rnd=1,mode=MODE,seconds=55,second=None):
        ctrl.caps,ctrl.taps=[],[]
        ctrl.first,ctrl.after,ctrl.second=first,after,second
        ctrl.switch=cases["normal"]["inputs"][0]["capture"] if second else None
        live=Worker()
        live.a,live.state,live.guard,live.tasker=NS(multi=True),NS(round=rnd,game=7,mode_id=mode),Mock(),port
        live.req=dict(mode="joint")
        live.clock=object()
        start=perf_counter()
        live.prep_deadline=lambda:None if seconds is None else start+seconds
        row=cases[name]=dict(expected=rnd,mode=mode,budgetSec=seconds,captures=ctrl.caps,inputs=ctrl.taps)
        try:
            row["result"]=live.flow("ready-battle",expected_round=rnd)
        except RuntimeError as exc:
            row["error"]=str(exc)
        row["elapsedMs"]=round((perf_counter()-start)*1000)
        assert session.desktop_ready_mode is None and session.desktop_ready_deadline is None
        assert session.desktop_ready_proof is None and session.desktop_expected_ready is None
        count=len(ctrl.taps)
        try:
            live.flow("ready-battle",expected_round=rnd)
        except RuntimeError as exc:
            assert "不重复" in str(exc)
        else:
            raise AssertionError("retry")
        assert len(ctrl.taps)==count
        print(name,row,flush=True)
        return row
    normal=run("normal")
    assert len(normal["inputs"])==1 and normal["result"]["readyProof"]["round"]==1
    assert normal["inputs"][0]["capture"]>=2
    run("trainingBefore",first="training")
    run("trainingAtClick",second="training")
    run("trainingAfter",after="trainingBattle")
    run("expiredFrame",first="bought",second="start")
    run("wrongMode",mode="mode_multi_normal")
    run("unknownMode",mode=None)
    if prior:
        for row in cases.values():
            assert len(row["inputs"])==1 and row["result"]["submitted"]
    else:
        run("wrongPanel",first="panel",after="closed",rnd=10,mode="mode_multi_hard")
        run("shorter",second="bought")
        run("missingLocal",first="bought",seconds=None)
        run("localFirst",seconds=10)
        run("expiredLocal",seconds=2.8)
        for name,expected in (("normal",[32,32]),("missingLocal",[8,8]),("localFirst",[32,32])):
            row=cases[name]
            proof=row["result"]["readyProof"]
            assert proof["modeId"]==MODE and proof["hudSeconds"]==expected
            assert 0 < proof["hudGapMs"] <= 2000
            assert 3000<proof["clickBudgetMs"]<=min(expected[-1],row["budgetSec"] or 215)*1000
            assert len(row["inputs"])==1 and proof["clicks"]==1
        for name in ("trainingBefore","trainingAtClick","trainingAfter","wrongMode","unknownMode","wrongPanel"):
            case=cases[name]
            assert "多人模式" in case["error"] and "result" not in case
            assert len(case["inputs"])==int(name=="trainingAfter")
        assert "回退" in cases["expiredFrame"]["error"] and not cases["expiredFrame"]["inputs"]
        assert "识别间隔" in cases["shorter"]["error"] and not cases["shorter"]["inputs"]
        assert "剩余时间" in cases["expiredLocal"]["error"] and not cases["expiredLocal"]["inputs"]
    out=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment048"))/"ready-identity"
    out.mkdir(exist_ok=True,parents=True)
    dest=out/("prior.json" if prior else "source.json" if APP==ROOT else "bundle.json")
    report=dict(offline=True,deviceInputs=0,scriptedTransitions=True,sourceFiles=files,
                recoverySha256=sha256(Path(module.__file__).read_bytes()).hexdigest(),
                cases=cases,modeFixture="desktop worker with local Maa OfflineController")
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    if sys.argv[1:] in (["--frames"],["--prior"]):
        replay("--prior" in sys.argv)
    else:
        unittest.main()
