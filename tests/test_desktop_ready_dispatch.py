"""Offline checks of final Ready authorization and native PC forwarding."""
from contextlib import ExitStack, nullcontext
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(APP/"tools"))
import desktop_ready_dispatch as gate


class HudGapTests(unittest.TestCase):
    def test_relative_clock_rate_is_not_a_fixed_drop_limit(self):
        from desktop_ready import consistent_hud
        for seconds, ms in (([18,18],150),([19,18],250),([20,18],150),
                            ([20,17],1000),([83,20],62578)):
            self.assertTrue(consistent_hud(seconds,ms))
        for seconds, ms in (([18,18],2001),([19,18],3001),([20,17],999),
                            ([20,83],62578),([83,20],180),([32,8],250)):
            self.assertFalse(consistent_hud(seconds,ms))

    def test_missing_or_impossible_interval_cannot_support_a_new_receipt(self):
        from desktop_joint_audit import _ready_identity
        mode="mode_multi_abyss"
        proof=dict(modeId=mode, hudSeconds=[19,19], clickBudgetMs=18700)
        self.assertTrue(_ready_identity(proof,mode))
        self.assertFalse(_ready_identity(proof,mode,require_gap=True))
        for gap in (None, True, "200", 200., 0, -1, 301, 2001):
            self.assertFalse(_ready_identity(dict(proof,hudGapMs=gap),mode,require_gap=True))
        self.assertTrue(_ready_identity(dict(proof,hudGapMs=300),mode,require_gap=True))
        for pair in ([True,1],[18,True],[19.,19],[215,3],[216,215],[],[19],None,"19"):
            self.assertFalse(_ready_identity(dict(proof,hudGapMs=200,hudSeconds=pair),mode))


