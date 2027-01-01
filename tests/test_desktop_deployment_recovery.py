"""Offline replay of a skipped R1 placement. No game, controller connection or ADB.

The static archive has ONE valid HUD. A matching second frame token and the
terminal mode label are scripted only in the positive integration test. Use
the actual Maa job, router, active recognizers, ledger, deadline, Ready and
native trace audit in both the positive and negative cases.
"""
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter,sleep,time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
from test_desktop_move_unsent import replay,APP,KIT,OUT,MODE,guard,fixture
import desktop_recovery as rec
import desktop_deployment_recovery as recovery
import desktop_hud as hud
from desktop_worker import Report

CASES=("frozen","changedCount","clockRollback","wrongRound","wrongMode","scriptedSuccess","delayedSuccess")
SUCCESS=("scriptedSuccess","delayedSuccess")


def replay_case(name,app,ctrl,resource,logs):
    import desktop_pc_settle
    from harness import live as harness
    from harness.screen import live_bridge,flow
    from harness.core.execution import SaleNotSent
    from harness.screen.board.layout import LayoutUnverified
    from desktop_probe import decode_frame
    from desktop_joint_audit import _deployment_fallback
    from desktop_move_audit import move_audit,_native
    # The archive starts immediately before the failed Prep.Move. Drive the
    # exact inner entry without replaying earlier purchases or the first swipe.
    inner=NS(dispatch=lambda owner,entry,facts:live_bridge.dispatch(owner,"Prep.Move",facts))
    rec._install(inner,app.guard.check,LayoutUnverified,SaleNotSent)
    app.catalog_dir=KIT/"data"
    app.slots=app.reader.slots
    # Restore the archived MuMu request identity only. capture.connect is
    # patched to fail and the native controller has no connection to a device.
    app.req.update(token="127.0.0.1:16384")
    app.tasker.screen_recognizers.desktop_dispatch_required=True
    orders=[]
    order_checks=desktop_pc_settle.order_checks
    def observed_order(session,options):
        applied=order_checks(session,options)
        orders.append((applied,options["Battle.ReadyOnce"]["timeout"]))
        return applied
    app.report=Report(OUT,dict(app.req,session="offline-skip-"+name))
    app.report.write=Mock()
    del app.log
    rows=[dict(decision="prep start",round=1,t=time())]
    observed=[]
    original_deadline=app.prep_deadline()
    timer=app.start_prep_timer
    shifts=[]
    def checked_timer(*args,**kwargs):
        timer(*args,**kwargs)
        shift=app.prep_deadline()-original_deadline
        shifts.append(round(1000*shift,3))
        assert shift<=0,shift
    read=hud.deployment_frame
    def inspect(*args,**kw):
        snap,view,band=read(*args,**kw)
        assert (snap["screen"],snap["prepSeconds"],snap["round"],band)==("preparation",20,1,"band_bonus")
        assert view["self"]["deployCount"]==1 and view["self"]["deployCap"]==8
        observed.append(deepcopy(snap))
        if len(observed)==(3 if name=="delayedSuccess" else 2) and name!="frozen":
            # Only emulate a fresh capture ID. Never alter the original image.
            snap=dict(snap,frame="a"*64)
        return snap,view,band

    terminal=decode_frame(ROOT/".runtime/trial10"/("joint034-r3end.png" if name=="wrongRound" else "joint034-r1b.png"))
    class Monitor(flow.Frame):
        def rows(self,node,*args,**kw):
            if node=="Screen.Mode" and ctrl.events and name in SUCCESS:
                # The archived R1 battle is standard, not ultimate. Only
                # the positive control overrides its recognized label.
                return [NS(text="终极模拟",score=.999)]
            return super().rows(node,*args,**kw)
        def text(self,node,*args,**kw):
            value=super().text(node,*args,**kw)
            if len(observed)==2 and not ctrl.events:
                if name=="changedCount" and node=="Screen.DeployCollapsed":
                    return "8"
                if name=="clockRollback" and node=="Screen.PrepSeconds":
                    return "21"
            return value
    def playback(kind,*args):
        if kind in ("Click","TouchDown"):
            ctrl.image=terminal
        return len(ctrl.events)<=2
    ctrl.playback=playback
    frozen=deepcopy(app.track.to_screen(include_overflow=True))
    steps=app.state.actions
    sleep(.03)
    started=perf_counter()
    reason=None
    with patch.object(hud,"deployment_frame",inspect),patch.object(flow,"Frame",Monitor), \
         patch.object(desktop_pc_settle,"order_checks",observed_order), \
         patch.object(app,"start_prep_timer",checked_timer), \
         patch.object(harness.Live,"log",lambda owner,row:rows.append(deepcopy(dict(row,t=time())))):
        try:
            assert inner.dispatch(app,"Live.Step",app.facts)=="Live.Yield"
        except RuntimeError as exc:
            if name in SUCCESS:
                raise
            reason=str(exc)
        assert app.tasker.screen_recognizers.desktop_wait_owner is None
        assert getattr(app.tasker.screen_recognizers,"desktop_unsent_ready",None) is None
    elapsed=round((perf_counter()-started)*1000,1)
    assert len(observed)==(3 if name in ("frozen","delayedSuccess") else 2), observed
    assert len({o["frame"] for o in observed})==1
    assert app.state.actions==steps and frozen==app.track.to_screen(include_overflow=True)
    assert app.state.pending_action is None and set(app.state.dirty_areas)=={"board","hand"}
    assert app.report.doc["actions"]==0 and not app.report.doc.get("verifiedDeployments")
    assert not any(r.get("decision")=="prep" for r in rows)
    failed = app.report.doc.get("readyInterruption")
    assert orders==([] if name=="frozen" else [(True,1000)]), (name,orders,reason)
    if name in SUCCESS:
        assert not failed
    else:
        expected = {"frozen": "not_requested", "changedCount": "not_sent", "clockRollback": "not_sent"}
        assert failed and failed["input"]==expected.get(name,"sent"), (
            name,failed,reason,elapsed,getattr(app,"_failed_ready_hud",None),ctrl.events,rows[-1])
        assert failed["round"]==1 and failed["mode"]=="mode_multi_abyss"
    sends=[v[0] for v in ctrl.events]
    if name in ("frozen","changedCount","clockRollback"):
        assert not sends,ctrl.events
    else:
        assert sends==["TouchDown","TouchUp"],ctrl.events
    if name in SUCCESS:
        assert not reason and [r["decision"] for r in rows[1:]]==["starting battle","prep recovery"],rows
        assert _deployment_fallback(rows[-1]) and rows[-1]["result"]["ready"]["readyProof"]["clicks"]==1
        report=rows[-1]["result"]
        if name=="delayedSuccess":
            assert report["recoverySource"]=="mumu_frostleaf_duplicate"
            frames=report["recoveryFrames"]
            assert [s["status"] for s in frames]==["verified","duplicate","verified"]
            assert frames[0]["frame"]==frames[1]["frame"]!=frames[2]["frame"]
            assert [c["frame"] for c in report["checks"]]==[frames[0]["frame"],frames[2]["frame"]]
        else:
            assert "recoveryFrames" not in report
        assert app.report.doc["keptRosterReady"]==1 and app.report.doc["timedReady"]==1
        assert app.report.doc["readyRounds"]==[1] and app.report.doc["minReadyMarginSec"]>0
        assert app.facts["screen"]=="battle" and app.state.prep_round is None
        app.io_battle.assert_called_once()
        zone=datetime.now().astimezone().tzinfo
        flags,counts=move_audit(rows,logs,os.getpid(),zone,"adb",require_hud=True,require_source=True)
        if flags:
            print("trace",dict(flags),[(v["name"],v["success"]) for t,v in _native(logs,os.getpid(),zone,navigation=True)
                                        if t>=rows[0]["t"]-.003],flush=True)
        assert not flags and not sum(counts.values())
    else:
        assert reason and not any(r["decision"] in ("starting battle","prep recovery") for r in rows)
        assert rows[-1]["decision"]=="deployment unverified" and rows[-1]["moveProof"]["noInput"]
        assert not app.report.doc.get("keptRosterReady")
        app.io_battle.assert_not_called()
        failed=rows[-1]
        print(name,failed["recoveryStage"],failed["readyInput"],getattr(app,"_ready_failure",None),flush=True)
        assert failed["readyTerminalVerified"] is False
        if name=="frozen":
            assert len(failed["recoveryChecks"])==1
            assert [r["status"] for r in failed["recoveryFrames"]]==["verified","duplicate","duplicate"]
            assert (failed["recoveryStage"],failed["readyInput"])==("distinct_frame","not_requested")
        elif name in ("wrongMode","wrongRound"):
            assert (failed["recoveryStage"],failed["readyInput"])==("ready_after_input","sent")
        else:
            assert (failed["recoveryStage"],failed["readyInput"])==("ready_before_input","not_sent")
        if name!="frozen":
            assert [r["decision"] for r in rows[1:]]==["ready unverified","deployment unverified"],rows
            assert len(rows[-1]["recoveryChecks"])==2
            assert rows[-1]["readyRequested"] is True
        expected={"wrongRound":"回合不一致","wrongMode":"未核实本局多人模式",
                  "changedCount":"部署人数","clockRollback":"倒计时回退"}
        if name in expected:
            assert expected[name] in reason,reason
    if name!="frozen":
        # Re-entering the same round after either a rejected or a successful
        # Ready cannot click again. The first failure/receipt remains the last.
        before=list(ctrl.events)
        try:
            app.flow("ready-battle",expected_round=1)
        except RuntimeError as exc:
            assert "不重复" in str(exc)
        else:
            raise AssertionError("Repeated Ready")
        assert ctrl.events==before
    assert shifts and max(shifts)<=0
    result=dict(case=name,elapsedMs=elapsed,readyOrdering=orders,rawHud=observed,deadlineShiftsMs=shifts,offlineEvents=ctrl.events,
                outcome=reason or "synthetic continuation",rows=rows,deviceInputs=0,
                dragCount=0,ledgerUnchanged=True,simulatedRoundTransition=app.io_battle.called)
    (OUT/(name+".json")).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    print(name,sends,reason or "synthetic continuation",flush=True)


