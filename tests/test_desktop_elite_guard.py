"""Paired desktop removal decisions with native tracker IDs and offline receipts."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_desktop_core_guard import (
    CHESS, GD, Fixture, STYLES_BY_ID, Track, action_name, card, decode, derive_bonds,
)
from desktop_core_guard import STYLES, observe_core_guard, protect_core, reconnect_conflicts
from desktop_facing import FacingGuard
from desktop_joint_audit import _core_evidence
from desktop_move_guard import _request
from desktop_recovery import _before_scan, _eligible, _reason, _record_conflicts
from desktop_resolution import JointClock
from desktop_shop_recovery import ShopRecovery, _rescan_conflicts
from harness.core.actions import ACT, Ctx
from harness.core.execution import SaleNotSent
from harness.core.modes import MULTI_MODES
from harness.screen.holdings import reconcile_holdings


MODES = ("mode_single_20", "mode_multi_abyss")
RULES = sorted(k for k, v in STYLES_BY_ID.items() if v["status"] == "rules")


def roster(mode, style, elite, spares, *, field_spare=None, fixture=Fixture):
    """Use the same first core as the sale/withdrawal target in each pair."""
    live = fixture(style=style, joint=mode == MODES[1])
    live.gd = GD.for_mode(mode)
    live.model_state["config"]["modeId"] = live.state.mode_id = mode
    own = live.model_state["self"]
    live.state.band_id = own["bandId"] = "band_bonus"
    names = live.style["core"]
    own["board"] = [dict(card(n, i+1, elite and i == 0), row=9, col=i+2, dir="RIGHT")
                    for i, n in enumerate(names)]
    if field_spare is not None:
        own["board"].append(dict(card(names[0], 5, field_spare), row=9, col=6, dir="RIGHT"))
    own["deployCap"] = own["deployCount"] = len(own["board"])
    own["deployTiles"] = {f"9,{i+2}": "melee" for i in range(len(own["board"]))}
    own["hand"] = [card(names[0], 50+i, level) for i, level in enumerate(spares)] + [None]*(10-len(spares))
    live.track = Track(live.gd)
    live.track.calibrate(live.model_state)
    own.update(live.track.to_screen(include_overflow=True)["self"])
    own["bonds"] = [dict(b, layers=87) for b in derive_bonds(own["board"], live.gd, own["hand"])]
    live.observed = deepcopy(live.model_state)
    action = dict(kind="sell", uid=own["board"][0]["uid"])
    live.action, live.command = decode(action, own)
    live.row["alphaArk"]["action"] = action
    live.row.update(action=action_name(live.action), actionId=live.action, command=live.command)
    return live


class _OfflinePrediction:
    """Inject just the model result below the desktop decision mixins."""
    def io_decide(self):
        self.backend.policy = SimpleNamespace(predict=lambda *a, **kw: dict(
            ok=True, count=8, probability=0.5, action=self.proposal))
        p = self.backend.decide(self.model_state, "prep", state=self.state, ctx=Ctx(), sc=None)
        self.action, self.command, self.row = p.action, p.command, p.row
        self.row.update(command=p.command, commandId="offline-reselection")
        self.facts["command"] = p.command["name"]


class JointSelection(Fixture, ShopRecovery, FacingGuard, _OfflinePrediction):
    def choose(self, kind, uid, **kw):
        self.proposal = dict(kind=kind, uid=uid, **kw)
        self.io_decide()
        return self.command


def prepare_joint(live):
    state = live.state
    state.holdings_round, state.sold_bases = state.round, []
    state.shop_level_uncertain = state.reconnecting = False
    state.pending_action = state.end_round = None
    live.req.update(modeId=state.mode_id, commander=state.band_id)
    live.reader = SimpleNamespace(mode_id_hint=state.mode_id)
    live.clock, live._shop_open, live.backend.turn = JointClock(pc=True), True, None


def rescan(style, prior_elite, current_elite, *, slot=3, other=False, field_elite=False, move_board=False):
    live = roster(MODES[1], style, field_elite, [prior_elite], fixture=JointSelection)
    prepare_joint(live)
    state, own = live.state, live.model_state["self"]
    old = _before_scan(live)
    name = "霜叶" if other else live.style["core"][0]
    cid = card(name, 0, current_elite)["id"]
    hand = [dict(screenSlot=i, status="empty") for i in range(10)]
    hand[slot].update(status="occupied", id=cid, candidateIds=[cid])
    board = [dict(p, facing=p["dir"], candidateIds=[p["id"]]) for p in own["board"]]
    if move_board:
        board[0].update(col=7, id=cid, candidateIds=[cid])
        original = old["track"]["hand"][0]["id"]
        hand[0].update(id=original, candidateIds=[original])
        own["deployTiles"]["9,7"] = CHESS[cid]["position"].lower()
    scan = dict(round=state.round, board=board, hand=hand, remaining=0, unreadTiles=[],
                temp=[dict(screenSlot=i, status="empty") for i in range(5)])
    result = reconcile_holdings(live.track, scan, deploy_cap=own["deployCap"])
    if not result["applied"]:
        raise AssertionError(result)
    own.update(live.track.to_screen(include_overflow=True)["self"])
    own["bonds"] = [dict(b, layers=87) for b in derive_bonds(own["board"], live.gd, own["hand"])]
    live.observed = deepcopy(live.model_state)
    report = {}
    _record_conflicts(live, old, live.observed, report)
    if move_board:
        return live, report, old["track"]["board"]["9,2"]["uid"], live.track.board["9,7"].uid
    return live, report, old["track"]["hand"][0]["uid"], own["hand"][slot]["uid"]


class JointCopyTests(unittest.TestCase):
    def copies(self, count, *, unrelated=False, deployed=4):
        live = roster(MODES[1], "leithanien", False, [], fixture=JointSelection)
        prepare_joint(live)
        live.multi_modes = MULTI_MODES
        live.a.start, live.guard.pc = "attach", True
        live.facts["start"], live.req["device"] = "current", "pc"
        live.state.pending_opening = live.state.pending_upgrade_round = None
        live.state.pending_equipment_reward = live.state.pending_mimic_recruit = None
        own = live.model_state["self"]
        own["board"][0].update(card("霜叶", own["board"][0]["uid"]))
        own["board"] = own["board"][:deployed]
        own["deployCount"] = deployed
        own["deployTiles"].update({f'{p["row"]},{p["col"]}': CHESS[p["id"]]["position"].lower()
                                   for p in own["board"]})
        live.track = Track(live.gd)
        live.track.calibrate(live.model_state)
        # Separate simulated acquisitions. The real ledger consumes three copies per elite.
        for name in ["折光"] * count + (["蓝毒"] if unrelated else []):
            cid = card(name, 0)["id"]
            offer = dict(kind="chess", id=cid, sold=False, price=CHESS[cid]["price"])
            self.assertTrue(live.track.apply(ACT["BUY"], dict(self=dict(shop=dict(slots=[offer])))))
        ranks = [live.gd.is_golden(p.id) for p in live.track.hand if p and CHESS[p.id]["name"] == "折光"]
        self.assertEqual(ranks, {2: [False, False], 3: [True], 4: [False, True], 6: [True, True]}[count])
        return live

    def read_copies(self, live, slots, *, shop=False):
        state, own = live.state, live.model_state["self"]
        old = _before_scan(live)
        hand = [dict(screenSlot=i, status="empty") for i in range(10)]
        for i in slots:
            cid = card("蓝毒" if i == 7 else "折光", 0)["id"]
            hand[i].update(status="occupied", id=cid, candidateIds=[cid])
        board = [dict(p, facing=p["dir"], candidateIds=[p["id"]]) for p in own["board"]]
        scan = dict(round=state.round, board=board, hand=hand, remaining=own["deployCap"]-len(board), unreadTiles=[],
                    temp=[dict(screenSlot=i, status="empty") for i in range(5)])
        result = reconcile_holdings(live.track, scan, deploy_cap=own["deployCap"])
        self.assertTrue(result["applied"])
        live.facts["holdingsApplied"] = True
        own.update(live.track.to_screen(include_overflow=True)["self"])
        own["bonds"] = [dict(b, layers=87) for b in derive_bonds(own["board"], live.gd, own["hand"])]
        live.observed = deepcopy(live.model_state)
        (_rescan_conflicts if shop else _record_conflicts)(live, old, live.observed, result)
        return result

    def test_two_reassigned_copies_only_dispute_lost_elites(self):
        for count in (2, 4, 6):
            for target in (3, 4):
                with self.subTest(count=count, target=target):
                    live = self.copies(count)
                    report = self.read_copies(live, (3, 4))
                    self.assertEqual(set(report["newPiecesAt"]), {"hand:3", "hand:4"})
                    uid = live.track.hand[target].uid
                    if count == 2:
                        self.assertNotIn("coreConflicts", report)
                        self.assertEqual(live.choose("sell", uid), dict(name="sell", uid=uid))
                    else:
                        with self.assertRaisesRegex(ValueError, "身份冲突.*折光"):
                            live.choose("sell", uid)
                        self.assertEqual(report["coreConflicts"], {live.track.hand[i].uid: "折光" for i in (3, 4)})

    def test_unresolved_copy_survives_reassignment_after_unrelated_sale_mismatch(self):
        for target in (3, 4):
            with self.subTest(target=target):
                live = self.copies(4, unrelated=True)
                first = self.read_copies(live, (7, 8, 9), shop=True)
                self.assertEqual(first["coreConflicts"], {live.track.hand[9].uid: "折光"})
                piece, state = live.track.hand[7], live.state
                self.assertEqual(live.choose("sell", piece.uid), dict(name="sell", uid=piece.uid))
                live._removal = SimpleNamespace(rnd=state.round, stage=state.stage_id, piece=piece,
                                                loc=live.track._loc_by_uid(piece.uid))
                state.layout_step = state.layout_before = None
                state.dirty_areas.add("hand")
                error = SaleNotSent("offline mismatch", stale_area="hand")
                self.assertEqual(_reason(live, error, ValueError, SaleNotSent), "hand_sale_mismatch")
                self.assertTrue(_eligible(live))
                live._desktop_recovery = (state.game, state.round)
                second = self.read_copies(live, (3, 4, 7))
                state.dirty_areas.clear()
                live.backend.counts["sells"] -= 1
                self.assertEqual(set(second["newPiecesAt"]), {"hand:3", "hand:4"})
                uid = live.track.hand[target].uid
                with self.assertRaisesRegex(ValueError, "身份冲突.*折光"):
                    live.choose("sell", uid)
                self.assertEqual(live.core_conflicts[uid], "折光")

    def test_single_deployed_joint_reserve_downgrade(self):
        live = self.copies(3, deployed=1)
        report = self.read_copies(live, (9,), shop=True)
        uid = live.track.hand[9].uid
        with self.assertRaisesRegex(ValueError, "身份冲突.*折光"):
            live.choose("sell", uid)
        self.assertEqual(report["coreConflicts"], {uid: "折光"})


class JointReselectionTests(unittest.TestCase):
    def test_moved_board_downgrade_stops_both_removals_but_equal_rank_moves_are_allowed(self):
        for style in RULES:
            for elite in (False, True):
                for kind in ("sell", "bench"):
                    with self.subTest(style=style, elite=elite, kind=kind):
                        live, report, old, uid = rescan(style, False, False, slot=0,
                                                        field_elite=elite, move_board=True)
                        to = dict(to=dict(area="hand", idx=1)) if kind == "bench" else {}
                        if elite:
                            self.assertNotEqual(old, uid)
                            with self.assertRaisesRegex(ValueError, "身份冲突"):
                                live.choose(kind, uid, **to)
                            self.assertEqual(report, {"coreConflicts": {uid: live.style["core"][0]}})
                        else:
                            self.assertEqual((report, old), ({}, uid))
                            live.choose(kind, uid, **to)
                        self.assertEqual(live.command, decode(live.proposal, live.model_state["self"])[1])
                        self.assertEqual(live.command["uid"], uid)
                        self.assertEqual(live.track.board["9,7"].uid, uid)

    def test_moved_downgrade_or_weaker_namesake_cannot_clear_conflict(self):
        self.assertEqual(len(RULES), 13)
        for style in RULES:
            for other, slot in ((False, 3), (True, 0)):
                with self.subTest(style=style, other=other, slot=slot):
                    live, report, old, uid = rescan(style, True, False, slot=slot, other=other)
                    self.assertNotEqual(old, uid)
                    before = live.track.to_screen()
                    with self.assertRaisesRegex(ValueError, "身份冲突"):
                        live.choose("sell", uid)
                    self.assertEqual(report, {"coreConflicts": {uid: live.style["core"][0]}})
                    self.assertEqual(live.command, {"name": "sell", "uid": uid})
                    self.assertEqual(before, live.track.to_screen())
                    self.assertNotIn("coreGuard", live.row)

    def test_same_rank_spare_keeps_selected_sale_and_withdrawal(self):
        for style in RULES:
            for elite in (False, True):
                for kind in ("sell", "bench"):
                    with self.subTest(style=style, elite=elite, kind=kind):
                        live, report, old, uid = rescan(style, elite, elite, field_elite=elite)
                        self.assertEqual((report, old), ({}, uid))
                        target = live.model_state["self"]["board"][0]["uid"]
                        to = dict(to=dict(area="hand", idx=0)) if kind == "bench" else {}
                        cmd = live.choose(kind, target, **to)
                        self.assertEqual(cmd, decode(live.proposal, live.model_state["self"])[1])
                        self.assertEqual(cmd["uid"], target)
                        self.assertNotIn("coreGuard", live.row)

    def test_relocated_same_rank_card_can_deploy_to_empty_tile(self):
        for style in RULES:
            with self.subTest(style=style):
                live, report, old, uid = rescan(style, False, False)
                self.assertEqual((report, old), ({}, uid))
                own = live.model_state["self"]
                own["deployCap"] += 1
                own["deployField"] = "normal"
                own["deployTiles"]["9,7"] = CHESS[own["hand"][3]["id"]]["position"].lower()
                live.observed = deepcopy(live.model_state)
                to = dict(area="board", row=9, col=7)
                self.assertEqual(live.choose("field", uid, to=to),
                                 dict(name="move", uid=uid, to=to, dir="RIGHT"))
                request = _request(live)
                self.assertEqual((request["sourceIndex"], request["uid"], request["row"], request["col"]),
                                 (3, uid, 9, 7))
                self.assertEqual(live.backend.fielded, {uid})


class EliteGuardTests(unittest.TestCase):
    def test_spare_must_match_id_and_cover_rank(self):
        # Ordinary duplicates and a strong spare must keep their original command.
        for mode in MODES:
            for style in sorted(STYLES):
                for bench in (False, True):
                    for elite, spares, disputed, expected in (
                            (True, [False], False, True),
                            (True, [True], False, False),
                            (False, [False], False, False),
                            (False, [True], False, False),
                            (True, [False, True], False, False),
                            (True, [True], True, True)):
                        with self.subTest(mode=mode, style=style, bench=bench, elite=elite,
                                          spares=spares, disputed=disputed):
                            live = roster(mode, style, elite, spares)
                            own = live.model_state["self"]
                            uid = own["board"][0]["uid"]
                            if bench:
                                live.bench(uid)
                                live.backend.counts["sells"] = 0
                            if disputed:
                                live.core_conflicts = {own["hand"][0]["uid"]: live.style["core"][0]}
                            previous, proposed = deepcopy(live.model_state), deepcopy(live.command)
                            self.assertEqual(protect_core(live), expected)
                            self.assertEqual(live.model_state, previous)
                            self.assertEqual(live.backend.counts["sells"], int(not bench and not expected))
                            self.assertEqual(live.backend.benched, {uid} if bench and not expected else set())
                            if not expected:
                                self.assertEqual(live.command, proposed)
                                self.assertNotIn("coreGuard", live.row)
                                continue
                            self.assertEqual(live.command, {"name": "end"})
                            self.assertEqual(live.row["proposedCommand"], proposed)
                            self.assertEqual(live.row["coreGuard"]["uid"], uid)
                            event = live.receipt()
                            self.assertTrue(observe_core_guard(live, event))
                            self.assertFalse(observe_core_guard(live, event))
                            if live.a.multi:
                                self.assertTrue(_core_evidence(event))

    def test_field_copy_has_the_same_rank_rule(self):
        for mode in MODES:
            for target, backup in ((False, False), (False, True), (True, True), (True, False)):
                with self.subTest(mode=mode, target=target, backup=backup):
                    live = roster(mode, "leithanien", target, [], field_spare=backup)
                    self.assertEqual(protect_core(live), target and not backup)

    def test_weaker_spare_does_not_authorize_unverified_ready(self):
        for mode in MODES:
            live = roster(mode, "leithanien", True, [False])
            live.state.dirty_areas.add("board")
            self.assertFalse(protect_core(live))
            self.assertNotIn("coreGuard", live.row)
            live.guard.check.assert_not_called()

    def test_downgraded_tile_uses_new_tracker_uid(self):
        for mode in MODES:
            for bench in (False, True):
                with self.subTest(mode=mode, bench=bench):
                    live = roster(mode, "leithanien", False, [False])
                    own = live.model_state["self"]
                    target = own["board"][0]
                    name = CHESS[target["id"]]["name"]
                    old = _before_scan(live)
                    # Use unrelated tracker numbers. Only the current tile's UID is disputed.
                    old["track"]["board"]["9,2"].update(card(name, 91, True))
                    before = deepcopy(live.model_state)
                    report = {}
                    _record_conflicts(live, old, live.model_state, report)
                    uid = target["uid"]
                    self.assertEqual(report, {"coreConflicts": {uid: name}})
                    if bench:
                        live.bench(uid)
                    saved = deepcopy(live.command)
                    with self.assertRaisesRegex(ValueError, "身份冲突"):
                        protect_core(live)
                    self.assertEqual(saved, live.command)
                    self.assertEqual(before, live.model_state)
                    live.guard.check.assert_not_called()

    def test_rank_changes_require_a_unique_unchanged_slot(self):
        for case in ("same", "upgrade", "equipment", "otherRound", "duplicateUid", "zeroUid", "otherTile"):
            with self.subTest(case=case):
                live = roster(MODES[1], "court", case == "upgrade", [])
                old, view = _before_scan(live), deepcopy(live.model_state)
                prior = old["track"]["board"]["9,2"]
                prior.update(card(live.style["core"][0], 91, case not in ("same", "upgrade")))
                current = view["self"]["board"][0]
                if case == "equipment":
                    prior["items"] = ["unresolved"]
                elif case == "otherRound":
                    old["state"]["round"] -= 1
                elif case == "duplicateUid":
                    current["uid"] = view["self"]["board"][1]["uid"]
                elif case == "zeroUid":
                    current["uid"] = 0
                elif case == "otherTile":
                    old["track"]["board"]["9,3"].update(card("霜叶", 92))
                self.assertEqual(reconnect_conflicts(old, view, CHESS, live.style), {})


if __name__ == "__main__":
    unittest.main()
