"""R1 unsent deployment. Escalate only an exact read-only Maa trace."""
from copy import copy,deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
from test_desktop_frostleaf import APP, KIT, REQUEST, MODE, RUN, SCREEN, DIGEST
import desktop_move_guard as guard

OUT=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment054")).resolve()/"move"


def replay(callback):
    """Snapshot after the actual first move, before the second move was attempted.

    The interrupted command is archived. Its transient commandId and local
    deadline are reconstructed only for the test, never as a receipt.
    """
    base=Path(os.environ.get("LOCALAPPDATA","."))/"ArkAuto/packs/E61BDD6BEFEE6C5F/runs/desktop"/RUN
    archive=Path(os.environ.get("ARK_FROSTLEAF_RUN",base)).resolve()/"live/alpha-ark"
    shot=archive/SCREEN
    for path in (shot,archive/"game00/decisions.jsonl",archive/"game00/state.json"):
        if not path.is_file():
            raise SystemExit(f"缺少霜叶复核原始档案 {path}，请将 ARK_FROSTLEAF_RUN 指向 {RUN} 目录。")
    if sha256(shot.read_bytes()).hexdigest()!=DIGEST:
        raise SystemExit(f"霜叶回放截图摘要不匹配 {shot}")
    rows=[json.loads(s) for s in (archive/"game00/decisions.jsonl").read_bytes().splitlines()]
    assert rows[-1]["decision"]=="stop" and rows[-1]["screenshot"]==SCREEN
    assert rows[-2]["decision"]=="deployment unverified" and rows[-2]["moveProof"]==REQUEST
    assert rows[-3]["result"]["submitted"] is True and rows[-3]["moveProof"]["observedAfterCount"]==1
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],ARK_HARNESS_CONFIG=str(KIT/"config.yaml"),
                      OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2",
                      OMP_WAIT_POLICY="PASSIVE",KMP_BLOCKTIME="0",OPENCV_FOR_THREADS_NUM="1")
    OUT.mkdir(parents=True,exist_ok=True)
    os.chdir(OUT)
    from test_desktop_facing_session import worker_session
    from harness import live
    from harness.config import settings
    from harness.core.checkpoint import load_checkpoint,restore_track
    from harness.screen import capture,commander,deploy,native
    from desktop_worker import JointClock,install_checks
    from ladder_performance import install_field_budget
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from PIL import Image
    import numpy as np
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    logs=OUT/("maa-source" if APP==ROOT else "maa-bundle")
    Tasker.set_log_dir(str(logs))
    class Passive(native.OfflineController):
        def record(self,kind,*args):
            self.events.append((kind,*args))
            return bool(self.playback and self.playback(kind,*args))
        def click(self,*args): return self.record("Click",*args)
        def touch_down(self,*args): return self.record("TouchDown",*args)
        def touch_move(self,*args): return self.record("TouchMove",*args)
        def touch_up(self,*args): return self.record("TouchUp",*args)
        def swipe(self,*args): return self.record("Swipe",*args)
        def press_key(self,*args): return self.record("PressKey",*args)
    with Image.open(shot) as raw:
        ctrl=Passive(np.asarray(raw.convert("RGB"))[:,:,::-1].copy())
    ctrl.events,ctrl.playback=[],None
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    install_field_budget(2)
    with (patch.object(capture,"connect",side_effect=AssertionError("No device")),
          patch.object(commander,"build_card_templates",return_value=None)):
        app=object.__new__(worker_session())
        app.guard=NS(pc=False,check=Mock())
        app.clock=JointClock(pc=False)
        app.req=dict(mode="joint",device="adb",commander="band_bonus",style="sargon",modeId=MODE,
                     stageId=REQUEST["stage"],start="attach")
        app.style=next(s for s in json.loads((APP/"client/data/styles.json").read_bytes()) if s["id"]=="sargon")
        app.gd=live.load(live.NEWSIM_CATALOG).for_mode(MODE)
        app.rules=live.Rules(app.gd)
        app.track=live.Track(app.gd,legacy_equip_snapshot=False)
        old=load_checkpoint(archive/"game00/state.json")
        assert restore_track(app.track,old)
        app.state=live.GameState(**old["state"])
        assert set(app.state.dirty_areas)=={"hand","board"}
        app.state.dirty_areas=[]  # Rewind the failed device_action in memory only.
        app.state.prep_expires_at=None
        app.a=NS(start="attach",multi=True,field_check=False,save_battle_layout=False)
        app.facts=dict(command="move",start="current",screen="preparation",multi=True,limit=False,
                       rewardVisible=False,rewardPending=False,equipmentReward=False,holdingsApplied=True)
        app.observed=deepcopy(rows[-3]["state"])
        app.observed["self"].update(app.track.to_screen(include_overflow=True)["self"],deployCount=1)
        app.model_state=deepcopy(app.observed)
        app.command=deepcopy(rows[-2]["command"])
        app.row=dict(command=app.command,commandId="f"*32,reserveSec=rows[-3]["reserveSec"],
                     round=1,decision="prep",state=app.model_state)
        app._move_request=dict(round=1,position=app.track.move_position(),uid=2,
                               to=app.command["to"],dir=app.command["dir"])
        app.stop_event,app.trial,app.choice_source=None,None,None
        app._shop_open=False
        app.log,app.save,app.publish,app.io_battle=Mock(),Mock(),Mock(),Mock()
        app.backend=NS(turn=(0,1),fielded={1,2},benched=set())
        app.events=live.Events()
        install_checks(app.guard)
        session=capture.session(controller=ctrl,catalog=settings("paths").catalog,log_dir=logs)
        app.tasker,app.reader=session.tasker,session.reader
        app.reader.mode_id_hint=MODE
        app.reader.band_id_hint="band_bonus"
        app.reader.shop_level_hint=1
        app.reader.stage_hint=REQUEST["stage"]
        board=deploy.read_board(KIT/"calib/board.m12.json")
        app.board_calibration=lambda stage:board
        assert guard._request(app)==REQUEST
        app._prep_timer=((0,1),perf_counter())
        app.state._deadline=perf_counter()+20
        return callback(app,ctrl,app.tasker.screen_recognizers.resource,logs)


