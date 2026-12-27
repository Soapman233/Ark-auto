"""Read-only joint shop guard regression using synthetic and optional offline Maa frames."""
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
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
KIT=APP/".runtime/ark-full/ArkHarness"
TOOLS=APP/"tools"
sys.path[:0]=[str(TOOLS),str(KIT)]
import desktop_prep_link
assert Path(desktop_prep_link.__file__).resolve()==(TOOLS/"desktop_prep_link.py").resolve()
MODE = "mode_multi_funny"
ENTRY = "Screen.ReadPreparation"


def replay():
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"], OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", OMP_WAIT_POLICY="PASSIVE",
                      KMP_BLOCKTIME="0", OPENCV_FOR_THREADS_NUM="1")

    sys.argv = sys.argv[:1]
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.live import Live
    from harness.catalog import load, NEWSIM_CATALOG
    from harness.core.checkpoint import GameState
    from harness.core.track import Track
    from harness.screen.device.hud import read_json
    from harness.screen.native import OfflineController, Frame
    from harness.screen.read import CATALOG, Reader
    from harness.screen.session import SessionRecognizers
    from harness.screen import live_bridge
    from desktop_shop_recovery import ShopRecovery
    from desktop_worker import DesktopLive,install_checks
    from desktop_facing import FacingGuard
    from desktop_move_guard import MoveGuard
    from desktop_draft import JointDraftMixin
    from desktop_joint import JointTiming
    from desktop_supply import JointSupply
    from harness.screen import flow
    from desktop_solo_perf import SoloPerf
    from desktop_fastview import FastView
    from desktop_probe import decode_frame
    from ladder_performance import install_field_budget
    import desktop_text
    assert issubclass(DesktopLive,desktop_prep_link.PrepLink)

    images={"mid3":decode_frame(ROOT/".runtime/trial10/joint034-mid3.png")}

    class Passive(OfflineController):
        inputs = 0

        def screencap(self):
            self.log.append(dict(task=self.task, image=self.current))
            return images[self.current]

        def refuse(self,*_):
            self.inputs += 1
            return False

        click = touch_down = touch_move = touch_up = swipe = press_key = refuse

    gd = (load(NEWSIM_CATALOG)).for_mode(MODE)
    slots = read_json(KIT/"calib/slots.json")

    class Worker(DesktopLive,ShopRecovery,FacingGuard,MoveGuard,JointDraftMixin,JointSupply,JointTiming,SoloPerf,FastView,Live):
        def __init__(self):
            self.state = GameState(game=7,round=3,prep_round=3,mode_id=MODE,stage_id="act3autochess_m01")
            self.slots,self.catalog_dir,self.gd = slots,CATALOG,gd
            self.track = Track(gd)
            self.reader = Reader(CATALOG,slots)
            # Live.use_mode normally pins these two hints throughout the game.
            self.reader.mode_id_hint,self.reader.stage_hint = MODE,self.state.stage_id
            self.save,self.log,self.publish = Mock(),Mock(),Mock()
            self.tasker,self.guard,self.clock = port,NS(pc=False,check=Mock()),object()
            self.req = dict(mode="joint",modeId=MODE,device="adb",)
            self.a = NS(multi=True,save_battle_layout=False,field_check=False)
            self.facts = dict(start="current",hasCheckpoint=False,loop=False,multi=True,confirm=False,
                              previous="Live.Yield",sceneChanged=False,limit=False,collected=False,
                              fullScan=False,rewardKind=None,rewardEffect=None)
            self._observation = None
            self._match_start_owed=False

        def io_snapshot(self):
            ctrl.task = "Observe.Scene"
            super().io_snapshot()
            self.initial_deadline = self.state._deadline

        def io_shop_entry(self,entry):
            ctrl.task = entry
            super().io_shop_entry(entry)

        def io_read(self,entry):
            assert entry == ENTRY
            ctrl.current,ctrl.task = ctrl.final,entry
            super().io_read(entry)

        def step(self):
            self.facts["screen"] = "unknown"
            self.facts["previous"] = live_bridge.dispatch(self,"Live.Step",self.facts)
            assert self.facts["previous"] == "Live.Yield" and session.desktop_wait_owner is None

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    install_field_budget(2)
    install_checks(NS(check=lambda:None,pc=False))
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    # Stop at the completed read, before any ledger changes or optional inputs.
    assert resource.override_pipeline({"Live.Snapshot":dict(next=["Live.Yield"]), "Prep.Read":dict(next=["Live.Yield"])})
    ctrl = Passive(images["mid3"])
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port = Tasker()
    assert port.bind(resource,ctrl)
    session = port.screen_recognizers = SessionRecognizers(resource)
    assert all(desktop_text.warm_joint(port).values())
    assert flow.run_task._desktop_round_guard and live_bridge.dispatch._desktop_recovery


    from desktop_resolution import JointClock
    from desktop_text import joint_observations
    hit=Frame.hit
    result=[]
    for previous,conflict in [(p,c) for p in ("Prep.ShopNext","Live.Yield","Draft.Next") for c in (False,True)]:
        w=Worker()
        w.facts.update(previous=previous,command="buy")
        if previous=="Draft.Next":w._desktop_first_prep=(7,MODE,3,32)
        w.state.holdings_round=3
        w.state.band_id="band_amiya"
        w.state.actions=1
        w.clock=JointClock()
        w.report=NS(doc={})
        w.start_prep_timer(3,perf_counter(),52)
        ctrl.task,ctrl.current,ctrl.final,ctrl.log="entry","mid3","mid3",[]
        checks=[]
        def simulated(f,node,*args,**kw):
            if node=="Screen.ReturnToDecision":
                checks.append(node)
                if conflict:return True
            return hit(f,node,*args,**kw)
        with joint_observations(),patch.object(Frame,"hit",simulated):
            try:
                if previous=="Prep.ShopNext":
                    w.step()
                else:
                    assert live_bridge.dispatch(w,"Prep.Read",w.facts)=="Live.Yield"
                error=None
            except BaseException as exc:
                error=dict(type=type(exc).__name__,text=str(exc))
        assert not ctrl.inputs and session.desktop_wait_owner is None
        row=dict(previous=previous,injected=conflict,queries=checks,inputs=ctrl.inputs,captures=ctrl.log,error=error,checksDone=w.report.doc)
        print(json.dumps(row,ensure_ascii=False),flush=True)
        assert checks==["Screen.ReturnToDecision"] and len(ctrl.log)==1
        assert "read" not in vars(w.reader)
        if conflict:
            assert error and "折叠" in error["text"] and not w.report.doc
        else:
            assert error is None and w.observed["match"]["round"]==3
        result.append(row)

