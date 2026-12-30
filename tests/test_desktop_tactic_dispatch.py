"""Offline dispatch tests for joint tactics. No device or native SDK required."""
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import os
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP/"tools"), str(ROOT/"tests")]
from desktop_draft import _origin, _tactic_status, clear_tactic_progress, PICK, CONFIRM, READ
from desktop_ready_dispatch import _RECO, _ACTION, window_checks
from desktop_tactic_clock import Window
from desktop_tactic_dispatch import TacticDispatch, TacticReceipts
import test_desktop_tactic_clock as clock


class TacticInputs(unittest.TestCase):
    def setUp(self):
        self.live = live = NS(a=NS(multi=True), guard=Mock(pc=False), _prep_timer=((0,9),0.),
                       state=NS(game=0, mode_id="mode", stage_id="map", band_id="band", round=8,
                                reconnecting=False, clock_round=9, _deadline=10.,
                                pending_action=dict(action="tactic", round=8)),
                       _tactic_attempt=(0,9), facts=dict(screen="tacticSelection"), row=dict(commandId="t"),
                       command=dict(name="card", slot=5), offer=dict(id="core", soldOut=False))
        self.win = w = Window()
        w.check(READ, 5, 0., .125)
        self.now = 1.875
        expected = dict(game=0, round=9, origin=_origin(live), slot=5, id="core")
        check = NS(live=live, expected=expected, window=w, rejected=None)
        self.d = TacticDispatch(check, lambda:self.now, False)
        self.ctx = Mock()
        self.ctx.override_pipeline.return_value = True
        self.arm(PICK)

    def arm(self, name):
        idx = int(name == CONFIRM)
        self.now = 1.875 + idx
        self.win.check(name, 4-idx, self.now-.25, self.now)
        self.d.arm(name, 7, (965,434,48,27))
        self.event = dict(name=name, task_id=7, reco_id=20+idx, action_id=40+idx)

    def fire(self, *phases):
        for phase in phases:
            self.d.on_event(self.ctx, phase, self.event)

    def test_report_distinguishes_requested_operations_and_preparation(self):
        self.live.report = report = NS(doc={"mode": "joint"})
        self.d.check.dispatch = self.d
        for stage in ("checking", "pick", "confirm", "submitted"):
            if stage == "pick":
                self.fire(_RECO, _ACTION)
            if stage == "confirm":
                self.arm(CONFIRM)
                self.fire(_RECO, _ACTION)
            _tactic_status(self.live, self.d.check, submitted=stage == "submitted")
            self.assertEqual(report.doc["tacticProgress"],
                             dict(commandId="t", slot=5, round=9, stage=stage))
            row = dict(round=9, screen="preparation")
            result = dict(slot=5, sourceCommandId="t", cardId="core")
            for diff in (dict(cardId="other"), dict(slot=5.0), dict(sourceCommandId="new"), dict(slot=4)):
                clear_tactic_progress(report, row, result | diff)
                self.assertIn("tacticProgress", report.doc)
            for diff in (dict(round=9.0), dict(round=8), dict(screen="tacticSelection")):
                clear_tactic_progress(report, row | diff, result)
                self.assertIn("tacticProgress", report.doc)
            clear_tactic_progress(report, row, result)
            self.assertEqual("tacticProgress" in report.doc, stage != "submitted")

    def test_report_does_not_reassign_a_request_or_mask_incomplete_dispatch(self):
        self.live.report = report = NS(doc={"mode": "solo"})
        self.d.check.dispatch = self.d
        self.fire(_RECO, _ACTION)
        _tactic_status(self.live, self.d.check)
        self.assertNotIn("tacticProgress", report.doc)
        report.doc["mode"] = "joint"
        self.live.row["commandId"] = "new"
        _tactic_status(self.live, self.d.check)
        self.live.row["commandId"] = "t"
        for field in ("card", "slot", "records", "command", "attempt"):
            with patch.object(self.d, field, None):
                _tactic_status(self.live, self.d.check)
        _tactic_status(self.live, NS())
        self.assertNotIn("tacticProgress", report.doc)

    def test_target_clock_is_distinct_from_pending_previous_round(self):
        # Live still owns round 8 until receipt 9 is committed. The clock
        # belongs to 9. A valid earlier anchor may predate the card read.
        for name in (PICK, CONFIRM):
            for delta in (-.001, 0., .001):
                with self.subTest(name=name,delta=delta):
                    self.setUp()
                    if name==CONFIRM:
                        self.fire(_RECO,_ACTION)
                        self.arm(CONFIRM)
                    self.live.state._deadline=self.now+3+delta
                    self.fire(_RECO,_ACTION)
                    self.assertEqual(len(self.d.records),int(name==CONFIRM)+int(delta>0))
                    self.assertEqual(self.d.error is None,delta>0)
                    self.assertEqual(self.ctx.override_pipeline.called,delta<=0)

    def test_prep_deadline_rechecked_after_guard_and_before_pc_press(self):
        self.live.state._deadline=self.now+3.0625
        self.fire(_RECO)
        self.live.guard.check.side_effect=lambda:setattr(self,"now",self.now+.0625)
        self.fire(_ACTION)
        self.assertFalse(self.d.records)
        self.ctx.tasker.post_stop.assert_called_once()
        self.ctx.tasker.post_stop.return_value.wait.assert_not_called()
        self.setUp()
        ctl=Mock(held=False)
        down,up=ctl.touch_down,ctl.touch_up
        self.live.state._deadline=self.now+3.0625
        with window_checks(ctl,self.d):
            self.fire(_RECO,_ACTION)
            self.now+=.0625
            self.assertFalse(ctl.touch_down(0,966,440,1))
            self.assertFalse(ctl.touch_up(0))
        down.assert_not_called()
        up.assert_not_called()
        self.assertEqual(self.d.presses,0)

    def test_prep_anchor_identity_and_transaction_cannot_be_replaced(self):
        for change in (lambda:setattr(self.live.state,"clock_round",8),
                       lambda:setattr(self.live,"_prep_timer",((0,9),.1)),
                       lambda:setattr(self.live.state,"_deadline",10.1),
                       lambda:setattr(self.live.state,"_deadline",float("nan")),
                       lambda:setattr(self.live.state,"_deadline",None),
                       lambda:setattr(self.live.state,"pending_action",dict(action="tactic",round=8)),
                       lambda:self.live.state.pending_action.update(action="bounty"),
                       lambda:self.live.state.pending_action.update(round=9),
                       lambda:setattr(self.win,"first",.1),
                       lambda:setattr(self.d.check,"window",deepcopy(self.win))):
            self.setUp()
            self.fire(_RECO,_ACTION)
            self.arm(CONFIRM)
            change()
            self.fire(_RECO,_ACTION)
            self.assertEqual(len(self.d.records),1)
            self.assertIsNotNone(self.d.error)
            self.ctx.override_pipeline.assert_called_once()

    def test_failed_pick_is_terminal_and_cannot_be_replayed(self):
        for event,fields in (("Node.Action.Failed",{}),
                             ("Node.Action.Failed",dict(name=CONFIRM)),
                             ("Node.Action.Failed",dict(name="Scene.Navigate")),
                             ("Node.Action.Succeeded",dict(action_details=dict(success=False))),
                             ("Tasker.Task.Failed",dict(entry="Desktop.TacticSubmit")),
                             ("Tasker.Task.Succeeded",dict(entry="Desktop.TacticSubmit",status=4000))):
            self.setUp()
            self.fire(_RECO,_ACTION)
            self.d.on_event(self.ctx,event,{**self.event,**fields})
            self.fire("Node.Action.Succeeded")
            self.assertIsNotNone(self.d.check.rejected)
            with self.assertRaises(RuntimeError):
                self.arm(CONFIRM)
            with self.assertRaises(RuntimeError):
                self.d.arm(PICK,7,(965,434,48,27))
            self.assertEqual(len(self.d.records),1)
            self.ctx.tasker.post_stop.assert_not_called()

    def test_pick_failure_arrives_after_confirm_armed(self):
        for recognized in (True,False):
            self.setUp()
            self.fire(_RECO,_ACTION)
            first=self.event
            self.arm(CONFIRM)
            if recognized:self.fire(_RECO)
            self.d.on_event(self.ctx,"Node.Action.Failed",first)
            if not recognized:self.fire(_RECO)
            self.fire(_ACTION)
            self.assertEqual(len(self.d.records),1)
            self.assertIsNotNone(self.d.error)
            self.assertEqual(self.ctx.tasker.post_stop.called,recognized)
            self.assertEqual(self.ctx.override_pipeline.called,not recognized)
            self.ctx.tasker.post_stop.return_value.wait.assert_not_called()

    def test_unrelated_native_failure_does_not_veto_confirm(self):
        self.fire(_RECO,_ACTION)
        for fields in (dict(task_id=8),dict(action_id=41)):
            self.d.on_event(self.ctx,"Node.Action.Failed",{**self.event,**fields})
        self.d.on_event(self.ctx,"Tasker.Task.Failed",dict(task_id=7,entry="Desktop.TacticWait"))
        self.arm(CONFIRM)
        self.fire(_RECO,_ACTION)
        self.assertIsNone(self.d.error)
        self.assertEqual(len(self.d.records),2)

    def test_pc_confirm_requires_our_own_pick_press(self):
        for delivered in (True,False):
            self.setUp()
            self.live.guard.pc=True
            self.win=Window()
            self.win.check(READ,5,0.,.125)
            self.d.check.window=self.win
            self.d=TacticDispatch(self.d.check,lambda:self.now,False)
            self.arm(PICK)
            self.fire(_RECO,_ACTION)
            if delivered:
                self.d.before_press("touch",(0,966,440,1))
                self.arm(CONFIRM)
                self.fire(_RECO,_ACTION)
                self.d.before_press("touch",(0,966,440,1))
                self.assertEqual(self.d.presses,2)
            else:
                with self.assertRaises(RuntimeError):
                    self.arm(CONFIRM)
                self.assertEqual(len(self.d.records),1)

    def test_125ms_delay_vetoes_pick_before_copy(self):
        self.now += .125
        self.fire(_RECO)
        self.assertIn("余时不足", str(self.d.error))
        self.assertEqual(self.ctx.override_pipeline.call_args.args[0][PICK]["action"], "DoNothing")
        self.ctx.tasker.post_stop.assert_not_called()

    def test_125ms_delay_vetoes_confirm_before_copy(self):
        self.fire(_RECO, _ACTION)
        self.assertEqual(self.d.records[0]["remainingMs"], 3125)
        self.arm(CONFIRM)
        self.now += .125
        self.fire(_RECO)
        self.assertEqual(len(self.d.records), 1)
        self.assertEqual(self.ctx.override_pipeline.call_args.args[0][CONFIRM]["action"], "DoNothing")

    def test_changed_identity_or_guard_veto(self):
        for change in (lambda: setattr(self.live.state,"game",2), lambda: self.live.command.update(slot=0),
                       lambda: self.live.row.update(commandId="next"), lambda: self.live.offer.update(soldOut=True),
                       lambda: self.event.update(task_id=8), lambda: setattr(self.win,"deadline",6),
                       lambda: setattr(self.live.guard.check,"side_effect",RuntimeError("停止"))):
            self.setUp()
            change()
            self.fire(_RECO, _ACTION)
            self.assertIsNotNone(self.d.error)
            self.assertFalse(self.d.records)
            self.ctx.override_pipeline.assert_called_once()

    def test_late_action_stops_without_waiting(self):
        self.fire(_RECO)
        self.now += .125
        self.fire(_ACTION)
        self.ctx.tasker.post_stop.assert_called_once()
        self.ctx.tasker.post_stop.return_value.wait.assert_not_called()
        self.assertFalse(self.d.records)

    def test_pc_refuses_wrong_box_or_late_touch_and_paired_up(self):
        for delay, x in ((0, 1013), (.125, 966)):
            self.setUp()
            ctl = Mock(held=False)
            down, up = ctl.touch_down, ctl.touch_up
            with window_checks(ctl, self.d):
                self.fire(_RECO, _ACTION)
                self.now += delay
                self.assertFalse(ctl.touch_down(0, x, 435, 1))
                self.assertFalse(ctl.touch_up(0))
            down.assert_not_called()
            up.assert_not_called()

    def test_pc_releases_forwarded_touch_and_records_wait(self):
        ctl = Mock(held=False)
        up = ctl.touch_up
        with window_checks(ctl, self.d):
            self.fire(_RECO, _ACTION)
            self.now += .0625
            ctl.touch_down(0,966,440,1)
            self.now += 1
            ctl.touch_up(0)
        up.assert_called_once_with(0)
        self.assertEqual(self.d.records[0]["remainingMs"],3062)

    def test_independent_native_identity_and_time_evidence(self):
        rows, nodes = clock.fixture()
        def accepts(rows, nodes):
            return clock.audit._tactic_chain(rows,nodes,clock.support.MULTI,"band_bonus",{"map"},
                                            require_dispatch=True)
        self.assertFalse(accepts(rows,nodes))
        proof = rows[1]["result"]["tacticTiming"]
        proof["inputChecks"] = []
        for i, (_, ev) in enumerate(nodes[2:],1):
            ev.update(task_id=777, reco_id=800+i)
            proof["inputChecks"].append(dict(taskId=777, recognitionId=800+i, actionId=ev["action_id"],
                                             remainingMs=proof["checks"][i]["leftMs"]-5, waitMs=5))
        self.assertTrue(accepts(rows,nodes))
        for bad in (dict(taskId=778),dict(recognitionId=801),dict(actionId=905),
                    dict(remainingMs=2000),dict(waitMs=True),dict(waitMs=55)):
            broken = deepcopy(rows)
            broken[1]["result"]["tacticTiming"]["inputChecks"][1].update(bad)
            self.assertFalse(accepts(broken,nodes))


