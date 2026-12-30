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
from harness.core.execution import SaleNotSent, equipment_execution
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


HAMMER = "chess_item_1_01_e_a"


def equip_hammer(live, piece):
    if not equipment_execution(live.gd.item(HAMMER)).attaches:
        raise AssertionError("Expected a persistent equipment item")
    item = live.track._acquire_item(HAMMER)
    source = live.track._loc_by_uid(item.uid)
    if source["area"] != "temp" or source["idx"] >= 5 or not live.track.equip(item.uid, piece.uid):
        raise AssertionError("Expected a visible equipment attachment")
    if [it.id for it in piece.items] != [HAMMER]:
        raise AssertionError("Equipment did not attach")


def rescan(style, prior_elite, current_elite, *, slot=3, other=False, field_elite=False, move_board=False,
           same_tile=False, equipped=False):
    live = roster(MODES[1], style, field_elite, [prior_elite], fixture=JointSelection)
    prepare_joint(live)
    state, own = live.state, live.model_state["self"]
    on_board = move_board or same_tile
    if equipped:
        equip_hammer(live, live.track.board["9,2"] if on_board else live.track.hand[0])
    old = _before_scan(live)
    name = "霜叶" if other else live.style["core"][0]
    cid = card(name, 0, current_elite)["id"]
    hand = [dict(screenSlot=i, status="empty") for i in range(10)]
    hand[slot].update(status="occupied", id=cid, candidateIds=[cid])
    board = [dict(p, facing=p["dir"], candidateIds=[p["id"]]) for p in own["board"]]
    if on_board:
        col = 7 if move_board else 2
        board[0].update(col=col, id=cid, candidateIds=[cid])
        original = old["track"]["hand"][0]["id"]
        hand[0].update(id=original, candidateIds=[original])
        own["deployTiles"][f"9,{col}"] = CHESS[cid]["position"].lower()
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
    if on_board:
        return live, report, old["track"]["board"]["9,2"]["uid"], live.track.board[f"9,{col}"].uid
    return live, report, old["track"]["hand"][0]["uid"], own["hand"][slot]["uid"]