def fixture():
    cmd=dict(name="move",uid=2,dir="RIGHT",to=dict(area="board",row=9,col=4))
    proof=dict(REQUEST,noInput=dict(game=0,round=1,count=1,cap=8,stage=REQUEST["stage"],modeId=MODE,
               seconds=20,uid=2,commandId="f"*32,reason="source_duplicate",nodes=list(guard._PASSIVE)))
    return proof,cmd


class GuardTests(unittest.TestCase):
    def test_native_budget_requires_valid_clocks_and_an_existing_deployment(self):
        live=NS(state=NS(game=0),prep_deadline=lambda:116.8,row=dict(reserveSec=16.5))
        with patch.object(guard,"perf_counter",return_value=100.1), \
             patch.object(guard,"_read",return_value=dict(hint=None,seconds=16)) as read:
            preflight=guard._Preflight(live,dict(REQUEST,modeId="mode_multi_normal"))
            self.assertFalse(preflight.enabled)
            with self.assertRaises(guard._ReviewStopped):
                preflight.observe(None,100)
            self.assertEqual(preflight.miss,("native_budget",16))
            with patch.dict(live.row,reserveSec=float("nan")),self.assertRaisesRegex(RuntimeError,"剩余时间"):
                preflight.observe(None,100)
            self.assertIsNone(preflight.miss)
            empty=guard._Preflight(live,dict(REQUEST,count=0))
            read.return_value=dict(hint=None,seconds=4)
            with self.assertRaises(guard._WindowClosed):
                empty.observe(None,100)
            self.assertIsNone(empty.miss)
            proof,cmd=fixture()
            proof["modeId"]=proof["noInput"]["modeId"]="mode_multi_normal"
            for reason in ("source_duplicate","source_budget"):
                proof["noInput"]["reason"]=reason
                self.assertFalse(guard.valid_no_input(proof,cmd))
            proof["noInput"]["reason"]="native_budget"
            self.assertTrue(guard.valid_no_input(proof,cmd))

    def test_timeouts_require_full_trace_and_correct_click(self):
        def job(fold=False,pc=False):
            nodes=[]
            for i,name in enumerate((guard._FOLDED if fold else guard._PASSIVE),1):
                click=name=="Scene.FoldShop"
                action=NS(name=name,success=True,action_id=i,action=NS(value="Click" if click else "DoNothing"),
                          result=NS(point=[1200 if pc else 1180,675]))
                nodes.append(NS(name=name,node_id=i,completed=bool(name),action=action if name else None,recognition=None))
            return NS(nodes=nodes,succeeded=False)
        for pc in (False,True):
            for fold in (False,True):
                z=job(fold,pc)
                self.assertEqual(guard._passive_trace(z,pc),guard._FOLDED if fold else guard._PASSIVE)
                if fold:
                    self.assertIsNone(guard._passive_trace(z,not pc))
                for i in range(len(z.nodes)):
                    removed=deepcopy(z)
                    removed.nodes.pop(i)
                    if z.nodes[i].name!="Scene.FoldShop":
                        self.assertIsNone(guard._passive_trace(removed,pc))
                    repeated=deepcopy(z)
                    repeated.nodes.insert(i,z.nodes[i])
                    self.assertIsNone(guard._passive_trace(repeated,pc))
                for n in z.nodes[:-1]:
                    for obj,k,value in ((n,"completed",False),(n,"node_id",0),(n.action,"action_id",0),(n.action,"name","changed"),
                                        (n.action,"success",False),(n.action.action,"value","TouchDown")):
                        with patch.object(obj,k,value):
                            self.assertIsNone(guard._passive_trace(z,pc))
                for obj,k,value in ((z,"succeeded",True),(z.nodes[-1],"completed",True),
                                    (z.nodes[-1],"recognition",object()),(z.nodes[-1],"action",object()),
                                    (z.nodes[-1],"name","Board.PickHand")):
                    with patch.object(obj,k,value):
                        self.assertIsNone(guard._passive_trace(z,pc))

    def test_serialized_proof_does_not_authorize_a_live_attempt(self):
        proof,cmd=fixture()
        self.assertTrue(guard.valid_no_input(proof,cmd))
        error=guard.DeploymentNotSent("部署前复核未通过，未触发拖动")
        error.proof=proof
        self.assertFalse(guard.is_unsent(NS(command=cmd),error))
        for k,v in (("game",False),("round",2),("stage","m12"),("count",True),("cap",9),
                    ("seconds",0),("uid",1),("commandId","unverified"),("reason","failure"),
                    ("nodes",guard._PASSIVE[:-1]),("nodes",guard._PASSIVE+["Board.PickHand"])):
            with patch.dict(proof["noInput"],{k:v}):
                self.assertFalse(guard.valid_no_input(proof,cmd))
        for bad in (dict(guarded=True),dict(gesture=True),dict(afterRound=1),dict(sourceIndex=True),
                    dict(count=0,noInput=dict(proof["noInput"],count=0)),dict(id="other")):
            self.assertFalse(guard.valid_no_input(dict(proof,**bad),cmd))
        for bad in (dict(uid=3),dict(dir="UP"),dict(name="ready"),dict(to=dict(cmd["to"],col=5))):
            self.assertFalse(guard.valid_no_input(proof,dict(cmd,**bad)))

    def test_native_traces_never_count_a_refusal_as_a_move(self):
        import desktop_move_audit as audit
        proof,_=fixture()
        actions=[("Motion.Send","DoNothing",True),("Board.Deploy","DoNothing",True),
                 ("Scene.Navigate","DoNothing",True),("Scene.BoardAccess","DoNothing",True),
                 ("Board.Begin","DoNothing",True),("Motion.Deploy","Custom",False),
                 ("Prep.Move","Custom",False),("Battle.ClickReady","Click",True)]
        events=[(i,dict(name=k,action=a,success=b)) for i,(k,a,b) in enumerate(actions)]
        audit._unsent_trace(events,proof,"adb",8)
        with self.assertRaises(ValueError):
            audit._unsent_trace(events,proof,"pc",8)
        for action in ("LongPressKey","LongPress"):
            with patch.dict(events[-1][1],action=action):
                audit._unsent_trace(events,proof,"pc",8)
                with self.assertRaises(ValueError):
                    audit._unsent_trace(events,proof,"adb",8)
        for i,(t,e) in enumerate(events):
            with self.assertRaises((ValueError,StopIteration)):
                audit._unsent_trace(events[:i]+events[i+1:],proof,"adb",8)
            with patch.dict(e,success=not e["success"]), self.assertRaises(ValueError):
                audit._unsent_trace(events,proof,"adb",8)
        extra=[(4.5,dict(name="Board.PickHand",action="TouchDown",success=True))]
        with self.assertRaises(ValueError):
            audit._unsent_trace(events[:5]+extra+events[5:],proof,"adb",8)
        proof["noInput"]["nodes"]=guard._FOLDED
        fold=[(3.5,dict(name="Scene.FoldShop",action="Click",success=True,detail=dict(point=[1180,675])))]
        audit._unsent_trace(events[:4]+fold+events[4:],proof,"adb",8)
        with self.assertRaises(ValueError):
            audit._unsent_trace(events[:4]+fold+events[4:],proof,"pc",8)


