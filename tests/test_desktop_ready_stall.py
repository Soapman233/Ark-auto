"""Bound joint Ready navigation on held, stopped and wrong-round screens."""
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_recovery as recovery


class NavigationTests(unittest.TestCase):
    @staticmethod
    def native(name):
        if name in recovery._READY_PANELS:
            return dict(recognition=dict(type="And",param=dict(all_of=["x","y"], box_index=1)),
                        action=dict(type="Click"), repeat=1, pre_delay=0, next=[], on_error=[])
        return dict(next=[dict(name="Fixture",jump_back=True,anchor=False)])

    def test_keep_existing_targets_and_remove_stale_facing(self):
        session = NS(resource=NS(get_node_data=self.native),pending_facing=object())
        click = dict(timeout=5500,action="LongPressKey",next=["Battle.ReadySubmitted"])
        options = {"Battle.ClickReady":click,"Battle.ReadyOnce":dict(timeout=300)}
        recovery._ready_navigation(session,options)
        self.assertIsNone(session.pending_facing)
        self.assertEqual(options["Scene.ResumeFacing"],dict(enabled=False))
        for name in recovery._READY_PANELS:
            self.assertEqual(options[name]["max_hit"],1)
            self.assertEqual(options[name]["all_of"][:-1],["x","y"])
            self.assertEqual(options[name]["all_of"][-1]["custom_recognition_param"],
                             {recovery._READY_CLOSE:name})
            self.assertFalse({"action","target","box_index"} & set(options[name]))
        self.assertEqual(options["Battle.ReadyOnce"]["timeout"],300)
        self.assertEqual(options["Scene.Navigate"]["next"][:-1],self.native("Scene.Navigate")["next"])
        self.assertEqual(click["next"],["Battle.ReadySubmitted"])
        self.assertEqual(options["Battle.ClickReady"]["next"],click["next"]+[recovery._READY_ABORT])
        self.assertEqual(options["Battle.ClickReady"]["action"],"LongPressKey")
        self.assertEqual(options[recovery._READY_ABORT]["action"],"DoNothing")

    def test_unknown_or_chained_panel_action_disabled(self):
        target="Scene.CloseBond"
        for edit in (dict(repeat=2),dict(inverse=True),dict(pre_delay=50),
                     dict(next=["Unknown"]),dict(on_error=["Retry"]),dict(action=dict(type="Swipe")),
                     dict(recognition=dict(type="DirectHit"))):
            def fetch(name):
                result=self.native(name)
                if name==target:
                    result.update(edit)
                return result
            options={}
            recovery._ready_navigation(NS(resource=NS(get_node_data=fetch)),options)
            self.assertEqual(options[target],dict(enabled=False))

    def close(self,rnd=10,seconds=43,block=None,guard=None,deadline=200,waiting=False):
        signals={"Round.Number":rnd,"Screen.PrepSeconds":seconds}
        frame=NS(text=lambda name,**kw:signals[name],hit=lambda name:name==block,
                 rows=lambda *a,**kw:[NS(text="标准模拟",score=.99)])
        flow=NS(Frame=lambda ctx,img:frame,integer=lambda x,*args:x)
        return recovery._close_ready_panel(flow,None,NS(image=1),10,guard or Mock(),deadline,
                                           mode="mode_multi_funny",waiting=waiting)

    def test_current_wave_only_can_hide_the_clock(self):
        for signal in ("Battle.InProgress","Battle.LeaderActive","Battle.MultiReadyWaiting"):
            args=dict(block=signal,seconds=None,waiting=True,deadline=None)
            self.assertIsNone(self.close(**args))
            with self.assertRaises(RuntimeError):
                self.close(**args,rnd=11)
        with self.assertRaises(RuntimeError):
            self.close(waiting=True,seconds=None,deadline=None)

    def test_wait_preserves_boss_timing_settlement_and_unreadable_draft(self):
        def wait(started,kind,rnd,owner=None):
            result=NS(detail={"snapshot":{"round":rnd}}) if kind!="bossTiming" else None
            original=Mock(return_value=result)
            nav=NS(started_round=started,analyze=original)
            session=NS(resource=NS(get_node_data=self.native),
                       desktop_wait_owner=NS(state=NS(round=started if owner is None else owner)),
                       _recognizers={"ArkNavigation":NS(active=nav)})
            def run(tasker,entry,options):
                self.assertEqual(options[entry]["timeout"],180000)
                self.assertEqual(options[entry]["next"][-1],recovery._READY_ABORT)
                self.assertNotIn("Battle.ClickReady",options)
                arg=NS(custom_recognition_param=json.dumps(kind))
                return nav.analyze(None,arg)
            flow=NS(run_task=run)
            recovery._install_ready(flow,Mock())
            try:
                self.assertIs(flow.run_task(NS(screen_recognizers=session),"Battle.WaitBattle",
                                            {"Battle.WaitBattle":dict(timeout=180000)}),result)
                original.assert_called_once()
            finally:
                self.assertIs(nav.analyze,original)
        later=dict(screens=["preparation"],battleRound=["later"])
        draft=dict(screens=["bountySelection"],battleRound=["later","unreadable"])
        wait(14,later,15)
        wait(15,"bossTiming",None)
        wait(15,"snapshot",15)
        wait(15,"snapshot",None)
        wait(11,draft,None)
        with self.assertRaisesRegex(RuntimeError,"不连续"):
            wait(15,later,16)
        with self.assertRaisesRegex(RuntimeError,"不连续"):
            wait(6,draft,10)
        with self.assertRaisesRegex(RuntimeError,"不一致"):
            wait(6,later,7,owner=5)

    @patch.object(recovery,"perf_counter",return_value=100)
    def test_hud_can_shorten_never_extend_and_guards_both_sides(self,_now):
        guard=Mock()
        self.assertEqual(self.close(guard=guard),143)
        self.assertEqual(guard.call_count,2)
        self.assertEqual(self.close(deadline=115),115)
        self.assertEqual(self.close(deadline=None),143)
        with self.assertRaisesRegex(RuntimeError,"stop"):
            self.close(guard=Mock(side_effect=[None,RuntimeError("stop")]))

    @patch.object(recovery,"perf_counter",return_value=100)
    def test_ambiguous_hud_or_unrelated_screen_cannot_close(self,_now):
        for args in (dict(rnd=9),dict(rnd=None),dict(seconds=True),dict(seconds=None),
                     dict(seconds=5),dict(seconds=216),dict(seconds=0),dict(block="Recovery.Notice"),
                     dict(block="Battle.ReadyPrompt"),dict(block="Board.FacingCancelIcon")):
            with self.subTest(args=args),self.assertRaises(RuntimeError):
                self.close(**args)

    def test_clock_expiry_and_guard_failure_do_not_grant_late_permission(self):
        with patch.object(recovery,"perf_counter",return_value=100):
            for deadline in (True,"8",103,float("nan"),float("inf")):
                with self.assertRaises(RuntimeError):
                    recovery._ready_window(deadline,3)
        with patch.object(recovery,"perf_counter",side_effect=[100,100,100.4,100.4]):
            with self.assertRaises(RuntimeError):
                self.close(deadline=105.3)
        with patch.object(recovery,"perf_counter",side_effect=[100,100,101.1]):
            with self.assertRaises(RuntimeError):
                self.close(seconds=6)

    def test_no_panel_actions_during_unsent_deployment_handoff(self):
        nav=NS(expected_round=1,analyze=Mock())
        session=NS(resource=NS(get_node_data=self.native),desktop_expected_ready=1,
                   desktop_unsent_ready={"round":1},_recognizers={"ArkNavigation":NS(active=nav)})
        original=nav.analyze
        def run(tasker,entry,override):
            gate=override["Scene.CloseOperator"]["all_of"][-1]
            arg=NS(custom_recognition_param=json.dumps(gate["custom_recognition_param"]))
            self.assertIsNone(nav.analyze(None,arg))
            abort=NS(custom_recognition_param=json.dumps(recovery._READY_ABORT))
            self.assertTrue(nav.analyze(None,abort))
        flow=NS(run_task=run)
        recovery._install_ready(flow,Mock())
        with patch.object(recovery,"_close_ready_panel") as check:
            with self.assertRaisesRegex(RuntimeError,"遮挡"):
                flow.run_task(NS(screen_recognizers=session),"Battle.ReadyBattle")
            check.assert_not_called()
        self.assertIs(nav.analyze,original)

    def test_refuse_second_close_even_if_framework_reenters_recognizer(self):
        nav=NS(expected_round=10,analyze=Mock())
        session=NS(resource=NS(get_node_data=self.native),desktop_expected_ready=10,
                   _recognizers={"ArkNavigation":NS(active=nav)})
        original=nav.analyze
        def run(tasker,entry,override):
            gate=override["Scene.CloseOperator"]["all_of"][-1]
            arg=NS(custom_recognition_param=json.dumps(gate["custom_recognition_param"]))
            self.assertTrue(nav.analyze(None,arg))
            self.assertIsNone(nav.analyze(None,arg))
            abort=NS(custom_recognition_param=json.dumps(recovery._READY_ABORT))
            self.assertTrue(nav.analyze(None,abort))
        flow=NS(run_task=run)
        recovery._install_ready(flow,Mock())
        with patch.object(recovery,"_close_ready_panel",return_value=None) as check:
            with self.assertRaisesRegex(RuntimeError,"重复"):
                flow.run_task(NS(screen_recognizers=session),"Battle.ReadyBattle")
            check.assert_called_once()
        self.assertIs(nav.analyze,original)