class ReadyNoticeTests(unittest.TestCase):
    """Optional native input successes cannot add a click or contradict a receipt."""

    def records(self, name=gate.CLICK):
        start = dict(name=name, action_id=7, task_id=21, reco_id=13,
                     parent=dict(kind="node", id=15))
        action = dict(name=name, action_id=7, action="Click", success=True,
                      detail=dict(point=[1192,121] if name==gate.CLICK else [960,483]))
        done = dict(name=name, action_id=7, completed=True, node_id=15, reco_id=13)
        return [("start", start), ("run", action),
                ("echo", dict(start, reason="completed", action_details=action)), ("done", done)]

    def check(self, records, *, strict=True, rotated=False):
        from datetime import datetime, timezone
        import desktop_joint_audit as audit
        import gzip
        stamp = "2026-12-23 00:01:00.100"
        t = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).timestamp()
        markers = dict(start="[msg=Node.Action.Starting] [details=",
                       run="[TaskBase::run_action] [result=",
                       echo="[msg=Node.Action.Succeeded] [details=",
                       done="[PipelineTask::run_next] PipelineTask node done [result=")
        main, backup = [], []
        for kind,data in records:
            suffix = " [task_id_=21]" if kind=="done" else ""
            line = f"[{stamp}][INF][Px42]{markers[kind]}{json.dumps(data)}]{suffix}\n"
            (backup if rotated and kind in ("start","run","echo") else main).append(line.encode())
        errors = set()
        with TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"maafw.log").write_bytes(b"".join(main))
            if backup:
                (p/"maafw.1.log.gz").write_bytes(gzip.compress(b"".join(backup)))
            audit.native_events(p,42,timezone.utc,"adb",errors,window=(t-1,t+1),
                                ready=([],{},{},"adb"),check_ready_status=True,strict_ready_echo=strict)
        return errors

    def test_optional_notification_and_rotation(self):
        for name in (gate.CLICK,gate.CONFIRM):
            records = self.records(name)
            self.assertFalse(self.check(records))
            self.assertFalse(self.check(records,rotated=True))
            self.assertFalse(self.check(records[:2]+records[3:]))

    def test_owner_source_and_nested_result_are_type_sensitive(self):
        records = self.records()
        echo = records[2][1]
        for change in (dict(task_id=22),dict(reco_id=13.0),dict(parent=dict(kind="node",id=44)),
                       dict(name="other"),dict(action_id=8),dict(reason="unknown"),
                       dict(action_details=None),dict(action_details=dict(echo["action_details"],success=1)),
                       dict(action_details=dict(echo["action_details"],detail=dict(point=[0,0])))):
            with self.subTest(change=change):
                altered = records.copy()
                altered[2] = "echo", dict(echo,**change)
                self.assertIn("readySequence",self.check(altered))
                self.assertFalse(self.check(altered,strict=False))

    def test_echo_preserves_optional_task_context_when_present_on_start(self):
        for parent in (None, dict(kind="node", id=35)):
            records = self.records()
            start, echo = records[0][1], records[2][1]
            fields = dict(context_id=1, parent_task_id=0 if parent is None else 17, task_parent=parent)
            echo.update(fields)
            self.assertFalse(self.check(records))
            start.update(fields)
            self.assertFalse(self.check(records, rotated=True))
            for key, other in (("context_id", True), ("parent_task_id", 23),
                               ("task_parent", dict(kind="task", id=35))):
                with self.subTest(key=key, parent=parent):
                    original = echo.pop(key)
                    self.assertIn("readySequence", self.check(records))
                    echo[key] = other
                    self.assertIn("readySequence", self.check(records))
                    self.assertFalse(self.check(records, strict=False))
                    echo[key] = original

    def test_shared_millisecond_cannot_hide_out_of_order_or_extra_success(self):
        start,run,echo,done = self.records(gate.CONFIRM)
        for events in ([start,run,echo,echo,done],[start,echo,run,done],
                       [start,run,done,echo],[echo],[start,echo,done],[start,run,echo]):
            self.assertIn("readySequence",self.check(events))
            self.assertFalse(self.check(events,strict=False))


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.now, self.end = 100., 104.
        self.context = Mock()
        self.dispatch = gate.Dispatch(lambda:self.end, lambda:self.now, True)
        self.once = self.approve(gate.ONCE,1)

    def approve(self,name,index,*,gap=0,**changes):
        self.dispatch.arm(name,7)
        data = dict(name=name,task_id=9,parent_task_id=7,action_id=index,reco_id=index+100)
        self.dispatch.on_event(self.context,gate._RECO,data)
        self.now += gap
        if not self.dispatch.error:
            self.dispatch.on_event(self.context,gate._ACTION,dict(data,**changes))
        return NS(name=name,completed=True,action=NS(action_id=index),recognition=NS(reco_id=index+100))

    def test_queue_crosses_reserve(self):
        self.now += .99
        self.approve(gate.CLICK,2,gap=.02)
        self.assertIn("超时",str(self.dispatch.error))
        self.context.tasker.post_stop.assert_called_once()
        self.assertFalse(self.dispatch.records)

    def test_prompt_must_recheck_its_own_reserve(self):
        self.now += .3
        self.approve(gate.CLICK,2)
        self.now = 100.99
        self.approve(gate.CONFIRM,3,gap=.015)
        self.assertIn("超时",str(self.dispatch.error))
        self.assertEqual(len(self.dispatch.records),1)

    def test_deadline_rechecked_after_stop_guard(self):
        def delayed():
            self.now += .02
            return self.end
        self.now = 100.99
        self.dispatch.check = delayed
        self.approve(gate.CLICK,2)
        self.assertIsNotNone(self.dispatch.error)
        self.context.override_pipeline.assert_called_once_with(
            {gate.CLICK:dict(action="DoNothing", next=[], pre_delay=0, post_delay=0)})
        self.context.tasker.post_stop.assert_not_called()

    def test_callback_cannot_repeat_or_switch_tasks(self):
        with self.assertRaises(RuntimeError):
            self.dispatch.arm(gate.CLICK,8)
        for field,value in (("task_id",7),("parent_task_id",9),("action_id",True),("reco_id",101)):
            with self.subTest(field=field):
                self.setUp()
                self.approve(gate.CLICK,2,**{field:value})
                self.assertIsNotNone(self.dispatch.error)
                self.assertFalse(self.dispatch.records)

    def test_pc_release_tracks_forwarding_not_check_count(self):
        for kind, args in (("touch", (0,500,300,1)), ("key", (67,))):
            with self.subTest(kind=kind):
                ctl=Mock(held=False)
                down,up=getattr(ctl,kind+"_down"),getattr(ctl,kind+"_up")
                dispatch=NS(error=None,relay="armed",records=[],presses=0,
                            before_press=Mock(side_effect=[RuntimeError("early"),None,RuntimeError("repeat")]))
                with gate.window_checks(ctl,dispatch):
                    press,release=getattr(ctl,kind+"_down"),getattr(ctl,kind+"_up")
                    self.assertFalse(press(*args))
                    self.assertFalse(release(args[0]))
                    up.assert_not_called()
                    dispatch.error=None
                    press(*args)
                    self.assertFalse(press(*args))
                    release(args[0])
                    self.assertFalse(release(args[0]))
                down.assert_called_once_with(*args)
                up.assert_called_once_with(args[0])

    def test_1000ms_and_2s_limits_apply_at_action(self):
        self.end = 160.
        self.now += .99
        self.approve(gate.CLICK,2,gap=.01)
        self.assertIn("超时",str(self.dispatch.error))
        self.setUp()
        self.end = 160.
        self.approve(gate.CLICK,2)
        self.now += 1.99
        self.approve(gate.CONFIRM,3,gap=.02)
        self.assertIn("过期",str(self.dispatch.error))

    def test_delayed_valid_press_and_prompt_are_bound_to_completed_inputs(self):
        self.now += .2
        click = self.approve(gate.CLICK,2,gap=.125)
        self.now += .25
        confirm = self.approve(gate.CONFIRM,3,gap=.125)
        receipt = {"confirmedPrompt":True}
        job = NS(nodes=[self.once,click,confirm])
        self.dispatch.finish(job,receipt)
        self.assertEqual([r["waitMs"] for r in receipt["inputChecks"]],[125,125])
        self.assertEqual(receipt["inputChecks"][1]["taskId"],9)
        confirm.action.action_id = 88
        with self.assertRaises(RuntimeError):
            self.dispatch.finish(job,receipt)

    def test_drain_is_bounded_and_never_joins_a_running_callback(self):
        job = Mock(done=False)
        session = NS(desktop_pending_stop=job)
        with patch.object(gate.time,"monotonic",side_effect=[1.,3.]), self.assertRaises(RuntimeError):
            gate.drain(session)
        job.wait.assert_not_called()
        job.done = True
        job.wait.return_value.succeeded = True
        gate.drain(session)
        self.assertIsNone(session.desktop_pending_stop)
        job.wait.assert_called_once()

    def test_live_session_requires_the_sink(self):
        with self.assertRaises(RuntimeError):
            with gate.watch(NS(screen_recognizers=NS(desktop_dispatch_required=True)), Mock(), Mock()):
                self.fail("missing native sink")

    def prompt(self, number, *, task=7, delay=.3, hits=(True,True), action_ok=True,
               boss=None, rnd=3, terminal_task=7, gap=.5, repeat=False, confirm_ok=True,
               terminal_round=None, swap=False, poll=False):
        """Two HUDs, a prompt and a boundary. Simulate notifications, never an input."""
        import desktop_ready as ready
        import desktop_recovery as recovery
        self.now=100.
        nodes=[]
        self.prompt_hits=Mock(side_effect=hits)
        self.modes=[]
        def analyze(_,argv):
            value = number if argv.image=="prompt" else rnd
            return NS(detail=dict(readyRound=value)) if value is not None else None
        nav=NS(expected_round=rnd,analyze=analyze,boss_timing=boss)
        def frame(_,image):
            def hit(name):
                if name=="Battle.ReadyPrompt":
                    return self.prompt_hits()
                return image=="terminal" and name==("Battle.LeaderActive" if boss else "Battle.InProgress")
            visible = terminal_round if boss else rnd
            return NS(label=image,hit=hit,text=lambda name,**kw:visible if name=="Round.Number" else image)
        ctx=NS(get_node_data=lambda _:dict(next=[],repeat=1,pre_delay=0,
               action=dict(type="Click",param=dict(target=gate.ONCE,target_offset=[0]*4))))
        mode="mode_multi_abyss" if rnd==15 else "mode_multi_funny"
        session=NS(resource=ctx,desktop_expected_ready=rnd,desktop_ready_mode=mode,
                   desktop_ready_deadline=121.,_recognizers={"ArkNavigation":NS(active=nav)})
        self.session=session
        self.events=gate.Dispatch(lambda:session.desktop_ready_deadline, lambda:self.now, False)
        def run(_,entry,options):
            self.assertEqual(options[gate.CONFIRM]["all_of"],["Battle.ReadyPrompt","Battle.RememberRound"])
            def see(kind,image,tid=7):
                return nav.analyze(ctx,NS(custom_recognition_param=json.dumps(kind),image=image,
                                          task_detail=NS(task_id=tid,nodes=nodes)))
            for i,(name,image) in enumerate(((gate.ONCE,18),(gate.CLICK,17),(gate.CONFIRM,"prompt")),1):
                self.now += delay if i==3 else .1
                if i<3:
                    see("preparation",image)
                result=see("rememberRound",image,task if i==3 else 7)
                if not result:
                    self.assertTrue(see(recovery._READY_ABORT,image))
                    return None
                event=dict(name=name,task_id=7,action_id=i,reco_id=100+i)
                for phase in (gate._RECO,gate._ACTION):
                    self.events.on_event(ctx,phase,event)
                self.assertIsNone(self.events.error)
                nodes.append(NS(name=name,completed=True,recognition=NS(reco_id=100+i,detail=getattr(result,"detail",{})),
                                action=NS(action_id=i,action="Click" if i>1 else "DoNothing",name=name,
                                          success=action_ok if i==2 else confirm_ok if i==3 else True)))
            if repeat:
                self.assertIsNone(see("rememberRound","prompt"))
                self.assertTrue(see(recovery._READY_ABORT,"prompt"))
                return None
            if swap=="id":
                boss.data["bossId"]="different"
            elif swap:
                nav.boss_timing=NS(data=dict(boss.data),timer=boss.timer)
            if poll:
                self.now+=.5
                self.assertIsNone(see(ready.PROOF,"terminal",terminal_task))
            self.now+=gap
            if not see(ready.PROOF,"terminal",terminal_task):
                # No second click while polling a passive terminal.
                self.now+=6
                self.assertTrue(see(recovery._READY_ABORT,"terminal"))
                return None
            nodes.append(NS(name=ready.TERMINAL,completed=True))
            return NS(nodes=nodes,finished=lambda name:name==ready.TERMINAL)
        flow=NS(Frame=frame,integer=lambda x,*_:int(x) if x is not None else None,
                recognition_data=lambda r:[r.detail],run_task=run)
        recovery._install_ready(flow,lambda:None)
        with (patch.object(recovery,"perf_counter",lambda:self.now),
              patch.object(recovery,"_joint_mode",lambda hud,_:self.modes.append(hud.label)),
              patch.object(gate,"watch",return_value=nullcontext(self.events))):
            try:
                flow.run_task(NS(screen_recognizers=session),"Battle.ReadyBattle")
            finally:
                self.assertIs(nav.analyze,analyze)
        return session.desktop_ready_proof

    def test_visible_wrong_round_skips_only_remaining_prompt_reads(self):
        for kwargs,reason in (({},"Ready round changed"),({"task":8},"任务已变化"),({"delay":2.1},"确认框")):
            with self.subTest(kwargs=kwargs):
                with self.assertRaisesRegex(RuntimeError,reason):
                    self.prompt(4,**kwargs)
                self.prompt_hits.assert_not_called()
                self.assertEqual(self.modes,[18,17])
                self.assertEqual(len(self.events.records),1)
                self.assertIsNone(self.events.pending)

    def test_same_round_and_obscured_prompts_keep_both_hud_readings(self):
        for number,calls in ((3,1),(None,2)):
            with self.subTest(visible=number is not None):
                proof=self.prompt(number)
                self.assertEqual(proof["hudSeconds"],[18,17])
                self.assertTrue(proof["confirmedPrompt"])
                self.assertEqual([x["actionId"] for x in proof["inputChecks"]],[2,3])
                self.assertEqual(self.modes,[18,17,"prompt","terminal"])
                self.assertEqual(self.prompt_hits.call_count,calls)

    def test_dim_confirmation_cannot_reuse_prompt_or_failed_click(self):
        for kw,n in ((dict(hits=(True,False)),2),(dict(action_ok=False),1)):
            with self.subTest(kw=kw):
                with self.assertRaisesRegex(RuntimeError,"Ready round changed"):
                    self.prompt(None,**kw)
                self.assertEqual(self.prompt_hits.call_count,n)
                self.assertEqual(len(self.events.records),1)

    def test_leader_after_hidden_round_prompt_uses_last_authorized_input(self):
        for rnd in (14,15):
            for prompt in (rnd,None):
                for gap in (.55,2.5):
                    with self.subTest(rnd=rnd,visible=prompt,gap=gap):
                        mode="mode_multi_abyss" if rnd==15 else "mode_multi_funny"
                        boss=NS(data=dict(round=rnd,bossId="leader",modeId=mode),
                                timer=Mock(return_value=119))
                        proof=self.prompt(prompt,rnd=rnd,boss=boss,gap=gap)
                        self.assertEqual(proof["round"],rnd)
                        self.assertEqual(proof["roundSource"],"leaderTransition")
                        self.assertEqual(proof["leaderSeconds"],119)
                        self.assertEqual(proof["transitionMs"],round(gap*1000))
                        self.assertEqual(proof["hudSeconds"],[18,17])
                        self.assertTrue(proof["confirmedPrompt"])
                        self.assertEqual([x["actionId"] for x in proof["inputChecks"]],[2,3])
                        self.assertEqual(boss.timer.call_count,1)

    def test_hidden_prompt_cannot_extend_leader_window_or_change_identity(self):
        for changes,opts in (({},dict(gap=2.501)),({},dict(gap=0)),({},dict(terminal_task=8)),
                             ({},dict(terminal_round=13)),({},dict(swap=True)),({},dict(swap="id")),
                             ({},dict(terminal_task=7.0)),
                             (dict(round=15),{}),(dict(bossId=None),{}),(dict(endedAt=12),{}),
                             (dict(modeId="mode_multi_abyss"),{})):
            with self.subTest(changes=changes,opts=opts):
                data=dict(round=14,bossId="leader",modeId="mode_multi_funny")
                data.update(changes)
                boss=NS(data=data,timer=Mock(return_value=119))
                with self.assertRaises(RuntimeError):
                    self.prompt(None,rnd=14,boss=boss,**opts)
                self.assertEqual(len(self.events.records),2)
                self.assertFalse(getattr(self.session,"desktop_ready_proof",None))
                boss.timer.assert_not_called()
        for gap in (2.,2.001):
            boss=NS(data=dict(round=14,bossId="leader",modeId="mode_multi_funny"),
                    timer=Mock(side_effect=[None,118]))
            if gap==2.:
                proof=self.prompt(None,rnd=14,boss=boss,gap=gap,poll=True)
                self.assertEqual(proof["transitionMs"],2500)
            else:
                with self.assertRaises(RuntimeError):
                    self.prompt(None,rnd=14,boss=boss,gap=gap,poll=True)
                self.assertEqual(boss.timer.call_count,1)
            self.assertEqual(len(self.events.records),2)

    def test_leader_cannot_substitute_for_confirmation_or_authorize_replay(self):
        for opts,timer,count in ((dict(repeat=True),119,2),(dict(confirm_ok=False),119,2),
                                 (dict(action_ok=False),119,1),(dict(delay=2.1),119,1),
                                 ({},0,2),({},None,2),({},181,2)):
            with self.subTest(opts=opts,timer=timer):
                boss=NS(data=dict(round=14,bossId="leader",modeId="mode_multi_funny"),
                        timer=Mock(return_value=timer))
                with self.assertRaises(RuntimeError):
                    self.prompt(None,rnd=14,boss=boss,**opts)
                self.assertEqual(len(self.events.records),count)
                self.assertFalse(getattr(self.session,"desktop_ready_proof",None))


