"""Test the real Maa gesture chain with an offline controller. Never connects to a device."""
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
sys.path[:0] = [str(APP/"tools"),str(ROOT/"tests")]
import desktop_move_guard as guard


def frames(app,ctrl,resources,model,logs):
    from desktop_probe import decode_frame
    from harness.screen import deploy, native, hand
    import desktop_bench
    from harness.screen.session import run,task_recognition
    from harness.screen import live_bridge
    from desktop_move_audit import move_audit,_native
    from datetime import datetime
    from time import time,sleep
    p = guard._request(app)
    assert p["sourceIndex"] == 8 and p["uid"] == 17 and p["count"] == 7
    original = ctrl.image
    actual, events = [], []
    ctrl.playback = lambda *args: events.append(args) or len(events) < 100
    ctrl.image = decode_frame(ROOT/".runtime/trial10/joint034-r4b.png")
    # Two convincing bench identities on unsuitable screens. R4 lacks
    # the prep HUD. The open R6 operator panel shifts the field left.
    def capture(context,argv):
        frame = native.Frame(context,argv.image)
        bench = hand.bench_matches(app.reader,frame.image)
        slot = next(e for e in bench if e["screenSlot"]==idx)
        left = int(frame.text("Screen.DeployCollapsed", min_score=.75))
        print("hud", rnd,frame.hit("Scene.BoardVisible"),frame.hit("Recovery.Notice"),
              frame.hit("Board.FacingCancelIcon"), frame.text("Round.Number"),
              frame.text("Screen.PrepSeconds",min_score=.95),left,slot,flush=True)
        assert frame.hit("Scene.Obstruction") == (rnd==6)
        rows = []
        for key in app.model_state["self"]["deployTiles"]:
            r,c = map(int,key.split(","))
            info = dict(p,round=rnd,id=slot["id"],sourceIndex=idx,row=r,col=c,count=p["cap"]-left)
            observed = guard._tile(app,frame.image,info)
            rows.append(dict(row=r,col=c,tile=observed))
            if observed == "empty":
                old = app.state.round
                app.state.round = rnd
                try:
                    value = guard._read(app,frame,info,True)
                    assert value is None
                    assert frame.hit("Scene.BoardVisible") == (rnd==6)
                    actual.append(dict(round=rnd,obstructed=rnd==6, rejected=True, apparentSource=slot))
                    break
                finally:
                    app.state.round = old
        print("R",rnd,actual[-1:],rows[:3],flush=True)
        return (0,0,1,1)
    with task_recognition(app.tasker,"ArkDeploy",NS(analyze=capture)):
        probe = {"recognition":"Custom","custom_recognition":"ArkDeploy","pre_delay":0,"post_delay":0,
                 "timeout":500}
        rnd,idx=4,6
        assert run(app.tasker,"Test.Probe",{"Test.Probe":probe}).succeeded
        ctrl.image = decode_frame(ROOT/".runtime/trial10/joint034-game5.png")
        rnd,idx=6,5
        assert run(app.tasker,"Test.Probe",{"Test.Probe":probe}).succeeded
    assert len(actual)==2 and not events and all(v["rejected"] for v in actual)
    # This historical image is frozen with the details panel open. Navigation
    # must stop after at most one close, even if it would otherwise loop.
    saved = list(app.state.dirty_areas)
    try:
        app.io_move()
    except RuntimeError as err:
        print("static details",err,events[:4],flush=True)
        assert [a[0] for a in events]==["TouchDown","TouchUp"]
        assert list(events[0][2:4])==[1030,70]
    else:
        raise AssertionError("static panel was accepted")
    app.state.dirty_areas=saved
    events.clear()
    assert resources.override_pipeline({"Board.Deploy":{"next":["Board.Begin"]}})
    # Same production move, on a real wrong-round image: there must be no drag.
    try:
        app.io_move()
    except RuntimeError as err:
        print("R6 -> R7 rejected",err,events)
        assert "回合已变化" in str(err) and not events
        assert app.row["moveProof"]["guarded"] is False
        assert app.tasker.screen_recognizers.desktop_move is None
    else:
        raise AssertionError("wrong round was accepted")
    assert app.track.hand[8] and app.track.deployed_chess_count()==7
    app.state.dirty_areas=saved
    ctrl.image = original
    # R7 only has a shop-expanded archive. Keep round and pre-hand OCR real.
    # Simulate the unavailable folded board, picker and post-deployment signals.
    assert resources.override_pipeline({"Board.Deploy":{"next":["Board.Begin"]},
                                       "Prep.Move":{"next":["Live.Yield"]},
                                       "Board.Begin":{"recognition":"DirectHit"}})
    hit, text = native.Frame.hit, native.Frame.text
    def scene(frame,name,**kw):
        if name == "Scene.BoardVisible": return True
        return hit(frame,name,**kw)
    def ocr(frame,name,**kw):
        if name == "Screen.DeployCollapsed":
            return "0" if events else text(frame,"Screen.DeployExpanded",**kw)
        return text(frame,name,**kw)
    bench = hand.bench_matches
    def slot(reader,image,index):
        assert index == 8
        if events:
            return dict(screenSlot=8,status="empty")
        return next(r for r in bench(reader,image,view="shopExpanded") if r["screenSlot"] == index)
    def tile(*args):
        return p["id"] if events and accept else "empty"
    center=deploy.tile_point(app.board_calibration(p["stage"]),9,9)
    with (patch.object(native.Frame,"hit",scene),patch.object(native.Frame,"text",ocr),
          patch.object(guard,"_tile",tile),patch.object(desktop_bench,"source_slot",slot),
          patch.object(deploy.DeployRecognition,"facing_anchor",return_value=center),
          patch.object(deploy,"facing_outline_center",return_value=center)):
        # Keep the actual R7 mode label. A request for a different multiplayer
        # mode in the same round must be rejected before picking up a card.
        wrong_mode = "mode_multi_abyss" if p["modeId"] != "mode_multi_abyss" else "mode_multi_normal"
        with patch.object(guard, "_mode", return_value=wrong_mode):
            try:
                app.io_move()
            except RuntimeError as err:
                assert "未核实本局多人模式" in str(err) and not events, (err,events)
                assert not app.row["moveProof"]["guarded"]
            else:
                raise AssertionError("cross-mode deployment accepted")
        app.state.dirty_areas=saved
        # After input the identical round number cannot authorize an older HUD.
        def rewound(frame,name,**kw):
            if name == "Screen.PrepSeconds":
                return "55" if events else "54"
            return ocr(frame,name,**kw)
        accept=True
        with patch.object(native.Frame,"text",rewound):
            try:
                app.io_move()
            except RuntimeError as err:
                assert "过期或回退" in str(err) and app.row["moveProof"]["gesture"], err
                assert sum(a[0]=="TouchDown" for a in events)==2
                assert app.track.deployed_chess_count()==7 and app.track.hand[8].uid==17
                assert set(app.state.dirty_areas)>={"hand","board"}
            else:
                raise AssertionError("rewound countdown accepted")
        events.clear()
        app.state.dirty_areas=saved
        # Negative replay. Even an increased count AND an empty hand cannot
        # prove the requested tile was occupied. No second deployment.
        accept=False
        try:
            app.io_move()
        except RuntimeError as err:
            print("missing after tile",err,flush=True)
            assert "已发送手势" in str(err)
            assert app.row["moveProof"]["gesture"] and "observedAfterCount" not in app.row["moveProof"]
            assert app.track.deployed_chess_count()==7 and app.track.hand[8].uid==17
            assert set(app.state.dirty_areas)>={"hand","board"}
            assert sum(a[0]=="TouchDown" for a in events)==2
            assert app.log.call_args.args[0]["decision"]=="deployment unverified"
        else:
            raise AssertionError("missing target accepted")
        # Reset the test fixture to the recovered pre-move snapshot.
        app.state.dirty_areas=saved
        events.clear()
        accept=True
        # Maa logs truncate times to milliseconds. Isolate the fixture reset
        # from both the previous negative run and Motion.Send.
        sleep(.025)
        rows=[dict(round=7,decision="prep start",t=time())]
        app.log.side_effect=lambda row: rows.append(dict(row,t=time()))
        sleep(.025)
        start = perf_counter()
        try:
            assert live_bridge.dispatch(app,"Prep.Move",app.facts)=="Live.Yield"
        finally:
            print(app.row.get("moveProof"),events[:4],flush=True)
    elapsed=round(1000*(perf_counter()-start))
    proof=app.row["moveProof"]
    assert proof["gesture"] and proof["guarded"] and proof["observedAfterCount"]==8
    assert proof["sourceCheck"]=="native" and "sourceReview" not in proof
    assert proof["observedRound"]==proof["afterRound"]==7 and proof["targetId"]==p["id"]
    assert proof["beforeModeId"]==proof["afterModeId"]==proof["modeId"]==p["modeId"]
    assert 0 < proof["afterHudSec"] <= proof["beforeHudSec"] <= 105
    assert app.track.hand[8] is None and app.track.board["9,9"].uid==17 and app.track.deployed_chess_count()==8
    receipt=app.log.call_args.args[0]["result"]
    assert receipt["submitted"] and receipt["handSlot"]==8 and receipt["facingSwipes"]==1
    assert ctrl.taps==0 and len(events)>=5
    assert events[0][0]=="TouchDown" and list(events[0][2:4])==[937,609]
    assert list(events[2][2:4])==list(deploy.tile_point(app.board_calibration(p["stage"]),9,9))
    assert app.tasker.screen_recognizers.desktop_move is None
    app.io_board_observation()
    app.state._deadline=perf_counter()+12
    app.io_decide()
    print("next",app.command,flush=True)
    assert app.command=={"name":"ready"} and app.model_state["self"]["deployCount"]==8
    # The archived R7 HUD can exercise the real ready click. There is no
    # genuine R7 after-frame. A different round must fail, even in battle.
    taps=[]
    after=decode_frame(ROOT/".runtime/trial10/joint034-r3end.png")
    def ready(kind,*args):
        if kind=="TouchDown":
            taps.append(list(args[1:3]))
            ctrl.image=after
        return len(taps)<=1
    ctrl.playback=ready
    app.catalog_dir=APP/".runtime/ark-full/ArkHarness/data"
    try:
        app.flow("ready-battle",expected_round=7)
    except RuntimeError as err:
        print("ready",taps,err,flush=True)
        assert "就绪后回合不一致" in str(err)
    else:
        raise AssertionError("wrong round accepted as ready")
    try:
        app.flow("ready-battle",expected_round=7)
    except RuntimeError as err:
        assert "不重复" in str(err)
    else:
        raise AssertionError("repeat ready")
    assert len(taps)==1 and taps[0][0]>1100 and 80<=taps[0][1]<=145
    zone=datetime.now().astimezone().tzinfo
    flags, counts=move_audit(rows,logs,os.getpid(),zone,"adb",require_hud=True,require_source=True)
    if flags:
        print("audit failure",flags,[(round(at-rows[0]["t"],4),v["name"]) for at,v in
              _native(logs,os.getpid(),zone) if at>=rows[0]["t"]-.005],rows[-1]["t"]-rows[0]["t"])
    assert not flags and counts=={7:1}
    result=dict(offline=True,deviceInputs=0,archivedFoldedR4=actual[0],detailsR6=actual[1],wrongRoundInputs=0,
                wrongModeInputs=0,rewoundAfterHudRejected=True,
                staticPanelCloseAttempts=1,matchedNativeMoves=counts[7],nextCommand=app.command,
                missingTargetRejected=True,readyClicks=taps,wrongReadyRoundRejected=3,repeatedReadyClicks=0,
                model=model,proof=proof,controllerEvents=events,receipt=receipt,elapsedMs=elapsed,
                synthetic=["selectionFailure","inventoryExceptHand","foldedView","targetTile",
                           "directionPicker","afterCount","afterBench","afterTarget"],
                verifiedLive=False,verifiedReady=False)
    path=Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment046"))/"move"
    path.mkdir(exist_ok=True,parents=True)
    target=path/("source.json" if APP==ROOT else "bundle.json")
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(target)