class JointRecoveryTests(unittest.TestCase):
    def scan(self, live, old, observed, *, shop=False):
        own = live.model_state["self"]
        hand = [dict(screenSlot=i, status="empty") for i in range(10)]
        for i, piece in enumerate(observed["hand"]):
            if piece:
                hand[i].update(status="occupied", kind=piece.get("kind", "chess"), id=piece["id"],
                               candidateIds=[piece["id"]])
        board = [dict(row=p["row"], col=p["col"], facing=p["dir"], id=p["id"], candidateIds=[p["id"]])
                 for p in observed["board"]]
        scan = dict(round=live.state.round, hand=hand, board=board, unreadTiles=[],
                    temp=[dict(screenSlot=i, status="empty") for i in range(5)],
                    remaining=own["deployCap"] - len(board))
        result = reconcile_holdings(live.track, scan, deploy_cap=own["deployCap"])
        self.assertTrue(result["applied"])
        own.update(live.track.to_screen(include_overflow=True)["self"])
        own["bonds"] = [dict(b, layers=87) for b in derive_bonds(own["board"], live.gd, own["hand"])]
        live.observed = deepcopy(live.model_state)
        live.facts["holdingsApplied"] = True
        (_rescan_conflicts if shop else _record_conflicts)(live, old, live.observed, result)
        return result

    def summon_scan(self, style, change, outcome):
        live = roster(MODES[1], style, False, [outcome != "upgrade"], fixture=JointSelection)
        prepare_joint(live)
        own = live.model_state["self"]
        core = live.style["core"][0]
        base = card(core, 0)["id"]
        # Same position-compatible non-cores as the original summon reproducer.
        support, replacement = ("折桠", "野鬃") if CHESS[base]["position"] == "MELEE" else ("深靛", "陨星")
        own["board"] = own["board"][:2]
        own["deployCount"] = 2
        for p, name in zip(own["board"], ("渡桥", support)):
            p["id"] = card(name, 0)["id"]
            own["deployTiles"][f'9,{p["col"]}'] = CHESS[p["id"]]["position"].lower()
        if change == "duplicate":
            own["hand"][1] = card("渡桥", 0, True)
        live.track = Track(live.gd)
        live.track.calibrate(live.model_state)
        track = live.track
        equip_hammer(live, track.hand[0])
        if change != "gain":
            track.replenish_summons()
            token = track.hand[9]
            self.assertEqual((token.kind, token.owner, token.count), ("token", track.board["9,2"].uid, 1))
            if change == "unknown":
                token.owner = None  # missing metadata from a synthetic prior ledger
        old = _before_scan(live)
        truth = deepcopy(track, {id(live.gd): live.gd})
        if change == "gain":
            truth.replenish_summons()
        elif change == "loss":
            truth.hand[9] = None
        elif change == "swap":
            truth.hand[0], truth.hand[9] = truth.hand[9], truth.hand[0]
        elif change != "stable":
            truth.hand[4], truth.hand[9] = truth.hand[9], None
        observed = truth.to_screen()["self"]
        if change == "rebind":
            observed["board"][0]["id"] = card("渡桥", 0, True)["id"]
        if outcome == "rename":
            observed["hand"][0]["id"] = card(replacement, 0)["id"]
        elif outcome == "upgrade":
            observed["hand"][0]["id"] = live.gd.golden_id_of(base)
        elif outcome == "twins":
            observed["hand"][0] = None
            observed["hand"][2:4] = [dict(id=base), dict(id=base)]
        result = self.scan(live, old, observed)
        if change == "loss":
            self.assertFalse(any(p and p.kind == "token" for p in track.hand))
        else:
            slot = {"stable": 9, "gain": 9, "swap": 0}.get(change, 4)
            token = track.hand[slot]
            self.assertEqual((token.kind, token.owner), ("token", track.board["9,2"].uid))
            if change != "gain":
                self.assertEqual(token.uid, old["track"]["hand"][9]["uid"])
            if change == "rebind":
                self.assertNotEqual(token.owner, old["track"]["hand"][9]["ownerUid"])
        return live, old, result

    def test_verified_summon_changes_preserve_equipped_core_protection(self):
        for style in RULES:
            for change in ("stable", "move", "gain", "loss"):
                for outcome in ("rename", "same", "upgrade"):
                    with self.subTest(style=style, change=change, outcome=outcome):
                        live, old, result = self.summon_scan(style, change, outcome)
                        uid = live.track.hand[0].uid
                        if outcome == "rename":
                            self.assertNotEqual(uid, old["track"]["hand"][0]["uid"])
                            self.assertFalse(live.track.hand[0].items)
                            with self.assertRaisesRegex(ValueError, "身份冲突"):
                                live.choose("sell", uid)
                            self.assertEqual(result["coreConflicts"], {uid: live.style["core"][0]})
                        else:
                            self.assertNotIn("coreConflicts", result)
                            self.assertEqual(live.choose("sell", uid), dict(name="sell", uid=uid))

    def test_unverified_summon_owner_cannot_prove_unrelated_move(self):
        for change in ("unknown", "duplicate", "rebind"):
            with self.subTest(change=change):
                live, _, result = self.summon_scan("leithanien", change, "rename")
                self.assertNotIn("coreConflicts", result)
                uid = live.track.hand[0].uid
                self.assertEqual(live.choose("sell", uid), dict(name="sell", uid=uid))

    def test_new_summon_without_exactly_one_owner_cannot_commit(self):
        owner = card("渡桥", 0)["id"]
        for count in (0, 2):
            with self.subTest(owners=count):
                live = roster(MODES[1], "leithanien", False, [True], fixture=JointSelection)
                before = live.track.to_screen()
                source = Track(live.gd)
                source.board["9,2"] = source._new("chess", owner)
                source.replenish_summons()
                tid = source.hand[9].id
                hand = [dict(screenSlot=i, status="empty") for i in range(10)]
                for i in range(count):
                    hand[i].update(status="occupied", kind="chess", id=owner, candidateIds=[owner])
                hand[9].update(status="occupied", kind="token", id=tid, candidateIds=[tid])
                scan = dict(round=live.state.round, hand=hand, board=None, temp=None, unreadTiles=[])
                result = reconcile_holdings(live.track, scan, deploy_cap=live.model_state["self"]["deployCap"])
                self.assertFalse(result["applied"])
                self.assertIn("owner unresolved", result["issues"][0])
                self.assertEqual(live.track.to_screen(), before)

    def test_summon_operator_swap_keeps_identified_equipped_operator(self):
        live, old, result = self.summon_scan("leithanien", "swap", "same")
        self.assertNotIn("coreConflicts", result)
        uid = live.track.hand[9].uid
        self.assertEqual(uid, old["track"]["hand"][0]["uid"])
        self.assertEqual([i.id for i in live.track.hand[9].items], [HAMMER])
        self.assertEqual(live.choose("sell", uid), dict(name="sell", uid=uid))

    def test_empty_equipped_slot_disputes_both_new_copies_beside_summon(self):
        for style in RULES:
            for change in ("stable", "move", "gain", "loss"):
                for slot in (2, 3):
                    with self.subTest(style=style, change=change, slot=slot):
                        live, old, result = self.summon_scan(style, change, "twins")
                        original = old["track"]["hand"][0]
                        self.assertTrue(live.gd.is_golden(original["id"]))
                        self.assertEqual(original["items"], [HAMMER])
                        self.assertIsNone(live.track.hand[0])
                        self.assertTrue({"hand:2", "hand:3"}.issubset(result["newPiecesAt"]))
                        pair = [live.track.hand[i] for i in (2, 3)]
                        self.assertEqual(len({p.uid for p in pair}), 2)
                        self.assertEqual({p.id for p in pair}, {live.gd.base_id_of(original["id"])})
                        uid = live.track.hand[slot].uid
                        with self.assertRaisesRegex(ValueError, "身份冲突"):
                            live.choose("sell", uid)
                        expected = {p.uid: live.style["core"][0] for p in pair}
                        self.assertEqual(result["coreConflicts"], expected)
                        self.assertEqual(live.core_conflicts, expected)

    def test_lost_elite_and_new_namesakes_respect_existing_identities(self):
        for style in RULES:
            core = STYLES_BY_ID[style]["core"][0]
            cid = card(core, 0)["id"]
            # Purchases 2/3/4 yield two normals, an elite, or an elite plus a normal.
            # Every subsequent sale proposal starts from a fresh tracker.
            cases = (
                # scenario, purchases, normal slots, disputed slots
                ("vacant", 3, (2, 3), (2, 3)),
                ("located", 3, (9, 3), (9,)),
                ("stableNormal", 4, (8, 3), (3,)),
                ("sameRank", 2, (2, 3), ()),
                ("eliteMoved", 3, (2, 3), ()),
            )
            for case, purchases, slots, disputed in cases:
                for target in slots:
                    with self.subTest(style=style, case=case, target=target):
                        live = roster(MODES[1], style, False, [], fixture=JointSelection)
                        prepare_joint(live)
                        live.model_state["self"]["board"][0]["id"] = card("杰克", 0)["id"]
                        live.track = Track(live.gd)
                        live.track.calibrate(live.model_state)
                        offer = dict(kind="chess", id=cid, sold=False, price=CHESS[cid]["price"])
                        for _ in range(purchases):
                            self.assertTrue(live.track.apply(ACT["BUY"], dict(self=dict(shop=dict(slots=[offer])))))
                        old = _before_scan(live)
                        source = old["track"]["hand"][9]
                        self.assertEqual(live.gd.is_golden(source["id"]), purchases >= 3)
                        observed = live.track.to_screen()["self"]
                        observed["hand"] = [dict(id=cid) if i in slots else None for i in range(10)]
                        if case == "eliteMoved":
                            observed["hand"][6] = dict(id=source["id"])
                        result = self.scan(live, old, observed, shop=True)
                        hand = live.track.hand
                        if case == "stableNormal":
                            self.assertEqual(hand[8].uid, old["track"]["hand"][8]["uid"])
                        elif case == "eliteMoved":
                            self.assertEqual(hand[6].uid, source["uid"])
                        if case == "vacant":
                            self.assertIsNone(hand[9])
                            self.assertEqual(set(result["newPiecesAt"]), {"hand:2", "hand:3"})
                        uid = hand[target].uid
                        if target in disputed:
                            with self.assertRaisesRegex(ValueError, "身份冲突"):
                                live.choose("sell", uid)
                        else:
                            self.assertEqual(live.choose("sell", uid), dict(name="sell", uid=uid))
                        self.assertEqual(result.get("coreConflicts", {}), {hand[i].uid: core for i in disputed})

    def reread(self, style, case, *, elite_spare=False, previous_round=False):
        field = case in ("single", "board", "swap")
        live = roster(MODES[1], style, field or elite_spare, [not field], fixture=JointSelection)
        prepare_joint(live)
        own = live.model_state["self"]
        if case == "single":
            own["board"] = own["board"][:1]
            own["deployCount"] = 1
        elif case in ("board", "swap"):
            own["hand"][1] = dict(kind="chess", id=card("霜叶", 0)["id"])
        elif case == "hand":
            own["board"][1]["id"] = card("霜叶", 0)["id"]
        live.track = Track(live.gd)
        live.track.calibrate(live.model_state)
        if case == "equipped":
            equip_hammer(live, live.track.hand[0])
        old = _before_scan(live)
        if previous_round:
            old["state"]["round"] -= 1
        observed = live.track.to_screen()["self"]
        core = live.style["core"][0]
        target = observed["board" if field else "hand"][0]
        target["id"] = card("霜叶" if case == "equipped" else core, 0)["id"]
        if case in ("board", "swap"):
            observed["hand"][1]["id"] = card("拜松", 0)["id"]
        elif case == "hand":
            observed["board"][1]["id"] = card("拜松", 0)["id"]
        if case == "swap":
            observed["hand"][0]["id"] = card(core, 0, True)["id"]
        result = self.scan(live, old, observed, shop=case in ("single", "equipped"))
        piece = live.track.board["9,2"] if field else live.track.hand[0]
        self.assertEqual(piece.id, target["id"])
        self.assertFalse(piece.items)
        if case != "swap":
            self.assertIn("board:9,2" if field else "hand:0", result["newPiecesAt"])
        return live, result, piece.uid

    def test_disputed_slot_after_full_rescan(self):
        cases = (("single", "sell"), ("single", "bench"), ("board", "sell"),
                 ("board", "bench"), ("hand", "sell"), ("equipped", "sell"))
        for style in RULES:
            for case, kind in cases:
                with self.subTest(style=style, case=case, kind=kind):
                    live, result, uid = self.reread(style, case)
                    idx = live.model_state["self"]["hand"].index(None)
                    to = dict(to=dict(area="hand", idx=idx)) if kind == "bench" else {}
                    with self.assertRaisesRegex(ValueError, "身份冲突"):
                        live.choose(kind, uid, **to)
                    self.assertEqual(result["coreConflicts"], {uid: live.style["core"][0]})
                    self.assertEqual(live.command, decode(live.proposal, live.model_state["self"])[1])

    def test_verified_elite_spare_or_balanced_swap_allows_sale(self):
        for style in RULES:
            for case in ("equipped", "swap"):
                with self.subTest(style=style, case=case):
                    live, result, uid = self.reread(style, case, elite_spare=True)
                    self.assertNotIn("coreConflicts", result)
                    self.assertEqual(live.choose("sell", uid), dict(name="sell", uid=uid))

    def test_previous_round_cannot_prove_a_current_reserve_conflict(self):
        for style in RULES:
            with self.subTest(style=style):
                live, result, uid = self.reread(style, "hand", previous_round=True)
                self.assertNotIn("coreConflicts", result)
                self.assertEqual(live.choose("sell", uid), dict(name="sell", uid=uid))

    def test_identified_operator_moving_into_equipped_slot_keeps_its_uid(self):
        for style in RULES:
            with self.subTest(style=style):
                live = roster(MODES[1], style, False, [True], fixture=JointSelection)
                prepare_joint(live)
                live.track.hand[1] = live.track._new("chess", card("霜叶", 0)["id"])
                equip_hammer(live, live.track.hand[0])
                old = _before_scan(live)
                observed = live.track.to_screen()["self"]
                observed["hand"][0]["id"] = observed["hand"][1]["id"]
                observed["hand"][1]["id"] = card("拜松", 0)["id"]
                result = self.scan(live, old, observed, shop=True)
                self.assertEqual(result["newPiecesAt"], ["hand:1"])
                self.assertNotIn("coreConflicts", result)
                uid = old["track"]["hand"][1]["uid"]
                self.assertEqual(live.track.hand[0].uid, uid)
                self.assertEqual(live.choose("sell", uid), dict(name="sell", uid=uid))

    def test_merge_with_existing_field_elite_keeps_legal_reserve_sale(self):
        for style in RULES:
            with self.subTest(style=style):
                live = roster(MODES[1], style, True, [False, False], fixture=JointSelection)
                prepare_joint(live)
                old = _before_scan(live)
                shadow = Track(live.gd)
                shadow.calibrate(live.track.to_screen())
                cid = live.track.hand[0].id
                offer = dict(kind="chess", id=cid, sold=False, price=CHESS[cid]["price"])
                self.assertTrue(shadow.apply(ACT["BUY"], dict(self=dict(shop=dict(slots=[offer])))))
                result = self.scan(live, old, shadow.to_screen()["self"], shop=True)
                self.assertNotIn("coreConflicts", result)
                merged, = [p for p in live.track.hand if p]
                self.assertEqual(merged.id, live.gd.golden_id_of(cid))
                self.assertEqual(live.choose("sell", merged.uid), dict(name="sell", uid=merged.uid))

    def test_same_slot_and_relocated_reserve_with_other_changes(self):
        for style in RULES:
            core = STYLES_BY_ID[style]["core"][0]
            normal, elite = (card(core, 0, rank)["id"] for rank in (False, True))
            frost, bison = (card(n, 0)["id"] for n in ("霜叶", "拜松"))
            # For each fresh decision, only the disputed destination may block a sale.
            cases = (
                # name, old hand, new hand, equipped slot 8, disputed slot
                ("neighborMoves", {8: elite, 7: frost}, {8: normal, 6: bison}, False, 8),
                ("neighborLeaves", {8: elite, 7: frost}, {8: normal}, False, 8),
                ("neighborArrives", {8: elite}, {8: normal, 7: frost}, False, 8),
                ("neighborShift", {8: elite, 7: frost}, {8: normal, 6: frost}, False, 8),
                ("renameAndMove", {8: elite, 7: frost}, {7: bison, 6: normal}, False, 6),
                ("addedSameName", {8: elite, 7: frost}, {8: normal, 7: bison, 6: normal}, False, 8),
                ("gearShift", {8: elite, 7: frost}, {8: bison, 6: frost}, True, 8),
                ("gearTwinElite", {8: elite, 7: elite}, {8: frost, 7: elite}, True, None),
                ("incomingMove", {8: elite, 7: frost}, {8: frost, 6: bison}, True, None),
                ("promotion", {8: normal, 7: frost}, {8: elite, 6: bison}, False, None),
                ("intactElite", {8: elite, 7: normal}, {8: normal, 6: elite}, False, None),
            )
            for case, before, after, equipped, disputed in cases:
                for slot in after:
                    with self.subTest(style=style, case=case, slot=slot):
                        live = roster(MODES[1], style, False, [], fixture=JointSelection)
                        prepare_joint(live)
                        # No third normal copy on the board when two appear in hand.
                        live.model_state["self"]["board"][0]["id"] = card("杰克", 0)["id"]
                        live.track = Track(live.gd)
                        live.track.calibrate(live.model_state)
                        for i, cid in before.items():
                            live.track.hand[i] = live.track._new("chess", cid)
                        if equipped:
                            equip_hammer(live, live.track.hand[8])
                        old = _before_scan(live)
                        observed = live.track.to_screen()["self"]
                        observed["hand"] = [dict(id=after[i]) if i in after else None for i in range(10)]
                        result = self.scan(live, old, observed, shop=equipped)
                        if case in ("neighborShift", "gearShift", "incomingMove"):
                            dst = 8 if case == "incomingMove" else 6
                            self.assertEqual(live.track.hand[dst].uid, old["track"]["hand"][7]["uid"])
                        uid = live.track.hand[slot].uid
                        if slot == disputed:
                            self.assertIn(f"hand:{slot}", result["newPiecesAt"])
                            with self.assertRaisesRegex(ValueError, "身份冲突"):
                                live.choose("sell", uid)
                            self.assertEqual(result["coreConflicts"], {uid: core})
                        else:
                            self.assertNotIn(uid, result.get("coreConflicts", {}))
                            self.assertEqual(live.choose("sell", uid), dict(name="sell", uid=uid))

    def test_sole_deployment_moves_to_empty_tile_with_or_without_rank_loss(self):
        for style in RULES:
            for current in (False, True):
                for kind in ("sell", "bench"):
                    with self.subTest(style=style, current=current, kind=kind):
                        live = roster(MODES[1], style, True, [], fixture=JointSelection)
                        prepare_joint(live)
                        own = live.model_state["self"]
                        own["board"], own["deployCount"] = own["board"][:1], 1
                        live.track = Track(live.gd)
                        live.track.calibrate(live.model_state)
                        old = _before_scan(live)
                        observed = live.track.to_screen()["self"]
                        core = live.style["core"][0]
                        cid = card(core, 0, current)["id"]
                        own["deployTiles"]["9,7"] = CHESS[cid]["position"].lower()
                        observed["board"][0].update(col=7, id=cid)
                        result = self.scan(live, old, observed, shop=True)
                        uid = live.track.board["9,7"].uid
                        to = dict(to=dict(area="hand", idx=0)) if kind == "bench" else {}
                        if current:
                            self.assertEqual(uid, old["track"]["board"]["9,2"]["uid"])
                            self.assertNotIn("coreConflicts", result)
                            live.choose(kind, uid, **to)
                        else:
                            self.assertEqual(result["newPiecesAt"], ["board:9,7"])
                            with self.assertRaisesRegex(ValueError, "身份冲突"):
                                live.choose(kind, uid, **to)
                            self.assertEqual(result["coreConflicts"], {uid: core})
                        self.assertEqual(live.command, decode(live.proposal, live.model_state["self"])[1])


