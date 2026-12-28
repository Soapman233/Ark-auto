"""Synthetic joint movement evidence and withdrawal vetoes. No game process."""
from copy import deepcopy
from datetime import timezone
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP/"tools"))
import desktop_move_audit as move
from desktop_joint_audit import _clock_evidence
from desktop_worker import _guard_withdrawal


def event(name, action, uid, **detail):
    return dict(name=name, action=action, action_id=uid, detail=detail, success=True)


def withdrawal(offset=0):
    return [(offset+.1, event("Motion.Send", "DoNothing", offset+2)),
            (offset+.2, event("Withdraw.Board", "DoNothing", offset+4)),
            (offset+.3, event("Withdraw.Pick", "Click", offset+5, point=[730,439])),
            (offset+.5, dict(event("Withdraw.Click", "Click", offset+6, point=[520,400]),
                             box=[510,390,43,56])),
            (offset+.8, event("Motion.Withdraw", "Custom", offset+3))]


BENCH = move._Move("bench", [730,439], None, None, False)


class MoveIntegrity(unittest.TestCase):
    def test_icon_template_and_corners(self):
        for box in ([360,140,43,56], (1097,524,43,56)):
            self.assertTrue(move.valid_withdraw_box(box))
        for box in ([360,140,780,440], [359,140,43,56], [1098,524,43,56], [500,525,43,56],
                    [360,140,43.,56], [360,140,43], [360,True,43,56], None):
            self.assertFalse(move.valid_withdraw_box(box))

    def test_withdraw_veto_survives_polling_and_is_per_selection(self):
        class Recognition:
            def button(self, frame):
                return frame
        guard = Mock()
        _guard_withdrawal(Recognition, guard)
        icon = (500,380,43,56)
        first = Recognition()
        self.assertIsNone(first.button(None))
        self.assertIsNone(first.button((300,380,43,56)))
        self.assertIsNone(first.button(icon))
        guard.check.assert_not_called()
        second = Recognition()
        guard.check.side_effect = RuntimeError("stopped")
        self.assertIsNone(second.button(icon))
        self.assertEqual(second.reason, "stopped")
        guard.check.side_effect = None
        self.assertIsNone(second.button(icon))
        self.assertEqual(Recognition().button(icon), icon)

    def test_parent_completion_is_late_but_inputs_are_ordered_and_unique(self):
        events = withdrawal() + [(1., event("Prep.Move","Custom",1))]
        seen = set()
        move._delivery(events, seen, True)
        self.assertEqual(seen,set(range(1,7)))
        with self.assertRaises(ValueError):
            move._delivery(events, seen, True)
        for value in (0, True, -1, 2, 5, 3.0):
            bad = deepcopy(events)
            bad[3][1]["action_id"] = value
            with self.assertRaises(ValueError):
                move._delivery(bad, set(), True)
        events[2][1]["action_id"] = 9
        with self.assertRaises(ValueError):
            move._delivery(events, set(), True)

    def test_contact_release_and_hover(self):
        for key, value in (("contact",1), ("contact",False), ("auto_up",True), ("only_hover",True)):
            with self.assertRaises(ValueError):
                move._delivery([(1.,event("Board.PickHand","TouchDown",1, **{key:value}))], set(), True)

    def test_pid_repeat_and_cancellation_in_native_log(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            def parse(tags, pid=9):
                header = f"[2026-12-21 13:30:05.007][INF][Px{pid}][MaaNS::TaskBase::run_action]"
                action = event("Board.CancelDrag","TouchUp",7, note="[Px9]")
                (root/"maafw.log").write_text(header+tags+" [result="+json.dumps(action)+"]\n", encoding="utf8")
                return move._native(root,9,timezone.utc,require_repeat=True)
            self.assertFalse(parse("[data.repeat=1]",pid=18))
            valid = parse("[i=0] [data.repeat=1]")
            self.assertEqual(valid[0][1]["name"],"Board.CancelDrag")
            move._delivery(valid,set(),True)
            for tags in ("", "[i=1][data.repeat=1]", "[data.repeat=2]", "[data.repeat=1][data.repeat=1]"):
                with self.assertRaises(ValueError):
                    move._delivery(parse(tags),set(),True)

    def test_only_one_layout_sequence(self):
        trace = withdrawal() + [(.9,event("Layout.DeploySequence.9.0","Custom",1))]
        trace += withdrawal(10) + [(10.9,event("Layout.DeploySequence.9.1","Custom",11)),
                                   (11.,event("Battle.ClickReady","Click",17))]
        move._delivery(trace,set(),True)
        move._trace(trace,[BENCH,BENCH],False,"pc",11.)
        for name in ("Layout.DeploySequence.9.0", "Layout.DeploySequence.10.1", "Layout.DeploySequence.0.1"):
            trace[-2][1]["name"] = name
            with self.assertRaises(ValueError):
                move._trace(trace,[BENCH,BENCH],False,"pc",11.)

    def test_withdrawal_requires_both_box_and_point(self):
        events = withdrawal() + [(1.,event("Prep.Move","Custom",1))]
        move._trace(events,[BENCH],True,"adb",1.)
        for box in ([510,390,780,440],[508,401,43,56],[100,100,43,56]):
            events[3][1]["box"] = box
            with self.assertRaises(ValueError):
                move._trace(events,[BENCH],True,"adb",1.)

    def test_duration_bound_by_native_nodes(self):
        hand, tile = [996,608], [732,435]
        deployment = move._Move("deploy",hand,tile,"RIGHT",False,True)
        actions = [event("Motion.Send","DoNothing",2),event("Board.Deploy","DoNothing",4),
                   event("Board.Begin","DoNothing",5),event("Board.PickHand","TouchDown",6,point=hand),
                   event("Board.LiftHand","TouchMove",7,point=[996,528]),
                   event("Board.MoveToTile","TouchMove",8,point=tile),event("Board.ReleaseTarget","TouchUp",9),
                   dict(event("Board.ChooseFacing","Swipe",10,begin=tile,end=[[914,435]]),box=tile+[1,1]),
                   event("Board.DesktopAfter","DoNothing",11),event("Motion.Deploy","Custom",3),
                   event("Prep.Move","Custom",1)]
        events = [(i/5,e) for i,e in enumerate(actions)]
        def verify(pre,post):
            move._trace(events,[deployment],True,"adb",2.,proof=dict(preflightMs=pre,postflightMs=post))
        verify(201,200)
        for costs in ((205,100),(100,205)):
            with self.assertRaises(ValueError):
                verify(*costs)

    def test_uid_and_occupied_tile_must_be_unique(self):
        unit = dict(kind="chess", id="operator", uid=4, row=9, col=2)
        row = dict(round=2, command=dict(uid=4), result=dict(handSlot=0),
                   state=dict(self=dict(board=[unit],deployCount=1)))
        own = dict(hand=[unit], board=[], deployCount=0)
        following = dict(round=2, decision="prep", state=dict(self=own))
        move._follow_up(row,following,BENCH)
        own["hand"].append(dict(unit))
        with self.assertRaises(ValueError):
            move._follow_up(row,following,BENCH)
        own.update(hand=[unit],board=[dict(unit,uid=5),dict(unit,uid=6)])
        with self.assertRaises(ValueError):
            move._follow_up(row,following,BENCH)

    def test_after_hud_and_postflight_tighten_this_round_only(self):
        t = 1800000000.
        def errors(hud,cost,strict=True,more=()):
            result = set()
            row = dict(decision="prep",t=t,command={"name":"move"},timeLeftSec=52,
                       moveProof=dict(afterHudSec=hud,postflightMs=cost))
            _clock_evidence([row,*more],t+13,37.8,result,False,65,strict_move_clock=strict)
            return result
        self.assertFalse(errors(51,99))
        self.assertFalse(errors(50,99,False))
        for hud,cost in ((2,99),(50,99),(51,500),(51,True)):
            self.assertIn("clockMismatch",errors(hud,cost))
        next_action = dict(decision="prep", t=t+.2, timeLeftSec=51.2, command={"name":"buy"})
        self.assertIn("clockMismatch",errors(51,99,more=[next_action]))


if __name__ == "__main__":
    unittest.main()
