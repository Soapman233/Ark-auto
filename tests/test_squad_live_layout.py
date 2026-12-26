"""In-memory track simulated with the shipped planner. No game or device imports."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import squad_commands as native
import squad_live_layout as layout
from harness.core.checkpoint import GameState, snapshot_holdings
from harness.core.errors import Stop
from harness.planning.layout import layout_tiles


STAGE = "act3autochess_m11"
ROUND = 12
MODE = "mode_single_18"


def setup(rnd=ROUND, side=None):
    field = {"L": "bossLeft", "R": "bossRight", None: "normal"}[side]
    gd = native.catalog().for_mode(MODE)
    own = {
        "hand": [11] + [None] * 9, "temp": [None] * 4 + [27], "cap": 2,
        "board": [{"uid": 12, "row": 10, "col": 7, "dir": "RIGHT"},
                  {"uid": 13, "row": 11, "col": 6, "dir": "UP"}],
        "pieces": [{"uid": 11, "kind": "chess", "id": "chess_char_5_06_a"},
                   {"uid": 12, "kind": "chess", "id": "chess_char_5_16_a"},
                   {"uid": 13, "kind": "chess", "id": "chess_char_6_20_a"}],
        "tiles": layout_tiles(gd.stage(STAGE), field),
    }
    pair = {"base": {"kind": "end"}, "own": own,
            "candidate": {"kind": "clear", "uid": 11, "out": 12, "free": 9, "row": 10, "col": 7, "dir": "DOWN"}}
    live = SimpleNamespace(
        req={"mode": "solo", "device": "adb"}, track=native.ledger(own),
        state=GameState(mode_id=MODE, stage_id=STAGE, round=rnd, end_round=rnd),
        end=SimpleNamespace(equipment=[], tokens=[]), guard=Mock(), save=Mock(),
        field_check=Mock(return_value={"tiles": 2, "diffs": 0, "unsure": 0}),
        log_placement=Mock(), mark_holdings_dirty=Mock(), prep_deadline=lambda: None, name=lambda pid: pid,
    )
    live.track.gd = gd
    match = {"round": rnd, "stageId": STAGE}
    st = {"config": {"modeId": MODE}, "match": match, "self": {"deployCap": 2}}
    state = {"map": dict(own["tiles"]), "deployCap": 2, "side": side}
    receipts = {"layout": {**match, "board": [
        {"uid": p["uid"], "to": [p["row"], p["col"]], "dir": p["dir"]} for p in own["board"]], "actions": []}}
    file = f"board.m11.{field}.json" if side else "board.m11.json"
    return live, st, native.geometry(file), state, receipts, pair


def fake_submit(live, board, st, view, result, *, operator_names, before_step, on_placement, on_step):
    steps = native.plan_layout(live.track, view, result, native.calibrated_layout_tiles(board))
    actions = []
    for step in steps:
        before_step(step)
        assert live.state.layout_before and live.state.layout_step["uid"] == step.uid
        assert live.state.pending_action["action"] == "layout"
        row, col = step.target or step.source
        receipt = dict(submitted=True, row=row, col=col, stageId=STAGE, name=operator_names[step.uid])
        if step.target is None:
            assert live.track.bench(step.uid)
            receipt.update(op="bench", handSlot=step.hand_slot)
        else:
            assert live.track.move(step.uid, step.target, step.direction)
            receipt.update(round=live.state.round, facing=step.direction, facingSwipes=1)
            if step.source is None:
                receipt.update(op="deploy", handSlot=step.hand_slot)
            else:
                receipt.update(op="move", fromRow=step.source[0], fromCol=step.source[1])
        on_placement(receipt)
        on_step()
        actions.append({"op": receipt["op"], "uid": step.uid})
    return dict(stageId=STAGE, round=live.state.round, actions=actions, board=result["board"])


class LiveLayoutTests(unittest.TestCase):
    def test_dry_run_no_side_effects(self):
        args = setup()
        live = args[0]
        original = snapshot_holdings(live.track)
        with patch.object(layout, "_submit") as submit:
            report = layout.apply_squad_layout(*args)
        self.assertFalse(report["executed"])
        self.assertEqual([s["uid"] for s in report["steps"]], [12, 11])
        self.assertEqual(snapshot_holdings(live.track), original)
        self.assertNotIn("squadLayout", args[4])
        submit.assert_not_called()
        live.save.assert_not_called()
        live.field_check.assert_not_called()

    def test_clear_then_deploy(self):
        args = setup()
        live, receipts = args[0], args[4]
        base = deepcopy(receipts["layout"])
        with patch.object(layout, "_submit", fake_submit):
            report = layout.apply_squad_layout(*args, execute=True)
            with self.assertRaises(Stop):
                layout.apply_squad_layout(*args, execute=True)
        self.assertIs(receipts["squadLayout"], report)
        self.assertEqual(receipts["layout"], base)
        self.assertTrue(report["executed"] and report["visualConfirmed"])
        self.assertEqual(live.track.board["10,7"].uid, 11)
        self.assertEqual(live.track.board["10,7"].dir, "DOWN")
        self.assertEqual(live.track.hand[9].uid, 12)
        self.assertIsNone(live.state.layout_before)
        self.assertIsNone(live.state.layout_step)
        self.assertIsNone(live.state.pending_action)
        self.assertEqual(live.log_placement.call_count, 2)

    def test_aim_same_or_new_tile(self):
        for col in (7, 6):
            args = setup()
            args[-1]["candidate"] = dict(kind="aim", uid=12, row=10, col=col, dir="DOWN")
            args[0].field_check.return_value = {"skipped": "field model unavailable"}
            with patch.object(layout, "_submit", fake_submit):
                report = layout.apply_squad_layout(*args, execute=True)
            self.assertTrue(report["executed"])
            self.assertFalse(report["visualConfirmed"])
            self.assertEqual(args[0].track.board[f"10,{col}"].dir, "DOWN")
            self.assertEqual([p["uid"] for p in report["placements"]], [12, 12] if col == 7 else [12])

    def test_boss_requires_correct_side_and_reports_no_visual_confirmation(self):
        for rnd, side in ((14, "L"), (15, "R")):
            args = setup(rnd, side)
            args[0].field_check.return_value = {"skipped": "boss round"}
            with patch.object(layout, "_submit", fake_submit):
                report = layout.apply_squad_layout(*args, execute=True)
            self.assertTrue(report["executed"])
            self.assertFalse(report["visualConfirmed"])
            mismatch = setup(rnd, side)
            mismatch[3]["side"] = "R" if side == "L" else "L"
            with self.assertRaises(Stop):
                layout.apply_squad_layout(*mismatch)

    def test_rejections_precede_submission(self):
        changes = (
            lambda a: a[0].req.update(device="pc"), lambda a: a[0].req.update(mode="joint"),
            lambda a: a[1]["config"].update(modeId="mode_single_19"),
            lambda a: a[1]["match"].update(round=13), lambda a: a[3].update(deployCap=3),
            lambda a: a[4].update(ready=False), lambda a: a[4]["layout"].update(skipped="clock"),
            lambda a: a[4]["layout"]["board"][0].update(uid=13),
            lambda a: a[0].end.equipment.append({}), lambda a: a[0].end.tokens.append({}),
            lambda a: a[0].track.guessed.append(("gain", "SERVER_POOL_EQUIP", "item")),
            lambda a: a[0].state.dirty_areas.append("board"), lambda a: setattr(a[0], "prep_deadline", lambda: 0),
            lambda a: a[5]["own"]["board"][1].update(dir="LEFT"),
            lambda a: a[5]["own"]["pieces"][0].update(id="other"),
            lambda a: a[5]["own"]["hand"].reverse(), lambda a: a[5]["own"]["temp"].reverse(),
            lambda a: a[5]["own"]["tiles"].update({"10,7": "ranged"}),
            lambda a: a[5]["base"].update(kind="buy"), lambda a: a[5]["candidate"].update(kind="sell"),
            lambda a: a[5]["candidate"].update(free=8), lambda a: a[5]["candidate"].update(out=13),
            lambda a: a[5]["candidate"].update(uid=True), lambda a: a[5]["candidate"].update(dir="NONE"),
            lambda a: a[5]["candidate"].update(kind="aim", uid=12, dir="RIGHT"),
            lambda a: a[5]["candidate"].update(kind="aim", uid=12, row=11, col=6),
        )
        for i, mutate in enumerate(changes):
            args = setup()
            mutate(args)
            with self.subTest(i=i), patch.object(layout, "_submit") as submit:
                with self.assertRaises(Stop):
                    layout.apply_squad_layout(*args, execute=True)
                submit.assert_not_called()
                args[0].save.assert_not_called()

    def test_receipt_or_track_drift_stops_before_second_step(self):
        for error in ("missing", "wrong", "drift"):
            args = setup()
            live = args[0]

            def fail(*params, **hooks):
                on_placement = hooks["on_placement"]

                def corrupt(receipt):
                    if error == "missing":
                        return
                    if error == "drift":
                        live.track.hand[0] = None
                    if error == "wrong":
                        receipt.update(handSlot=8)
                    on_placement(receipt)
                return fake_submit(*params, **dict(hooks, on_placement=corrupt))

            with self.subTest(error=error), patch.object(layout, "_submit", fail), self.assertRaises(Stop):
                layout.apply_squad_layout(*args, execute=True)
            self.assertNotIn("10,7", live.track.board)
            live.mark_holdings_dirty.assert_called_with("board", "hand")
            live.field_check.assert_not_called()
            self.assertNotIn("ready", args[4])

    def test_visual_mismatch_stops_and_preserves_audit(self):
        args = setup()
        args[0].field_check.return_value = {"tiles": 2, "unsure": 0, "diffs": 1}
        with patch.object(layout, "_submit", fake_submit), self.assertRaises(Stop):
            layout.apply_squad_layout(*args, execute=True)
        self.assertIn("error", args[4]["squadLayout"])
        self.assertTrue(args[4]["squadLayout"]["executed"])
        self.assertFalse(args[4]["squadLayout"]["visualConfirmed"])

    def test_stop_requested_between_withdrawal_and_deployment(self):
        args = setup()
        live = args[0]
        live.guard.check.side_effect = [None, None, RuntimeError("stopped")]
        with patch.object(layout, "_submit", fake_submit), self.assertRaisesRegex(Stop, "stopped"):
            layout.apply_squad_layout(*args, execute=True)
        self.assertNotIn("10,7", live.track.board)
        self.assertEqual(live.track.hand[9].uid, 12)
        self.assertEqual(live.track.hand[0].uid, 11)
        self.assertEqual(len(args[4]["squadLayout"]["placements"]), 1)
        self.assertIsNotNone(live.state.layout_before)
        self.assertEqual(live.state.dirty_areas, ["board", "hand"])
        self.assertIsNone(live.state.pending_action)
        live.field_check.assert_not_called()

    def test_invalid_execution_flag_is_not_authorization(self):
        for value in (1, "true", None):
            args = setup()
            with patch.object(layout, "_submit") as submit, self.assertRaises(Stop):
                layout.apply_squad_layout(*args, execute=value)
            submit.assert_not_called()

    def test_wrong_facing_or_identity_is_not_a_confirmed_placement(self):
        for change in ({"facing": "LEFT"}, {"name": "other"}, {"facingSwipes": 0}, {"submitted": False}):
            args = setup()
            args[-1]["candidate"] = dict(kind="aim", uid=12, row=10, col=6, dir="DOWN")

            def fail(*params, **hooks):
                placed = hooks["on_placement"]
                hooks["on_placement"] = lambda receipt: placed({**receipt, **change})
                return fake_submit(*params, **hooks)

            with self.subTest(change=change), patch.object(layout, "_submit", fail), self.assertRaises(Stop):
                layout.apply_squad_layout(*args, execute=True)
            self.assertIn("error", args[4]["squadLayout"])
            args[0].mark_holdings_dirty.assert_called_with("board", "hand")


if __name__ == "__main__":
    unittest.main()