class NativeReadyStatusTests(unittest.TestCase):
    """Synthetic ready endpoints from two distinct tasks and rotated files."""

    def line(self, body, *, seconds=4, pid=42):
        return f"[2026-12-21 12:30:{seconds:02d}.123][INF][Px{pid}]{body}\n".encode()

    def node(self, task):
        detail=dict(name="Battle.ReadySubmitted",action_id=task+50,reco_id=task+60)
        start=dict(detail,task_id=task,parent=dict(kind="node",id=task+70))
        done=dict(detail,node_id=task+70,completed=True)
        action=dict(detail,action="DoNothing",success=True)
        return [self.line("[msg=Node.Action.Starting] [details="+json.dumps(start)+"]"),
                self.line("[TaskBase::run_action] [result="+json.dumps(action)+"]"),
                self.line("PipelineTask node done [result="+json.dumps(done)+f"] [task_id_={task}]")]

    def terminal(self, channel="end", *, task=7, pid=42, seconds=4, **fields):
        data=dict(entry="Battle.ReadyBattle",task_id=task,reason="completed",status=3000)
        data.update(fields)
        prefix="task end: [cb_detail=" if channel=="end" else f"[msg=Tasker.Task.{channel}] [details="
        return self.line(prefix+json.dumps(data)+"]",seconds=seconds,pid=pid)

    def statuses(self, endpoints, *, check=True, split=False, node=None):
        from datetime import datetime, timezone
        import gzip
        import desktop_joint_audit as audit
        ready=([],{},{},'adb')
        errors=set()
        t=datetime(2026,12,21,12,30,tzinfo=timezone.utc).timestamp()
        before=b"".join(self.node(7) if node is None else node)
        after=b"".join(endpoints+self.node(8))
        with TemporaryDirectory() as root:
            folder=Path(root)
            if split:
                (folder/"maafw.prev.log.gz").write_bytes(gzip.compress(before))
                before=b""
            (folder/"maafw.log").write_bytes(before+after)
            audit.native_events(folder,42,timezone.utc,"adb",errors,ready=ready,
                                window=(t+1,t+6),check_ready_origin=True,check_ready_status=check)
        # Even a failed task cannot erase the original action history.
        self.assertEqual(len(ready[0]),2)
        self.assertIn(58,ready[2])
        return errors,57 in ready[2]

    def test_085_retains_nested_and_distinct_terminal_channels(self):
        end,success=self.terminal(),self.terminal("Succeeded")
        for split in (False,True):
            for lines in ([],[end],[success],[end,success],
                          [self.terminal(task=90,status=4000),self.terminal(pid=47,status=4000),
                           self.terminal(entry="Battle.WaitBattle",status=4000),
                           self.terminal("Failed",seconds=7)]):
                self.assertEqual(self.statuses(lines,split=split),(set(),True))

    def test_085_failure_cannot_be_overwritten_by_success(self):
        for bad in (self.terminal(status=4000),self.terminal(reason="failed"),self.terminal("Failed"),
                    self.terminal("Succeeded",status=4000),self.terminal(seconds=3),
                    self.terminal(status=3000.0)):
            for split in (False,True):
                records=[bad,self.terminal("Succeeded")]
                self.assertEqual(self.statuses(records,split=split,check=False),(set(),True))
                self.assertEqual(self.statuses(records,split=split),({"readySequence"},False))
        self.assertEqual(self.statuses([self.terminal("Succeeded"),self.terminal()]),
                         ({"readySequence"},False))

    def test_085_repeated_json_keys_do_not_rewrite_ready(self):
        for pos,key,old in ((0,b'"task_id": 7',b'"task_id": 90'),
                            (1,b'"success": true',b'"success": false'),
                            (2,b'"completed": true',b'"completed": false')):
            node=self.node(7)
            self.assertIn(key,node[pos])
            node[pos]=node[pos].replace(key,old+b", "+key)
            self.assertEqual(self.statuses([],node=node,check=False),(set(),True))
            self.assertEqual(self.statuses([],node=node,split=True),({"readySequence"},False))
        end=self.terminal().replace(b'"status": 3000',b'"status": 4000, "status": 3000')
        self.assertEqual(self.statuses([end]),({"readySequence"},False))


