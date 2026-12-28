"""Joint removal decisions. Only policy proposals, elapsed time and receipts are simulated."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_desktop_core_guard import GD, Track, card, derive_bonds, ready
from test_desktop_elite_guard import JointSelection, equip_hammer, prepare_joint, roster
from desktop_core_guard import observe_core_guard, protect_core
from desktop_joint_audit import _core_evidence
from desktop_resolution import JointClock
from harness.planning.layout import layout_tiles, permits, piece_features


def sync(live, layers=35):
    own = live.model_state["self"]
    own.update(live.track.to_screen(include_overflow=True)["self"])
    own["deployCount"] = live.track.deployed_chess_count()
    own["bonds"] = [dict(b, layers=layers) for b in derive_bonds(own["board"], live.gd, own["hand"])]
    live.observed = deepcopy(live.model_state)


def replacement(pc):
    """Replay 8 -> 7 -> 8 on the same tracker and AlphaBackend, without setting benched by hand."""
    live = JointSelection(name="霍尔海雅", style="leithanien", joint=True)
    live.gd = GD.for_mode("mode_multi_funny")
    st = live.model_state
    st["config"]["modeId"] = live.state.mode_id = live.gd.mode_id
    st["match"].update(round=12, stageId="act3autochess_m01")
    live.state.stage_id = st["match"]["stageId"]
    live.state.round = live.state.prep_round = live.state.clock_round = 12
    live.state.band_id = live.style["commander"]
    prepare_joint(live)
    live.clock = JointClock(pc=pc)
    live.guard.pc = pc
    live.req["device"] = "pc" if pc else "adb"
    tiles = layout_tiles(live.gd.stage(live.state.stage_id), "normal")
    names = ["折光", "纯烬艾雅法拉", "薇薇安娜", "霍尔海雅", "佩佩", "仇白", "卡达", "霍尔海雅"]
    board = []
    for i, (name, key) in enumerate(zip(names, tiles)):
        r, c = map(int, key.split(","))
        board.append(dict(card(name, i+1), row=r, col=c, dir="RIGHT"))
        assert permits(tiles, piece_features(live.gd.chess(board[-1]["id"])), (r, c))
    st["self"].update(board=board, deployCount=8, deployCap=8, deployTiles=tiles,
                      hand=[None]*9 + [card("至简", 9)], bandId=live.state.band_id, lp=16)
    live.track = Track(live.gd)
    live.track.calibrate(st)
    target, other = [q for q in live.track.board.values() if live.gd.chess(q.id)["name"] == "霍尔海雅"]
    equip_hammer(live, target)
    reserve = live.track.hand[9]
    sync(live)
    with patch("time.perf_counter", return_value=0), patch("desktop_core_guard.perf_counter", return_value=0):
        live.state._deadline = 114
        command = live.choose("bench", other.uid, to=dict(area="hand", idx=0))
        assert command["name"] == "move" and command["uid"] == other.uid
        assert live.track.bench(other.uid)
        sync(live)
        assert live.track.deployed_chess_count() == 7 and live.track.hand[8].uid == other.uid
        live.state._deadline = 105
        assert permits(tiles, piece_features(live.gd.chess(reserve.id)), (10, 8))
        command = live.choose("field", reserve.uid, to=dict(area="board", row=10, col=8))
        assert command["name"] == "move" and command["uid"] == reserve.uid
        assert live.track.move(reserve.uid, (10, 8))
        sync(live)
    assert live.track.deployed_chess_count() == 8 and live.backend.fielded == {reserve.uid}
    assert live.backend.benched == {other.uid} and live.backend.counts["sells"] == 0
    return live, target.uid, other.uid


def remove(live, uid, kind="sell"):
    live.state._deadline = 88
    options = dict(to=dict(area="hand", idx=0)) if kind == "bench" else {}
    with patch("time.perf_counter", return_value=0), patch("desktop_core_guard.perf_counter", return_value=0):
        return live.choose(kind, uid, **options)


class CoreAvailabilityTests(unittest.TestCase):
    def test_unavailable_copy_does_not_release_last_equipped_core(self):
        for pc in (False, True):
            for kind in ("sell", "bench"):
                with self.subTest(pc=pc, kind=kind):
                    live, uid, withdrawn = replacement(pc)
                    before = live.track.to_screen(include_overflow=True)
                    placed = live.backend.fielded.copy()
                    self.assertEqual(remove(live, uid, kind), {"name": "end"})
                    self.assertEqual(live.row["proposedCommand"]["uid"], uid)
                    self.assertEqual(live.row["coreGuard"]["reason"], "completeCoreLoss")
                    self.assertEqual(live.row["coreGuard"]["status"], "pending")
                    self.assertEqual(live.backend.benched, {withdrawn})
                    self.assertEqual(live.backend.fielded, placed)
                    self.assertEqual(live.backend.counts["sells"], 0)
                    self.assertEqual(live.track.to_screen(include_overflow=True), before)
                    self.assertIsNone(live.clock._pending)
                    event = live.receipt()
                    self.assertFalse(_core_evidence(event))
                    self.assertTrue(observe_core_guard(live, event))
                    self.assertTrue(_core_evidence(event))
                    self.assertFalse(observe_core_guard(live, event))

    def test_a_different_available_copy_still_counts(self):
        for sid in ("court", "leithanien"):
            for elite, ranks, field, expected in (
                    (False, [False], None, True), (False, [True], None, True),
                    (True, [True, False], None, True), (True, [True, True], None, False),
                    (False, [False, False], None, False), (True, [True], True, False)):
                with self.subTest(sid=sid, elite=elite, ranks=ranks, field=field):
                    live = roster("mode_multi_abyss", sid, elite, ranks, field_spare=field)
                    live.backend.benched = {live.track.hand[0].uid}
                    self.assertEqual(protect_core(live), expected)
                    self.assertEqual(live.command["name"], "end" if expected else "sell")

    def test_skillful_pair_uses_the_same_available_hand(self):
        for alternative in (None, "仇白"):
            with self.subTest(alternative=alternative):
                live = roster("mode_multi_abyss", "court", True, [True])
                live.state.holdings_round = live.state.round
                live.track.board["9,3"].id = card("折光", 1)["id"]
                live.track.board["9,4"].id = card("角峰", 1)["id"]
                if alternative:
                    live.track.hand[1] = live.track._new("chess", card(alternative, 1)["id"])
                sync(live, layers=87)
                live.backend.benched = {live.track.hand[0].uid}
                self.assertEqual(protect_core(live), alternative is None)
                if not alternative:
                    self.assertEqual(live.row["coreGuard"]["reason"], "mainTierLoss")

    def test_new_turn_or_unrelated_mark_does_not_poison_the_spare(self):
        for change in ("round", "game", "other"):
            with self.subTest(change=change):
                live, uid, withdrawn = replacement(False)
                if change == "round":
                    live.state.round = live.state.prep_round = live.state.clock_round = live.state.holdings_round = 13
                    live.model_state["match"]["round"] = live.observed["match"]["round"] = 13
                elif change == "game":
                    live.state.game += 1
                else:
                    live.backend.benched = {999}
                self.assertEqual(remove(live, uid), dict(name="sell", uid=uid))
                self.assertNotIn(withdrawn, live.backend.benched)
                self.assertNotIn("coreGuard", live.row)

    def test_hand_and_receipt_must_be_verified(self):
        live, uid, _ = replacement(False)
        live.track.hand[8].uid = 999
        remove(live, uid)
        self.assertNotIn("coreGuard", live.row)
        for full in (False, True):
            for fault in ("id", "round", "repeat", "removed", "layout", "missing", "none"):
                with self.subTest(full=full, fault=fault):
                    live, uid, _ = replacement(True)
                    if full:
                        extras = ["仇白", "卡达", "华法琳", "佩佩", "艾雅法拉", "承曦格雷伊", "异客", "卡涅利安", "帕拉斯"]
                        for name in extras:
                            i = live.track.hand.index(None)
                            live.track.hand[i] = live.track._new("chess", card(name, 1)["id"])
                        sync(live)
                    self.assertEqual(remove(live, uid)["name"], "ready" if full else "end")
                    row = live.receipt()
                    if full:
                        row["result"] = ready(12)
                    result = row["result"]
                    proof = (result if full else result["ready"])["readyProof"]
                    if fault == "id":
                        row["commandId"] = "another"
                    elif fault == "round":
                        proof["round"] = 11
                    elif fault == "repeat":
                        proof["clicks"] = 2
                    elif fault == "removed":
                        result["removed"] = [uid]
                    elif fault == "layout":
                        result["rosterUids"] = [uid]
                    elif fault == "missing":
                        if full:
                            result["ready"] = ready(12)
                        else:
                            result.pop("ready")
                    self.assertEqual(observe_core_guard(live, row), fault == "none")
                    self.assertEqual(_core_evidence(row), fault == "none")
                    self.assertFalse(observe_core_guard(live, row))


if __name__ == "__main__":
    unittest.main()