def frames(app,ctrl,resources,logs):
    import desktop_bench as bench
    from harness.screen import live_bridge
    from desktop_probe import decode_frame
    original=ctrl.image
    before=app.track.to_screen(include_overflow=True)
    report=dict(run=RUN,sha256=DIGEST,offline=True,deviceInputs=0,realLiveTest=False,
                synthetic=["clock","commandId","repeated archived frame",
                           "shop-to-board transition in fold cases","missing source and target controls",
                           "strong native hand recognition and short reserve in nativeBudget"],
                trials={})
    def attempt(name,reason):
        app.state.dirty_areas=[]
        app.state._deadline=perf_counter()+20
        app.row.pop("moveProof",None)
        ctrl.events.clear()
        started = perf_counter()
        try:
            live_bridge.dispatch(app,"Prep.Move",app.facts)
        except guard.DeploymentNotSent as exc:
            bound = guard.is_unsent(app,exc)
            elapsed = round(1000*(perf_counter()-started), 1)
            assert exc.reason==reason and bound, (name, reason, exc.reason, bound, elapsed,
                                                   app.row["reserveSec"], ctrl.events)
            assert exc.proof is app.row["moveProof"]
            assert not guard.is_unsent(app,copy(exc))
            assert app.state.pending_action is None and set(app.state.dirty_areas)=={"hand","board"}
            assert app.track.to_screen(include_overflow=True)==before
            assert app.tasker.screen_recognizers.desktop_move is None
            assert not app.log.called and not app.io_battle.called
            assert exc.proof["noInput"]["seconds"]==20
            for k,v in (("commandId","a"*32),("moveProof",deepcopy(exc.proof)),("result",{})):
                with patch.dict(app.row,{k:v}):
                    assert not guard.is_unsent(app,exc)
            for obj,k,value in ((app,"command",deepcopy(app.command)),(app,"row",dict(app.row)),
                                (app.state,"game",1),(app.state,"round",2),
                                (app.track.hand[8],"uid",3)):
                with patch.object(obj,k,value):
                    assert not guard.is_unsent(app,exc)
            with patch.dict(exc.proof["noInput"],seconds=19):
                assert not guard.is_unsent(app,exc)
            assert guard.is_unsent(app,exc)
            if name in ("fold","nativeBudget"):
                assert exc.proof["noInput"]["nodes"]==guard._FOLDED
                assert [e[0] for e in ctrl.events]==["TouchDown","TouchUp"]
                assert ctrl.events[0][2:4]==(1180,675)
            else:
                assert not ctrl.events and exc.proof["noInput"]["nodes"]==guard._PASSIVE
            report["trials"][name]=dict(proof=deepcopy(exc.proof),events=list(ctrl.events),elapsedMs=elapsed)
            print(name,reason,ctrl.events,flush=True)
        else:
            raise AssertionError("Failed preflight produced a move receipt")
    attempt("duplicate","source_duplicate")
    with patch.dict(app.row,reserveSec=20):
        attempt("budget","source_budget")
    with patch.object(guard.review,"hint",return_value=None):
        attempt("source","source_unresolved")
    with patch.object(guard,"_tile",return_value=None):
        attempt("target","target_unresolved")
    # A separate historical shop frame exercises the real navigation click.
    # Only its fold action is relevant. This is not a real continuous round.
    ctrl.image=decode_frame(ROOT/".runtime/trial10/joint034-err7.png")
    def advance(*args):
        ctrl.image=original
        return True
    ctrl.playback=advance
    attempt("fold","source_duplicate")
    ctrl.image=decode_frame(ROOT/".runtime/trial10/joint034-err7.png")
    native=dict(screenSlot=8,status="occupied",id=REQUEST["id"])
    with (patch.dict(app.row,reserveSec=20),
          patch.object(bench,"source_slot",return_value=native),
          patch.object(guard.review,"hint",side_effect=AssertionError("unexpected weak source"))):
        attempt("nativeBudget","native_budget")
    ctrl.playback=None
    dest=OUT/("unsent-source.json" if APP==ROOT else "unsent-bundle.json")
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        replay(frames)
    else:
        unittest.main()
