"""Synthetic PC leader-field checks. No ArkHarness resources or controller."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
from desktop_facing import FacingGuard, _blind_move, pc_blind_tiles


def view(rnd=15, field="bossRight", stage="act3autochess_m06", mode="mode_multi_abyss"):
    return {"config": {"modeId": mode}, "match": {"round": rnd, "stageId": stage},
            "self": {"deployField": field}}


class Sink:
    def io_move(self):
        return self.sent("move")

    def execute_end_layout(self, st, board, final, state, layout, receipts):
        return self.sent("layout")


class Replay(FacingGuard, Sink):
    def __init__(self):
        self.req = dict(device="pc", mode="joint")
        self.model_state = view()
        self.command = dict(name="move", uid=2, to=dict(area="board", row=9, col=9))
        self.track = NS(hand=[None] * 10, _loc_by_uid=Mock(return_value=dict(area="board", key="9,7")))
        self.guard = NS(check=Mock())
        self.backend = NS(policy=NS(preparation=NS(links=[[2, 6]])))
        self.sent = Mock(return_value="delegated")


class BlindTileTests(unittest.TestCase):
    def test_scope(self):
        for rnd in (14, 15):
            self.assertEqual(set(pc_blind_tiles(view(rnd))), {(9, 9), (9, 8), (9, 7)})
        for state in ({}, view(7), view(16), view(field="bossLeft"), view(field="normal"),
                      view(stage="act3autochess_m05"), view(mode="mode_single_20")):
            with self.subTest(state=state):
                self.assertEqual(pc_blind_tiles(state), ())

    def test_blind_board_target_never_delegates(self):
        live = Replay()
        for name in ("move", "g.move"):
            for col in (7, 8, 9):
                live.command.update(name=name, to=dict(area="board", row=9, col=col))
                self.assertTrue(_blind_move(live))
                with self.assertRaises(RuntimeError):
                    live.io_move()
        live.sent.assert_not_called()
        live.track._loc_by_uid.assert_not_called()

    def test_other_targets_and_adb_still_delegate(self):
        for device, row, col in (("adb", 9, 9), ("pc", 9, 6), ("pc", 10, 8)):
            live = Replay()
            live.req["device"] = device
            live.command["to"].update(row=row, col=col)
            self.assertFalse(_blind_move(live))
            self.assertEqual(live.io_move(), "delegated")
            live.sent.assert_called_once_with("move")

    def test_hand_swap_uses_board_source_but_empty_hand_is_withdrawal(self):
        live = Replay()
        live.command.update(uid=6, to=dict(area="hand", idx=9))
        live.track.hand[9] = NS(kind="chess", uid=2)
        with self.assertRaises(RuntimeError):
            live.io_move()
        live.track._loc_by_uid.assert_called_once_with(6)
        live.sent.assert_not_called()
        live.track.hand[9] = None
        self.assertEqual(live.io_move(), "delegated")
        live.track._loc_by_uid.assert_called_once_with(6)
        live.track.hand[9] = NS(kind="chess", uid=2)
        live.track._loc_by_uid.return_value = dict(area="board", key="9,6")
        self.assertEqual(live.io_move(), "delegated")
        self.assertEqual(live.sent.call_count, 2)

    def setUp(self):
        self.board = dict(deployField="bossRight")
        self.state = dict(deployCap=8)
        self.layout = dict(board=[dict(uid=2, to=[9, 5]), dict(uid=6, to=[9, 6])])
        self.calibrated = {(9, i) for i in range(3, 10)}
        self.plan = Mock()
        self.calibrate = Mock(return_value=self.calibrated)
        module = NS(plan_layout=self.plan, calibrated_layout_tiles=self.calibrate)
        self.enterContext(patch.dict(sys.modules, {"harness.planning.layout": module}))

    def execute(self, live, receipts):
        return live.execute_end_layout(live.model_state, self.board, [], self.state, self.layout, receipts)

    def test_unsafe_staging_prevents_the_entire_swap_and_discards_proposal(self):
        live = Replay()
        before = deepcopy(self.layout)
        self.plan.return_value = [NS(target=None), NS(target=(9, 8)), NS(target=(9, 6)), NS(target=(9, 5))]
        receipts = dict(rosterUids=[2, 6], adapterLayout=dict(native040={}),
                        layoutTiming=dict(selectedSteps=4, selectedScore=10, availableSec=70))
        self.execute(live, receipts)
        live.guard.check.assert_called_once_with()
        self.calibrate.assert_called_once_with(self.board)
        self.plan.assert_called_once_with(live.track, self.state, self.layout, self.calibrated)
        live.sent.assert_not_called()
        self.assertEqual(receipts["layout"], dict(actions=[], skipped="clippedPicker", moves=4, targets=[[9, 8]]))
        self.assertNotIn("rosterUids", receipts)
        self.assertEqual(receipts["proposedRosterUids"], [2, 6])
        self.assertEqual(receipts["layoutTiming"], dict(selectedSteps=0, clippedSkippedSteps=4, availableSec=70))
        self.assertEqual(live.backend.policy.preparation.links, [])
        self.assertEqual(self.layout, before)

    def test_no_native_links_or_timing_required_for_legacy_layout(self):
        live = Replay()
        live.backend = None
        self.plan.return_value = [NS(target=(9, 9)), NS(target=(9, 7))]
        receipts = {}
        self.execute(live, receipts)
        live.sent.assert_not_called()
        self.assertEqual(receipts, dict(layout=dict(actions=[], skipped="clippedPicker",
                                                   moves=2, targets=[[9, 9], [9, 7]])))

    def test_safe_plan_and_other_devices_preserve_receipts(self):
        for device, field in (("pc", "bossRight"), ("pc", "bossLeft"), ("adb", "bossRight")):
            live = Replay()
            live.req["device"] = device
            live.model_state = view(field=field)
            self.board["deployField"] = field
            inspect_steps = device == "pc" and field == "bossRight"
            self.plan.reset_mock()
            self.plan.return_value = [NS(target=None), NS(target=(9, 5) if inspect_steps else (9, 9))]
            receipts = dict(rosterUids=[2, 6], adapterLayout=dict(native040={}))
            before = deepcopy(receipts)
            self.assertEqual(self.execute(live, receipts), "delegated")
            live.sent.assert_called_once_with("layout")
            self.assertEqual(self.plan.call_count, int(inspect_steps))
            self.assertEqual(live.backend.policy.preparation.links, [[2, 6]])
            self.assertEqual(receipts, before)

    def test_stop_precedes_planning(self):
        live = Replay()
        live.guard.check.side_effect = RuntimeError("stop")
        with self.assertRaisesRegex(RuntimeError, "stop"):
            self.execute(live, {})
        self.plan.assert_not_called()
        live.sent.assert_not_called()


if __name__ == "__main__":
    unittest.main()