def timed_refusal(pc=False, seconds=6, local=130., prior=None, reason="native_budget"):
    """Build the original exception through the real passive preflight path."""
    proof,cmd=fixture()
    proof.pop("noInput")
    piece=NS(uid=proof["uid"],kind="chess",id=proof["id"])
    slot=proof["sourceIndex"]
    hand=[None]*10
    hand[slot]=piece
    track=NS(hand=hand,board={},deployed_chess_count=lambda:1,
             _loc_by_uid=lambda uid:dict(area="hand",idx=slot,piece=piece))
    state=NS(game=0,round=1,clock_round=1,prep_round=1,holdings_round=1,band_id="band",mode_id=MODE,
             stage_id=proof["stage"],dirty_areas=[],reconnecting=False,shop_level_uncertain=False,
             pending_action=None,pending_opening=None,pending_upgrade_round=None,pending_equipment_reward=None,
             pending_mimic_recruit=None,end_round=None,layout_before=None,layout_step=None)
    own=dict(deployField="normal",deployTiles=["9,4"],deployCount=1,deployCap=8,canReady=True,shop={},
             board=[dict(row=1,col=2)],hand=[vars(p) if p else None for p in hand],funds=5,lp=12)
    view=dict(self=own,match=dict(round=1,stageId=state.stage_id),config=dict(modeId=MODE))
    app=NS(track=track,state=state,observed=deepcopy(view),model_state=view,guard=NS(pc=pc,check=Mock()),
           reader=NS(mode_id_hint=MODE),gd=NS(mode_id=MODE,boss_round=14,hidden_round=15),
           command=cmd,row=dict(command=cmd,round=1,commandId="f"*32,reserveSec=17.2 if pc else 16.5),
           tasker=NS(screen_recognizers=NS(pending_facing=None)),a=NS(multi=True,start="attach"),
           req=dict(modeId=MODE,mode="joint",device="pc" if pc else "adb",commander="band"),
           facts=dict(command="move",screen="preparation",multi=True,holdingsApplied=True,start="current"),
           multi_modes={MODE},backend=NS(turn=(0,1)),clock=Mock(),stop_event=None,deadline=local,
           log=Mock(),ready_battle=Mock(),save=Mock())
    app.prep_deadline=lambda:app.deadline
    app.start_prep_timer=Mock(side_effect=lambda r,t,left:setattr(app,"deadline",min(app.deadline,t+left)))
    p=app.row["moveProof"]=guard._request(app)
    state.pending_action=dict(action="layout",round=1,areas=["hand","board"])
    check=guard._Preflight(app,p)
    if prior is not None:
        check.hud(99.5,prior)
    check.hud(100.,seconds)
    check.missed(reason,seconds)
    nodes=[]
    for i,name in enumerate(guard._PASSIVE,1):
        action=NS(name=name,action_id=i,success=True,action=NS(value="DoNothing"))
        nodes.append(NS(node_id=i,name=name,completed=bool(name),action=action if name else None,recognition=None))
    error=check.unsent(NS(succeeded=False,nodes=nodes),guard._ReviewStopped(),pc)
    assert guard.is_unsent(app,error)
    state.pending_action=None
    state.dirty_areas=["hand","board"]
    return app,error


