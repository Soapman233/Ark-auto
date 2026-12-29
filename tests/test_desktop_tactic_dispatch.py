"""Offline dispatch tests for joint tactics. No device or native SDK required."""
from copy import deepcopy
from pathlib import Path
import os
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP/"tools"), str(ROOT/"tests")]
from desktop_draft import _origin, PICK, CONFIRM, READ
from desktop_ready_dispatch import _RECO, _ACTION, window_checks
from desktop_tactic_clock import Window
from desktop_tactic_dispatch import TacticDispatch
import test_desktop_tactic_clock as clock


class TacticInputs(unittest.TestCase):
    def setUp(self):
        self.live = live = NS(a=NS(multi=True), guard=Mock(), state=NS(game=0, mode_id="mode",
                       stage_id="map", band_id="band", round=8, reconnecting=False),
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


if __name__ == "__main__":
    unittest.main()