class JointCopyTests(unittest.TestCase):
    def test_reassigned_pair_during_a_second_mismatch_across_styles(self):
        self.assertEqual(len(RULES), 13)
        for style in RULES:
            core = STYLES_BY_ID[style]["core"][0]
            for count, outcome in ((2, "pair"), (4, "pair"), (6, "pair"), (4, "single"), (4, "elite")):
                for target in ((3, 4) if outcome == "pair" else (3,)):
                    with self.subTest(style=style, purchases=count, outcome=outcome, slot=target):
                        live = self.copies(count, unrelated=True, style=style)
                        old = _before_scan(live)
                        self.assertEqual(sum(live.gd.is_golden(p["id"]) for p in old["track"]["hand"] if p),
                                         count // 3)
                        observed = live.track.to_screen()["self"]
                        hand = observed["hand"] = [None]*10
                        hand[7], hand[3] = card("霜叶", 0), card(core, 0)
                        if outcome != "single":
                            hand[4] = card(core, 0, outcome == "elite")
                        JointRecoveryTests().scan(live, old, observed)
                        uid = live.track.hand[target].uid
                        if count > 2 and outcome == "pair":
                            with self.assertRaisesRegex(ValueError, "身份冲突"):
                                live.choose("sell", uid)
                        else:
                            self.assertEqual(live.choose("sell", uid), dict(name="sell", uid=uid))

    def copies(self, count, *, unrelated=False, deployed=4, style=None):
        live = roster(MODES[1], "leithanien", False, [], fixture=JointSelection)
        prepare_joint(live)
        live.multi_modes = MULTI_MODES
        live.a.start, live.guard.pc = "attach", True
        live.facts["start"], live.req["device"] = "current", "pc"
        live.state.pending_opening = live.state.pending_upgrade_round = None
        live.state.pending_equipment_reward = live.state.pending_mimic_recruit = None
        own = live.model_state["self"]
        own["board"][0].update(card("霜叶", own["board"][0]["uid"]))
        if style:
            live.style = STYLES_BY_ID[style]
            for i, name in enumerate(("杰克", "折桠", "深靛", "陨星")):
                own["board"][i].update(card(name, i+1))
        core = live.style["core"][0] if style else "折光"
        own["board"] = own["board"][:deployed]
        own["deployCount"] = deployed
        own["deployTiles"].update({f'{p["row"]},{p["col"]}': CHESS[p["id"]]["position"].lower()
                                   for p in own["board"]})
        live.track = Track(live.gd)
        live.track.calibrate(live.model_state)
        # Separate simulated acquisitions. The real ledger consumes three copies per elite.
        for name in [core] * count + (["野鬃" if style else "蓝毒"] if unrelated else []):
            cid = card(name, 0)["id"]
            offer = dict(kind="chess", id=cid, sold=False, price=CHESS[cid]["price"])
            self.assertTrue(live.track.apply(ACT["BUY"], dict(self=dict(shop=dict(slots=[offer])))))
        ranks = [live.gd.is_golden(p.id) for p in live.track.hand if p and CHESS[p.id]["name"] == core]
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

    def test_two_reassigned_copies_with_equipped_elite(self):
        for count in (4, 6):
            for target in (3, 4):
                with self.subTest(count=count, target=target):
                    live = self.copies(count)
                    equip_hammer(live, live.track.hand[9])
                    report = self.read_copies(live, (3, 4))
                    self.assertEqual(set(report["newPiecesAt"]), {"hand:3", "hand:4"})
                    self.assertFalse(any(live.track.hand[i].items for i in (3, 4)))
                    with self.assertRaisesRegex(ValueError, "身份冲突.*折光"):
                        live.choose("sell", live.track.hand[target].uid)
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
    def test_equipped_removal_checks_rank_and_preserves_same_name_spare(self):
        for style in RULES:
            for moved in (False, True):
                for prior, current in ((True, False), (True, True), (False, True)):
                    for board, kind in ((False, "sell"), (True, "sell"), (True, "bench")):
                        with self.subTest(style=style, moved=moved, prior=prior, current=current,
                                          board=board, kind=kind):
                            live, report, old, uid = rescan(
                                style, current if board else prior, current, slot=0 if board or not moved else 3,
                                field_elite=prior if board else current, move_board=board and moved,
                                same_tile=board and not moved, equipped=True)
                            piece = live.track._loc_by_uid(uid)["piece"]
                            self.assertEqual([it.id for it in piece.items], [HAMMER] if prior == current else [])
                            self.assertEqual(old == uid, prior == current)
                            to = dict(to=dict(area="hand", idx=1)) if kind == "bench" else {}
                            if prior and not current:
                                with self.assertRaisesRegex(ValueError, "身份冲突"):
                                    live.choose(kind, uid, **to)
                                self.assertEqual(report, {"coreConflicts": {uid: live.style["core"][0]}})
                            else:
                                self.assertEqual(report, {})
                                live.choose(kind, uid, **to)
                            self.assertEqual(live.command, decode(live.proposal, live.model_state["self"])[1])

    def test_equipped_same_rank_relocation_still_allows_deployment(self):
        for style in RULES:
            with self.subTest(style=style):
                live, report, old, uid = rescan(style, True, True, equipped=True)
                self.assertEqual((report, old), ({}, uid))
                self.assertEqual([it.id for it in live.track.hand[3].items], [HAMMER])
                own = live.model_state["self"]
                own["deployCap"] += 1
                own["deployField"] = "normal"
                own["deployTiles"]["9,7"] = CHESS[own["hand"][3]["id"]]["position"].lower()
                live.observed = deepcopy(live.model_state)
                to = dict(area="board", row=9, col=7)
                self.assertEqual(live.choose("field", uid, to=to),
                                 dict(name="move", uid=uid, to=to, dir="RIGHT"))
                self.assertEqual(_request(live)["uid"], uid)

    def test_unchanged_spare_is_independent_of_equipped_board_downgrade(self):
        for style in RULES:
            with self.subTest(style=style):
                live, report, _, uid = rescan(style, False, False, slot=0, field_elite=True,
                                              move_board=True, equipped=True)
                spare = live.track.hand[0].uid
                self.assertNotEqual(spare, uid)
                self.assertNotIn(spare, report.get("coreConflicts", {}))
                self.assertEqual(live.choose("sell", spare), dict(name="sell", uid=spare))

    def test_unrecognized_or_consumable_item_cannot_prove_equipped_downgrade(self):
        coin = "chess_item_1_03_e_a"
        self.assertFalse(equipment_execution(GD.item(coin)).attaches)
        for items in (["unknown"], [coin], [HAMMER, "unknown"]):
            with self.subTest(items=items):
                live = roster(MODES[1], "leithanien", False, [False])
                old = _before_scan(live)
                old["track"]["hand"][0].update(card("折光", 90, True), items=items)
                self.assertEqual(reconnect_conflicts(old, live.model_state, CHESS, live.style), {})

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