class GuardTests(unittest.TestCase):
    def test_ordinary_hand_request_requires_a_fresh_matching_inventory(self):
        piece=NS(kind="chess",uid=17,id="black-key")
        track=NS(_loc_by_uid=lambda _:dict(area="hand",idx=1,piece=piece),
                 board={},deployed_chess_count=lambda:7)
        state=NS(round=7,clock_round=7,prep_round=7,stage_id="m",pending_action=None,
                 end_round=None,dirty_areas=[],reconnecting=False)
        own=dict(hand=[None,dict(uid=17,id=piece.id)],board=[],deployCount=7,deployCap=8,
                 deployField="normal",deployTiles={"9,9":"rangedOnly"})
        app=NS(track=track,state=state,gd=NS(boss_round=14,hidden_round=15),
               command=dict(name="move",uid=17,to=dict(area="board",row=9,col=9),dir="RIGHT"),
               facts=dict(command="move"),model_state=dict(self=own,match=dict(round=7,stageId="m")))
        mode = "mode_multi_funny"
        state.mode_id = mode
        app.reader, app.req = NS(mode_id_hint=mode), dict(modeId=mode)
        app.gd.mode_id = mode
        app.model_state["config"] = dict(modeId=mode)
        self.assertEqual(guard._request(app)["sourceIndex"],1)
        for target, key in ((app.req,"modeId"),(app.model_state["config"],"modeId"),
                            (vars(app.reader),"mode_id_hint"),(vars(app.gd),"mode_id"),
                            (vars(state),"mode_id")):
            with patch.dict(target,{key:"mode_multi_hard"}),self.assertRaises(RuntimeError):
                guard._request(app)
        for key,value in (("hand",[None,None]),("hand",[None,dict(uid=16,id=piece.id)]),
                          ("board",[dict(row=9,col=9)]),("deployCap",7),("deployCount",6),
                          ("deployField","bossRight"),("deployTiles",{})):
            with patch.dict(own,{key:value}),self.assertRaises(RuntimeError):
                guard._request(app)
        for key,value in (("clock_round",6),("prep_round",6),("dirty_areas",["hand"]),
                          ("reconnecting",True),("end_round",7),("pending_action",{"round":7})):
            with patch.object(state,key,value),self.assertRaises(RuntimeError):
                guard._request(app)
        with patch.object(state,"round",14):
            self.assertIsNone(guard._request(app))
        with patch.dict(track.board,{"9,9":piece}):
            self.assertIsNone(guard._request(app))

    def test_late_goal_or_hand_change_cannot_move_a_different_card(self):
        app=NS(board_calibration=lambda _:dict(stageId="m"),
               reader=NS(slots={"hand":{"centersByView":{"normal":[[100,600]]}}}))
        deploy=NS(tile_point=lambda *args:(900,414),facing_override=lambda d:dict(dir=d))
        proof=dict(stage="m",sourceIndex=0,row=9,col=9,dir="RIGHT")
        options={"Board.PickHand":dict(target=[100,600]),"Board.MoveToTile":dict(target=[900,414]),
                 "Board.ChooseFacing":dict(dir="RIGHT",next=[]),"Board.PlacementWithoutSwipe":dict(enabled=False)}
        guard._geometry(app,proof,options,deploy)
        for node,change in (("PickHand",dict(target=[101,600])),("MoveToTile",dict(target=[910,414])),
                            ("ChooseFacing",dict(dir="LEFT")),("PlacementWithoutSwipe",dict(enabled=True))):
            with patch.dict(options["Board."+node],change),self.assertRaises(RuntimeError):
                guard._geometry(app,proof,options,deploy)

    def test_device_windows_do_not_hide_slower_moves_or_charge_withdrawals(self):
        from desktop_resolution import JointClock
        for pc,cost,boss,swap in ((True,17.2,30.2,16.2),(False,16.5,29.5,15.5)):
            view=dict(self=dict(hand=[None,dict(kind="chess",uid=17)],board=[]))
            move=dict(name="move",uid=17,to=dict(area="board",row=9,col=9))
            def cold(cmd,leader=False):
                return JointClock(pc=pc).reserve(cmd,30,rnd=14 if leader else 7,boss=leader,view=view)
            self.assertEqual(cold(move),cost)
            self.assertEqual(cold(move,True),boss)
            self.assertEqual(cold(dict(move,to=dict(area="hand",idx=1))),15.5)
            clock=JointClock(pc=pc)
            clock.reserve(move,42,rnd=7,boss=False,view=view)
            self.assertEqual(clock.reserve(move,35,rnd=7,boss=False,view=view),19)
            view["self"]["board"]=[dict(row=9,col=9)]
            self.assertEqual(cold(move),swap)

    def test_recheck_local_and_visible_time(self):
        app=NS(row={"reserveSec":15.5},prep_deadline=lambda:perf_counter()+22)
        assert 15.5 < guard._time(app,dict(count=7),perf_counter(),17) <= 17
        for sec in (15,14):
            with self.assertRaises(RuntimeError):
                guard._time(app,dict(count=7),perf_counter(),sec)
        app.prep_deadline=lambda:perf_counter()+12
        with self.assertRaises(RuntimeError):
            guard._time(app,dict(count=7),perf_counter(),20)

    def test_exact_gesture(self):
        def node(name,kind):
            return NS(name="Board."+name,completed=True,action=NS(action=kind,success=True),recognition=1)
        steps=[node("PickHand","TouchDown"),node("LiftHand","TouchMove"),node("MoveToTile","TouchMove"),
               node("ReleaseTarget","TouchUp"),node("ChooseFacing","Swipe")]
        def good(nodes,rnd=7,pc=False):
            job=NS(nodes=nodes,finished=lambda name:True)
            return guard._gesture(job,dict(round=7,guarded=True),pc,lambda rec:[dict(dragRound=rnd)])
        self.assertTrue(good(steps))
        self.assertTrue(good([steps[0],node("NudgeHand","TouchMove"),*steps[1:]],pc=True))
        self.assertFalse(good(steps,6))
        self.assertFalse(good(steps,pc=True))
        self.assertFalse(good(steps+steps[-1:]))
        self.assertFalse(good(steps[:-2]+[steps[-1],steps[-2]]))
        steps[1].action.success=False
        self.assertFalse(good(steps))


if __name__=="__main__":
    if "--frames" in sys.argv:
        from test_desktop_shop_step import replay
        replay(frames)
    else:
        unittest.main()