class NativeTacticReceipts(unittest.TestCase):
    """The raw records are synthetic. Use the production parser in memory."""

    def setUp(self):
        self.rows, nodes = clock.fixture()
        self.proof = self.rows[1]["result"]["tacticTiming"]
        self.proof["inputChecks"] = []
        self.lines = []
        def emit(at, body):
            stamp = datetime.fromtimestamp(at,timezone.utc).isoformat(" ",timespec="milliseconds")
            self.lines.append(f"[{stamp}][INF][Px42]{body}\n".encode())

        def dump(v):
            return json.dumps(v,separators=(",",":"))

        for i,(at,event) in enumerate(nodes):
            task, rid, nid = 700, 51000+i, 52000+i
            aid, name = event["action_id"], event["name"]
            if i>=2:
                detail = dict(task_id=task,reco_id=rid,name=name,context_id=27,parent_task_id=0)
                reco = dict(detail,parent=dict(kind="list",id=3),
                            reco_details=dict(name=name,reco_id=rid,box=event["box"]))
                start = dict(detail,action_id=aid,parent=dict(kind="node",id=nid))
                emit(at-.001,"[msg="+_RECO+"] [details="+dump(reco)+"]")
                emit(at-.001,"[msg="+_ACTION+"] [details="+dump(start)+"]")
                self.proof["inputChecks"].append(dict(taskId=task,actionId=aid,recognitionId=rid,
                      remainingMs=self.proof["checks"][i-1]["leftMs"]-5,waitMs=5))
            emit(at,"[TaskBase::run_action] [i=0] [data.repeat=1] [result="+dump(event)+"]")
            if i>=2:
                done = dict(name=name,action_id=aid,reco_id=rid,node_id=nid,completed=True)
                emit(at+.01,"PipelineTask node done [result="+dump(done)+f"] [task_id_={task}]")

    def accepts(self, lines, *, strict=True, rotate=False, reject_failed_task=False, ordered=False):
        # Query the newer segment first to exercise rotation, not glob ordering.
        segments = (lines[5:],lines[:5]) if rotate else (lines,)
        files = {Path(f"maafw-{i}.log"):b"".join(v) for i,v in enumerate(segments)}
        folder = NS(glob=lambda mask:list(files) if mask.endswith(".log") else [])
        errors, events = set(), []
        bounds = {} if ordered else None
        with patch.object(clock.audit,"open",lambda path,mode:BytesIO(files[path]),create=True):
            clock.audit.native_events(folder,42,timezone.utc,"adb",errors,tactics=events,
                                      check_tactic_origin=True,check_tactic_receipts=strict,
                                      window=(self.rows[0]["t"],self.rows[-1]["t"]),
                                      reject_failed_task=reject_failed_task,ordered_tactics=ordered,
                                      tactic_bounds=bounds)
        return not errors and clock.audit._tactic_chain(self.rows,events,clock.support.MULTI,
                           "band_bonus",{"map"},require_dispatch=True,bounds=bounds,ordered=ordered)

    def terminal(self, tag="end", *, pid=42, offset=.85, task=700, **fields):
        stamp = datetime.fromtimestamp(self.rows[1]["t"]-1+offset,timezone.utc)
        body = dict(task_id=task,reason="completed")
        if tag.startswith("Node."):
            body.update(name=CONFIRM,action_id=903,reco_id=51003,action_details=dict(success=True))
        else:
            body.update(entry="Desktop.TacticSubmit",status=3000)
        body.update(fields)
        data = json.dumps(body,separators=(",",":"))
        suffix = "task end: [cb_detail=" if tag=="end" else f"[msg={tag}] [details="
        return f"[{stamp.isoformat(' ',timespec='milliseconds')}][INF][Px{pid}]{suffix}{data}]\n".encode()

    def success(self, i, offset, **changes):
        action=json.loads(self.lines[i].split(b"[result=",1)[1].rstrip()[:-1])
        start=json.loads(self.lines[i-1].split(b"[details=",1)[1].rstrip()[:-1])
        start.pop("task_id")
        return self.terminal("Node.Action.Succeeded",offset=offset,
                             **{**start,"action_details":action,**changes})

    def test_085_terminal_types_are_optional_distinct_and_ordered(self):
        end,success=self.terminal(),self.terminal("Tasker.Task.Succeeded")
        pick,confirm=self.success(4,.25),self.success(8,.75)
        valid=self.lines[:5]+[pick]+self.lines[5:9]+[confirm]+self.lines[9:]
        for rotate in (False,True):
            for tail in ([],[end],[success],[end,success]):
                self.assertTrue(self.accepts(valid+tail,ordered=True,rotate=rotate))
            self.assertTrue(self.accepts(self.lines,ordered=True,rotate=rotate))
            for corrupted in (valid+[success,end],valid+[end,end],valid+[success,success],
                              valid+[end,self.terminal("Tasker.Task.Succeeded",offset=.82)],
                              valid+[self.terminal(offset=.74)],valid+[self.terminal(offset=2.)],
                              valid+[self.terminal("Tasker.Task.Succeeded",offset=2.)],
                              self.lines[:5]+[pick,pick]+self.lines[5:],
                              self.lines[:9]+[confirm,confirm]+self.lines[9:],
                              self.lines[:8]+[confirm]+self.lines[8:],
                              self.lines[:9]+[self.success(8,.749)]+self.lines[9:],
                              self.lines[:9]+[self.success(8,.761)]+self.lines[9:],
                              self.lines+[self.success(8,.76)]):
                self.assertFalse(self.accepts(corrupted,ordered=True,rotate=rotate))

    def test_085_terminal_payload_matches_native_action(self):
        for change in (dict(reco_id=51002),dict(context_id=28),dict(parent_task_id=701),
                       dict(parent=dict(kind="node",id=52002)),dict(reason="failed"),
                       dict(action_details=dict(success=True,action="DoNothing")),
                       dict(action_details=dict(success=1)),
                       dict(action_details=dict(success=True,action_id=902)),
                       dict(action_details=dict(success=True,name=PICK)),
                       dict(action_details=dict(success=True,box=[952,617,7,7])),
                       dict(action_details=dict(success=True,detail=dict(point=[100,101])))):
            with self.subTest(change=change):
                lines=self.lines[:9]+[self.success(8,.751,**change)]+self.lines[9:]
                self.assertFalse(self.accepts(lines,ordered=True))
        for fields in (dict(status=3000.),dict(status=2000),dict(reason="interrupted")):
            self.assertFalse(self.accepts(self.lines+[self.terminal(**fields)],ordered=True))

    def test_085_foreign_terminal_must_not_reuse_tactic_ids(self):
        ok=[self.terminal("Node.Action.Failed",name="Scene.Navigate",action_id=901),
            self.terminal(entry="Scene.Navigate",task=722),self.terminal(pid=1,status=4000),
            self.terminal("Tasker.Task.Failed",offset=120)]
        self.assertTrue(self.accepts(self.lines+ok,ordered=True,rotate=True))
        for collision in (self.terminal("Node.Action.Failed",name="Scene.Navigate"),
                          self.terminal("Node.Action.Succeeded",name="Scene.Navigate"),
                          self.terminal(entry="Scene.Navigate")):
            self.assertFalse(self.accepts(self.lines+[collision],ordered=True))

    def test_081_task_failure_overrules_an_independent_success(self):
        success = self.terminal("Tasker.Task.Succeeded")
        self.assertTrue(self.accepts(self.lines, reject_failed_task=True))
        self.assertTrue(self.accepts(self.lines+[self.terminal(),success],reject_failed_task=True))
        for bad in (self.terminal(status=4000), self.terminal(reason="failed"),
                    self.terminal("Tasker.Task.Failed"), self.terminal("Tasker.Task.Succeeded",status=4000),
                    self.terminal("Node.Action.Failed"), self.terminal("Node.Action.Failed",name=PICK,action_id=902),
                    self.terminal("Node.Action.Succeeded",action_details=dict(success=False))):
            with self.subTest(record=bad):
                lines = self.lines+[bad,success]
                self.assertTrue(self.accepts(lines))
                self.assertFalse(self.accepts(lines,reject_failed_task=True))
                self.assertFalse(self.accepts(lines,rotate=True,reject_failed_task=True))

    def test_081_terminal_scope_in_rotated_segments(self):
        unrelated = [self.terminal(status=4000,pid=43),self.terminal(status=4000,task=701),
                     self.terminal(status=4000,entry="Desktop.TacticRead"),
                     self.terminal("Tasker.Task.Failed",offset=-90),
                     self.terminal("Node.Action.Failed",offset=90),
                     self.terminal("Node.Action.Failed",task=701),
                     self.terminal("Node.Action.Failed",action_id=908)]
        self.assertTrue(self.accepts(self.lines+unrelated,rotate=True,reject_failed_task=True))

    def test_081_earlier_task_failure_is_not_erased_by_later_task(self):
        # Two complete tasks with independent identities. Feed the newer
        # segment first, then the earlier terminal, as for rotated files.
        events=[]
        for task in (700,701):
            for index, name in enumerate((PICK,CONFIRM)):
                at=self.rows[1]["t"]-1+(.25,.75)[index]+3*(task-700)
                events.append((at,dict(name=name,task_id=task,action_id=902+index+10*(task-700),
                                       reco_id=51002+index+10*(task-700))))
        newer=[]
        for old in self.lines[2:]:
            stamp=datetime.fromisoformat(old[1:24].decode()).replace(tzinfo=timezone.utc).timestamp()+3
            line=old.replace(old[1:24],datetime.fromtimestamp(stamp,timezone.utc).isoformat(" ",timespec="milliseconds").encode(),1)
            for before,after in ((b"700",b"701"),(b"5100",b"5101"),(b"5200",b"5201"),
                                 (b"902",b"912"),(b"903",b"913")):
                line=line[:25]+line[25:].replace(before,after)
            newer.append(line)
        for failed in (None,700,701,702):
            log=TacticReceipts(timezone.utc,reject_failed_task=True)
            for line in newer+[self.terminal(task=701,offset=3.85,status=4000 if failed==701 else 3000)]:
                log.observe(line,"new")
            for line in self.lines[2:]+[self.terminal(task=700, status=4000 if failed==700 else 3000),
                                         self.terminal(task=702, status=4000 if failed==702 else 3000)]:
                log.observe(line,"old")
            self.assertEqual(log.valid(events),failed not in (700,701))

    def test_legacy_six_single_channel_mutations_fail_only_under_new_check(self):
        self.assertTrue(self.accepts(self.lines,strict=False))
        self.assertTrue(self.accepts(self.lines))
        mutations = [(6,b'"reco_id":51003',b'"reco_id":51004'),
                     (9,b'"reco_id":51003',b'"reco_id":51004'),
                     (9,b'task_id_=700',b'task_id_=701'),
                     (9,b'"completed":true',b'"completed":false'),
                     (9,b'"action_id":903',b'"action_id":904'),
                     (9,self.lines[9],b'')]
        for index,old,new in mutations:
            with self.subTest(index=index,old=old):
                lines = self.lines.copy()
                self.assertIn(old,lines[index])
                lines[index] = lines[index].replace(old,new,1)
                self.assertTrue(self.accepts(lines,strict=False))
                self.assertFalse(self.accepts(lines))

    def test_rotated_logs_and_pid_isolation(self):
        self.assertTrue(self.accepts(self.lines,rotate=True))
        other = [line.replace(b"Px42",b"Px49") for line in self.lines]
        self.assertTrue(self.accepts(other+self.lines))
        self.assertFalse(self.accepts(other+self.lines[:-1]))
        self.assertTrue(TacticReceipts(timezone.utc).valid([]))

    def test_every_record_is_single_and_ordered(self):
        for i in range(2,10):
            with self.subTest(i=i):
                self.assertFalse(self.accepts(self.lines[:i]+self.lines[i+1:]))
                self.assertFalse(self.accepts(self.lines[:i+1]+self.lines[i:]))
                if i>2:
                    swapped = self.lines.copy()
                    swapped[i-1],swapped[i] = swapped[i],swapped[i-1]
                    self.assertFalse(self.accepts(swapped))

    def test_typed_identity_repeat_box_and_stale_start(self):
        for i,old,new in ((7,b'"task_id":700',b'"task_id":true'),
                          (7,b'"id":52003',b'"id":52002'),
                          (9,b'"node_id":52003',b'"node_id":52002'),
                          (6,b'"context_id":27',b'"context_id":28'),
                          (6,b'"task_id":700',b'"task_id":701'),
                          (6,b'"box":[935',b'"box":[934'),
                          (8,b'repeat=1',b'repeat=2'),
                          (8,b'i=0',b'i=1'),
                          (8,b'"action_id":903',b'"task_id":701,"action_id":903'),
                          (9,b'completed":true',b'completed":1')):
            with self.subTest(i=i,field=old):
                lines=self.lines.copy()
                self.assertIn(old,lines[i])
                lines[i]=lines[i].replace(old,new)
                self.assertFalse(self.accepts(lines))
        lines=self.lines.copy()
        lines[5]=lines[9][:25]+lines[5][25:]
        self.assertFalse(self.accepts(lines))


if __name__ == "__main__":
    unittest.main()