class Probe:
    def read_observation(self, **kw):
        return self.reader.read(self.frame)

    def prep_deadline(self):
        return self.state._deadline

    def start_prep_timer(self,rnd,started,seconds):
        self.state._deadline=min(self.state._deadline,started+seconds)


class Worker(desktop_prep_link.PrepLink,Probe):
    def __init__(self,previous,device="adb",mode=MODE,joint=True,conflict=True):
        self.a=NS(multi=joint)
        self.req=dict(mode="joint" if joint else "solo",device=device,modeId=mode)
        self.state=NS(game=2,round=3,prep_round=3,mode_id=mode,reconnecting=False,
                      clock_round=3,_deadline=perf_counter()+55,check_prep_time=Mock())
        self.guard=NS(check=Mock())
        self.clock=object() if joint else None
        self.gd=NS(mode={"rounds":{"3":{"prepTime":65}}})
        self.facts=dict(previous=previous,multi=joint)
        self.frame=NS(hit=Mock(return_value=conflict),scene=Mock(return_value="preparation"),
                      text=Mock(return_value="18"))
        self.original=Mock(return_value=dict(config={"modeId":mode},match={"round":3}))
        self.reader=NS(read=self.original)
        if previous=="Draft.Next":self._desktop_first_prep=(2,mode,3,43)


class TestFoldedShop(unittest.TestCase):
    def setUp(self):
        stub=patch.dict(sys.modules,{"harness.screen.read":NS(integer=int)})
        stub.start()
        self.addCleanup(stub.stop)

    def test_intercept_and_restore(self):
        for previous in ("Live.Yield","Prep.ShopNext","Draft.Next"):
            for conflict in (False,True):
                with self.subTest(previous=previous,conflict=conflict), patch("desktop_recovery._joint_mode"):
                    w=Worker(previous,conflict=conflict)
                    deadline,link=w.state._deadline,w._desktop_first_prep
                    if conflict:
                        with self.assertRaisesRegex(RuntimeError,"折叠"):w.read_observation(entry=ENTRY)
                        self.assertIs(w._desktop_first_prep,link)
                        self.assertEqual(w.state._deadline,deadline)
                        w.original.assert_not_called()
                    else:
                        self.assertEqual(w.read_observation(entry=ENTRY)["match"]["round"],3)
                        w.original.assert_called_once_with(w.frame)
                        self.assertIsNone(w._desktop_first_prep)
                    w.frame.hit.assert_called_once_with("Screen.ReturnToDecision")
                    self.assertIs(w.reader.read,w.original)

    def test_other_scopes(self):
        for previous in ("Live.Yield","Prep.ShopNext","Draft.Next"):
            for device,mode,joint in (("pc",MODE,True),("adb","mode_multi_abyss",True),
                                      ("adb","mode_multi_normal",True),("adb","mode_single_20",False)):
                if not joint and previous=="Draft.Next":continue
                with self.subTest(previous=previous,mode=mode,device=device),patch("desktop_recovery._joint_mode"):
                    w=Worker(previous,device,mode,joint)
                    self.assertEqual(w.read_observation(entry=ENTRY)["match"]["round"],3)
                    w.frame.hit.assert_not_called()
                    w.original.assert_called_once_with(w.frame)
                    self.assertIs(w.reader.read,w.original)

    def test_other_reads(self):
        w=Worker("Live.Yield")
        for entry in ("ReadScreen","Screen.ReadRoster"):
            w.read_observation(entry=entry)
        w.frame.hit.assert_not_called()


if __name__=="__main__":
    if sys.argv[1:]==["--native"]:replay()
    else:unittest.main()