class Rejection(unittest.TestCase):
    def test_unpersisted_timer_is_anchored_before_hud_can_restart_it(self):
        for persisted in (False, True):
            live,error=timed_refusal(seconds=20,local=115.)
            live.state.prep_expires_at=None
            def arm(rnd, start, remaining):
                self.assertEqual((rnd,start+remaining),(1,115.))
                if persisted:
                    live.state.prep_expires_at=1115.
            live.start_prep_timer.side_effect=arm
            with patch.object(recovery,"perf_counter",return_value=101.):
                self.assertEqual(recovery._carry_deadline(live,error,(0,1),live.guard.check),persisted)
            live.start_prep_timer.assert_called_once()

    def test_only_this_request_can_describe_failed_ready_input(self):
        live,_=timed_refusal()
        live._ready_attempt=(0,1)
        valid=dict(game=0,round=1,mode=MODE,input="sent",stage="click")
        live._ready_failure=valid
        def status(prior=None):
            return recovery._ready_failure_input(live,(0,1),MODE,prior)
        self.assertEqual(status(),"sent")
        self.assertEqual(status(valid),"unknown")
        for update in (dict(round=2),dict(mode="other"),dict(game=1),dict(game=False),
                       dict(stage="aborted"),dict(input="not_sent")):
            live._ready_failure={**valid,**update}
            self.assertEqual(status(),"unknown")
        live._ready_failure=dict(valid,input="not_sent",stage="aborted")
        self.assertEqual(status(),"not_sent")
        live._ready_attempt=(0,2)
        self.assertEqual(status(),"unknown")

    def test_duplicate_gets_at_most_one_new_observation_on_the_original_clock(self):
        for case,reads in (("distinct",3),("duplicate",3),("reversed",3),("jump",3),
                           ("changed",2),("conflict",2),("unsupported",2),("wrong_device",2),
                           ("budget",2),("late",2),("overrun",3),("stopped",2),("different_turn",2)):
            with self.subTest(case=case):
                owner,error=timed_refusal(seconds=20,reason="source_duplicate")
                owner.req["token"]="127.0.0.1:16384"
                if case=="unsupported":
                    owner.req.pop("token")
                now=100.
                counts=[]
                def take(live,guard,*,unsent):
                    nonlocal now
                    self.assertTrue(unsent)
                    counts.append(True)
                    index=len(counts)
                    now+=.3
                    seconds=20
                    if index==2:
                        if case=="wrong_device": live.guard.pc=True
                        if case=="budget": live.deadline=now+6
                        if case=="stopped": live.stop_event=NS(is_set=lambda:True)
                        if case=="late": now=104.1
                        if case=="different_turn": live.state.round=2
                        if case=="conflict": seconds=19
                    if index==3:
                        seconds={"reversed":21,"jump":11,"duplicate":20}.get(case,19)
                        if case=="overrun": now=105.01
                    live._observation=dict(frame=("a" if index<3 or case=="duplicate" else "b")*64,
                                           prepSeconds=seconds)
                    view=deepcopy(live.observed)
                    if case=="changed" and index==2:
                        view["self"]["funds"]+=1
                    return view
                checks=[]
                with (patch.object(recovery,"_frame",take), patch.object(rec,"perf_counter",lambda:now),
                      patch.object(recovery,"perf_counter",lambda:now)):
                    view=recovery._verify_pair(owner,error,(0,1),owner.guard.check,checks)
                self.assertEqual(len(counts),reads)
                self.assertEqual(bool(view),case=="distinct")
                self.assertEqual([v["frame"] for v in checks],
                                 ["a"*64,"b"*64] if view else ["a"*64])
                owner.ready_battle.assert_not_called()

    def test_late_six_and_earlier_poll_expire_before_recovery_reads(self):
        for pc in (True,False):
            for seconds,prior,now,expected in ((6,None,100.65,106.), (7,7,100.5,106.5)):
                with self.subTest(pc=pc,seconds=seconds):
                    live,error=timed_refusal(pc,seconds,prior=prior)
                    with (patch.object(recovery,"perf_counter",return_value=now),
                          patch.object(rec,"perf_counter",return_value=now),
                          patch.object(recovery,"_frame") as frame):
                        self.assertFalse(recovery.recover(live,error,live.guard.check))
                        frame.assert_not_called()
                    self.assertEqual(live.deadline,expected)
                    self.assertEqual(live.log.call_args.args[0]["decision"],"deployment unverified")
                    live.ready_battle.assert_not_called()
                    self.assertTrue(guard.valid_no_input(error.proof,live.command))

    def test_clock_cannot_be_replaced_or_lent_to_another_round(self):
        for case in ("missing","changed","state","round","noop","notFinite","swapWhileSaving"):
            with self.subTest(case=case):
                live,error=timed_refusal(seconds=12)
                if case=="missing": del error._preflight_clock
                if case=="changed": error._preflight_clock=(*error._preflight_clock[:-1],120)
                if case=="state": live.state=deepcopy(live.state)
                if case=="round": live.state.round=2
                if case=="noop": live.start_prep_timer=Mock()
                if case=="notFinite": live.deadline=float("nan")
                if case=="swapWhileSaving":
                    def swap(*args):
                        live.deadline=112.
                        live.state=deepcopy(live.state)
                    live.start_prep_timer=swap
                with (patch.object(recovery,"perf_counter",return_value=100.65),
                      patch.object(rec,"perf_counter",return_value=100.65),
                      patch.object(recovery,"_verify_pair") as pair):
                    self.assertFalse(recovery.recover(live,error,live.guard.check))
                    pair.assert_not_called()
                live.ready_battle.assert_not_called()

    def test_keeps_earlier_local_cutoff_and_checks_after_save(self):
        for local in (109.,130.):
            live,error=timed_refusal(seconds=12,local=local)
            live.state.check_prep_time=Mock()
            live.save.side_effect=lambda:setattr(live,"deadline",105.)
            with (patch.object(recovery,"perf_counter",return_value=100.65),
                  patch.object(rec,"perf_counter",return_value=100.65),
                  patch.object(recovery,"_verify_pair",return_value=live.observed) as pair):
                self.assertFalse(recovery.recover(live,error,live.guard.check))
                pair.assert_called_once()
            self.assertEqual(live.start_prep_timer.call_count,int(local>112))
            live.save.assert_called_once()
            live.ready_battle.assert_not_called()

    def test_ordinary_error_or_unbound_error_never_authorizes_ready(self):
        for e in (RuntimeError("未拖动"),guard.DeploymentNotSent("未拖动")):
            app=Mock()
            self.assertFalse(recovery.recover(app,e,Mock()))
            app.ready_battle.assert_not_called()

    def test_checks_require_same_count_time_and_two_distinct_frames(self):
        for case in ("ok","duplicate","reversed","jump","identity","cap","count","time","age","stopped"):
            with self.subTest(case=case):
                owner=NS(stop_event=None)
                action=NS(proof=dict(count=1,cap=8,noInput=dict(seconds=20)))
                reads=[]
                def take(live,guard,*,unsent):
                    self.assertTrue(unsent)
                    first=not reads
                    reads.append(True)
                    f="0" if first or case=="duplicate" else "1"
                    seconds=20 if first else {"reversed":21,"jump":12,"time":5}.get(case,19)
                    live._observation=dict(frame=f*64,prepSeconds=seconds)
                    return {"deployed":2 if case=="count" else 1,"cap":9 if case=="cap" else 8,
                            "stage":"other" if case=="identity" and not first else "expected"}
                with patch.object(recovery,"_same_round",return_value=case!="stopped"), \
                     patch.object(recovery,"_remaining",return_value=19),patch.object(recovery,"_frame",take), \
                     patch.object(recovery,"ready_context",lambda live,v:v), \
                     patch.object(recovery,"perf_counter",side_effect=[0,.001,.03,.24,4.5 if case=="age" else .25,.5]):
                    view=recovery._verify_pair(owner,action,(0,1),Mock(),[])
                self.assertEqual(bool(view),case=="ok")


if __name__=="__main__":
    if sys.argv[1:]==["--frames"]:
        target=Path(__file__).resolve()
        for name in CASES:
            subprocess.run([sys.executable,"-B","-X","utf8",str(target),"--case",name],check=True)
        result=dict(offline=True,deviceInputs=0,verifiedLive=False,
            setup="Actual R1 static HUD. Frozen test has no substitutions. Others script a different second (or delayed third) digest. Positive controls also script the post-click mode on a different match's R1 battle. The wait loop is intercepted after dispatch.",
            cases=[json.loads((OUT/(n+".json")).read_bytes()) for n in CASES])
        (OUT/"recovery.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    elif sys.argv[1:2]==["--case"] and sys.argv[2] in CASES:
        replay(lambda *args:replay_case(sys.argv[2],*args))
    else:
        unittest.main()