def native():
    """Real SDK and WindowInput with an inert inner transport, no Win32 controller."""
    sys.path.insert(0,str(KIT))
    os.environ["PATH"] = str(KIT/"runtime")+os.pathsep+os.environ["PATH"]
    os.chdir(KIT)
    import numpy as np
    from harness.screen.device import win32
    from maa.resource import Resource
    from maa.tasker import Tasker
    from maa.define import LoggingLevelEnum

    class Inner:
        succeeded, uuid = True, "offline"
        def __init__(self):
            self.events = []
        def wait(self):
            return self
        def post_connection(self):
            return self
        def post_screencap(self):
            return self
        def get(self):
            return np.zeros((720,1280,3),dtype=np.uint8)
        def post_inactive(self):
            return self
        def record(self, edge, *args):
            self.events.append([edge,*args])
            if fault == "after" and edge == ("key_down" if target == gate.CLICK else "touch_down"):
                state.stopped = True
            return self
        def post_key_down(self,*args):
            return self.record("key_down",*args)
        def post_key_up(self,*args):
            return self.record("key_up",*args)
        def post_touch_down(self,*args):
            return self.record("touch_down",*args)
        def post_touch_up(self,*args):
            return self.record("touch_up",*args)

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    original = gate.Dispatch.on_event
    def script(dispatch, ctx, phase, details):
        name = details.get("name")
        if phase == gate._RECO and name in (gate.ONCE,gate.CLICK,gate.CONFIRM):
            dispatch.arm(name,details["task_id"])
        original(dispatch,ctx,phase,details)
        if phase == gate._ACTION and name == target:
            if fault == "queued":
                state.now += .02
            if fault in ("stop","focus"):
                state.stopped = True

    def check():
        if state.stopped:
            raise RuntimeError(fault)
        return 103.01

    with ExitStack() as stack:
        stack.enter_context(patch.object(win32,"park_pointer",return_value=False))
        stack.enter_context(patch.object(win32,"normalize_frame",side_effect=lambda a:a))
        stack.enter_context(patch.object(gate.Dispatch,"on_event",script))
        base = Path(stack.enter_context(TemporaryDirectory()))
        (base/"pipeline").mkdir()
        nodes = {gate.ONCE:dict(action="DoNothing",next=[gate.CLICK]),
                 gate.CLICK:dict(action="LongPressKey",key=67,duration=100,next=[gate.CONFIRM]),
                 gate.CONFIRM:dict(action="Click",target=[960,483,1,1],next=[])}
        for node in nodes.values():
            node.update(recognition="DirectHit",pre_delay=0,post_delay=0,repeat=1)
        (base/"pipeline/test.json").write_text(json.dumps(nodes),"utf8")
        resource = Resource()
        assert resource.post_bundle(base).wait().succeeded
        for target in (gate.CLICK,gate.CONFIRM):
            for fault in ("ok","stop","focus","queued","after"):
                inner = Inner()
                outer = win32.window_input(inner,None,"seize")
                assert outer.set_screenshot_use_raw_size(True) and outer.post_connection().wait().succeeded
                port = Tasker()
                assert port.bind(resource,outer)
                session = port.screen_recognizers = NS(desktop_pc_controller=outer,desktop_dispatch_required=True)
                state = NS(now=100.,stopped=False)
                rejected = False
                options = {gate.CLICK:dict(next=[])} if target==gate.CLICK else {}
                try:
                    with gate.watch(port,check,lambda:state.now):
                        port.post_task(gate.ONCE,options).wait()
                except RuntimeError:
                    rejected = True
                gate.drain(session)
                refused = fault in ("queued","stop","focus")
                assert refused == rejected, (target,fault,inner.events)
                sent = int(target==gate.CONFIRM)+int(not refused)
                inputs = [e[0] for e in inner.events]
                assert inputs == ["key_down","key_up","touch_down","touch_up"][:2*sent], inputs
                assert not outer.held and "key_down" not in vars(outer) and "touch_up" not in vars(outer)
                print(json.dumps(dict(target=target,case=fault,refused=rejected,inner=inputs,deviceInputs=0)),flush=True)


if __name__=="__main__":
    if "--native" in sys.argv:
        native()
    else:
        unittest.main()