def replay():
    sys.path.insert(0,str(KIT))
    os.environ["PATH"] = str(KIT/"runtime")+os.pathsep+os.environ["PATH"]
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen import flow, live_bridge
    from harness.screen.native import OfflineController
    from harness.screen.session import SessionRecognizers
    from harness.core.execution import SceneBoundary
    from desktop_probe import decode_frame
    from desktop_worker import DesktopLive

    frames = {n:decode_frame(ROOT/".runtime/trial10"/("joint034-"+n+".png"))
              for n in ("f","clear","10end","r3end","mid3","game5","r9late")}

    class Recorder(OfflineController):
        release = "r3end"
        def click(self, x, y, *args):
            self.taps.append([x,y])
            # The unchanged baseline controller is intentionally released
            # after the third repeated input so a faulty run always terminates.
            if len(self.taps) >= 3:
                self.image = frames[self.release]
            elif self.after:
                self.image = frames[self.after.pop(0)]
            return True

        def touch_down(self, contact, x, y, *args):
            return self.click(x,y)

        def touch_up(self,*args):
            return True

    class Parent:
        def flow(self, action, **kw):
            return flow.execute(kw.pop("screen_tasks",None) or self.tasker,
                                {"buttons":{}}, action, None, None, 3000, **kw)

    class Worker(DesktopLive, Parent):
        pass

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    ctrl = Recorder(frames["f"])
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    port = Tasker()
    assert port.bind(resource,ctrl)
    session = port.screen_recognizers = SessionRecognizers(resource)
    ctrl.taps, ctrl.after = [], []
    rows = {}
    # Keep this reference unwrapped to show why a per-node cap is needed.
    try:
        flow.execute(port,{"buttons":{}},"ready-battle",None,None,3000,expected_round=10)
    except (SceneBoundary,RuntimeError):
        pass
    assert ctrl.taps == [[1030,70]]*3,ctrl.taps
    rows["nativeCappedByTest"] = dict(taps=ctrl.taps)
    print("baseline",ctrl.taps,flush=True)

    def guard():
        if ctrl.stop and ctrl.taps:
            raise RuntimeError("stop after close")

    recovery._install_ready(flow,guard)
    def attempt(key, first, rnd, *after, stop=False, left=40):
        ctrl.image, ctrl.after, ctrl.taps, ctrl.stop = frames[first], list(after), [], stop
        live = Worker()
        live.a, live.guard, live.state, live.tasker = NS(multi=True),NS(check=guard),NS(game=0,round=rnd,mode_id="mode_multi_funny"),port
        live.clock = object()
        start=perf_counter()
        live.prep_deadline = lambda:start+left
        if key == "ready":
            # An earlier orientation gesture must not reenter the Ready task.
            session.pending_facing = object()
        result = dict(first=first, suppliedAfter=list(after),expected=rnd,budgetSec=left,taps=ctrl.taps)
        try:
            result["receipt"] = live.flow("ready-battle",expected_round=rnd)
        except (RuntimeError, SceneBoundary) as exc:
            result["error"] = str(exc)
        assert session.desktop_ready_deadline is None
        assert session.pending_facing is None
        result["elapsedMs"] = round(1000*(perf_counter()-start))
        print(key,result,flush=True)
        rows[key] = result
        taps = list(ctrl.taps)
        ctrl.stop=False
        try:
            live.flow("ready-battle",expected_round=rnd)
        except RuntimeError as exc:
            assert "不重复" in str(exc)
        else:
            raise AssertionError("repeated ready")
        assert ctrl.taps == taps and session.desktop_expected_ready is None and session.desktop_ready_proof is None

    attempt("held","f",10)
    attempt("wrong","f",9)
    attempt("short","f",10,left=4.5)
    attempt("expired","mid3",3,left=2.5)
    attempt("stop","f",10,"clear","10end",stop=True)
    attempt("changed","f",10,"mid3","r3end")
    attempt("closed","f",10,"clear","10end")
    attempt("ready","mid3",3,"r3end")
    assert rows["held"]["taps"] == [[1030,70]]
    for k in ("wrong","short","expired"):
        assert not rows[k]["taps"] and "error" in rows[k]
    for k in ("held","stop","changed"):
        assert rows[k]["taps"]==[[1030,70]] and "error" in rows[k]
    for k in ("closed","ready"):
        row=rows[k]
        assert len(row["taps"])==(2 if k=="closed" else 1)
        assert row["receipt"]["readyProof"]["round"]==row["expected"]
        assert row["receipt"]["readyProof"]["clicks"]==1
        x,y=row["taps"][-1]
        assert 1100<x<1270 and 80<=y<=145
    # The actual step dispatch binds the live for the duration of an
    # uninterrupted wait or a recovery. A synthetic route selects that wait.
    from harness.core.execution import SaleNotSent
    from harness.screen.board.layout import LayoutUnverified
    recovery._install(live_bridge,guard,LayoutUnverified,SaleNotSent)
    assert resource.override_pipeline({
        "Live.Step":dict(next=["Test.Wait"]),
        "Test.Wait":dict(action="Custom",custom_action="ArkLive",custom_action_param=["wait"],
                         pre_delay=0,post_delay=0,next=["Live.Yield"])})
    ctrl.release="clear"
    from harness.catalog import load, NEWSIM_CATALOG
    wait_gd=load(NEWSIM_CATALOG).for_mode("mode_multi_funny")
    def wait_case(key,first,rnd=6,after=(),joint=True,stop=False):
        ctrl.image, ctrl.after, ctrl.taps, ctrl.stop = frames[first], list(after), [], stop
        live=NS(tasker=port,a=NS(multi=joint),state=NS(round=rnd,mode_id="mode_multi_funny"),gd=wait_gd,
                req=dict(mode="joint" if joint else "solo"),clock=object() if joint else None)
        row=rows[key]=dict(first=first,suppliedAfter=list(after),expected=rnd,joint=joint,taps=ctrl.taps)
        def wait():
            row["receipt"]=flow.wait_battle_result(port,{},rnd,4000,None)
        live.io_wait=wait
        start=perf_counter()
        try:
            assert live_bridge.dispatch(live,"Live.Step",{})=="Live.Yield"
        except (RuntimeError,SceneBoundary) as exc:
            row["error"]=str(exc)
        row["elapsedMs"]=round(1000*(perf_counter()-start))
        assert getattr(session,"desktop_wait_owner",None) is None
        print(key,row,flush=True)
    wait_case("soloNativeCappedByTest","game5",joint=False)
    wait_case("heldWait","game5")
    wait_case("wrongWaitPanel","f")
    wait_case("skippedRound","game5",after=["clear"])
    wait_case("closeNext","f",rnd=9,after=["clear"])
    wait_case("next","clear",rnd=9)
    wait_case("stopWait","game5",stop=True)
    assert rows["soloNativeCappedByTest"]["taps"]==[[1030,70]]*3
    assert rows["heldWait"]["taps"]==[[1030,70]] and "error" in rows["heldWait"]
    assert rows["wrongWaitPanel"]["taps"]==[] and "error" in rows["wrongWaitPanel"]
    assert rows["skippedRound"]["taps"]==[[1030,70]] and "不连续" in rows["skippedRound"]["error"]
    assert rows["stopWait"]["taps"]==[[1030,70]] and "stop after" in rows["stopWait"]["error"]
    assert rows["closeNext"]["taps"]==[[1030,70]] and rows["next"]["taps"]==[]
    for k in ("closeNext","next"):
        assert rows[k]["receipt"]["after"]["round"]==10
    # PC resource compatibility only. Do not use emulated HUD pixels to
    # claim actual recognition of PC panels or a delivered keyboard event.
    pc={}
    for overlay,action in (("resource_pc","LongPress"),("resource_pc_keys","LongPressKey")):
        assert resource.post_bundle(KIT/overlay).wait().succeeded
        options={}
        recovery._ready_navigation(session,options)
        assert all(options[k].get("max_hit")==1 for k in recovery._READY_PANELS)
        assert resource.get_node_data("Battle.ClickReady")["action"]["type"]==action
        assert "action" not in options["Battle.ClickReady"]
        pc[overlay]=dict(retainedReadyAction=action,protectedPanels=len(recovery._READY_PANELS))
    out=Path(os.environ.get("ARK_REPLAY_OUTPUT",ROOT/"runs/desktop/assessment047"))/"stall"
    out.mkdir(exist_ok=True,parents=True)
    (out/("source.json" if APP==ROOT else "bundle.json")).write_text(json.dumps(dict(
        offline=True,deviceInputs=0,scriptedTransitions=True,cases=rows,pcResourceChecks=pc),
        ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    replay() if "--frames" in sys.argv else unittest.main()
