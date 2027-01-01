"""Input-free regression tests for retaining deployed summons on a joint END."""
from collections import deque
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_end_guard as guard

TOKEN = "token_10003_cgbird_bird"
OWNER = "chess_char_4_22_a"
SKIP = "retainedSummons"
DEVICES = (("pc", "mode_multi_abyss"), ("adb", "mode_multi_abyss"))


def fixture(device="pc", mode="mode_multi_abyss"):
    """Independent tracker, observation and projected plan, as at io_end_plan."""
    owner = dict(kind="chess", uid=1, id=OWNER, items=[], boughtRound=5, row=12, col=4, dir="RIGHT")
    partner = dict(kind="chess", uid=2, id="chess_char_5_11_b", items=["gear"], row=11, col=8, dir="LEFT")
    token = dict(kind="token", uid=3, id=TOKEN, count=1, ownerUid=1, items=[], row=10, col=7, dir=None)
    reserve = dict(kind="chess", uid=4, id="chess_char_6_08_a", items=[], boughtRound=7)
    stack = dict(kind="token", uid=5, id=TOKEN, ownerUid=1, count=2, items=[])
    own = dict(board=[owner, partner, token], hand=[reserve] + [None] * 8 + [stack], temp=[None] * 5,
               deployCount=2, deployCap=2, canReady=True, deployField="bossRight")
    st = dict(self=own, config=dict(modeId=mode), match=dict(round=15, stageId="act3autochess_m05"))
    state = NS(round=15, clock_round=15, game=7, mode_id=mode, stage_id=st["match"]["stageId"],
               _deadline=120.0, check_prep_time=Mock(), dirty_areas=[], pending_action=None,
               pending_equipment_reward=None, pending_mimic_recruit=None, reconnecting=False)
    # Projection failure returns the current operators, without swaps or links.
    meta = dict(source="alpha-ark", retained=True, reason="projection rejected",mode="coop",placement="placement-v0.3.0",
                native040=dict(model="econ-v0.4.0", mode="coop", team=False, us=170))
    plan = dict(board=deepcopy([owner, partner]), ops=[], adapterLayout=meta)
    end = NS(rnd=15, stage=state.stage_id, st=st, row=dict(commandId="end-7-15"), plan=plan,
             board=dict(stageId=state.stage_id, deployField="bossRight"), receipts={})
    ledger = deepcopy({area: own[area] for area in ("board", "hand", "temp")})
    track = NS(to_screen=lambda **kw: {"self": deepcopy(ledger)}, deployed_chess_count=lambda: 2,
               _placeable_tokens=lambda cid: [(TOKEN, 3)] if cid == OWNER else [],
               _token_count=lambda uid, tid: 3 if (uid, tid) == (1, TOKEN) else 0)
    return NS(req=dict(mode="joint", device=device), a=NS(multi=True), income_rules=False, style={},
              backend=NS(policy=NS(preparation=NS(links=[]))), guard=NS(check=Mock(), pc=device == "pc"),
              end=end, state=state, track=track, ledger=ledger, save=Mock(), mark_holdings_dirty=Mock(),
              choose_end_layout=Mock(side_effect=AssertionError("must not re-plan a retained summon")))


def roster(live):
    """End.Roster populates these fields after protect, before End.Layout."""
    e = live.end
    e.receipts["sidecar"] = dict(ops=deepcopy(e.plan["ops"]), ms=None)
    e.final = [p for p in e.plan["board"] if p["kind"] == "chess"]
    e.tokens = deque(p for p in e.plan["board"] if p["kind"] == "token")
    e.equipment, e.projected = deque(), []
    return live


def prepare(live):
    guard.protect(live)
    return roster(live)


class RetainedSummons(unittest.TestCase):
    def assert_held(self, live):
        e = live.end
        original = deepcopy(live.ledger)
        self.assertTrue(guard.skip_retained_summons(live))
        self.assertEqual(e.receipts["layout"], dict(actions=[], skipped=SKIP))
        self.assertEqual(e.receipts["rosterUids"], [1, 2])
        self.assertEqual(e.receipts["rosterSource"], "alpha-ark")
        meta = e.receipts["adapterLayout"]
        self.assertIs(meta["retained"], True)
        self.assertEqual((meta["links"], meta["swaps"]), ([], []))
        self.assertFalse(live.backend.policy.preparation.links)
        proof = e.receipts["retainedSummons"]
        self.assertEqual({k: proof[k] for k in ("commandId", "game", "round", "stage", "mode", "before")},
                         dict(commandId=e.row["commandId"], game=7, round=15, stage=e.stage,
                              mode=live.state.mode_id, before=original))
        self.assertNotIn("after", proof)
        self.assertTrue(guard.check_retained(live))
        with self.assertRaises(ValueError):
            guard.check_retained(live, ready=True)
        self.assertIsNone(proof.get("after"))
        # The unchanged temporary inventory is re-read before the tail.
        e.queue = deque()
        self.assertTrue(guard.check_retained(live))
        self.assertTrue(guard.keep_full_tail(live))
        self.assertEqual(e.receipts["tailSkipped"], SKIP)
        self.assertIsNone(proof.get("after"))
        self.assertTrue(guard.check_retained(live, ready=True))
        self.assertEqual(e.receipts["retainedSummons"]["after"], original)
        self.assertIsNot(proof["before"], e.receipts["retainedSummons"]["after"])
        self.assertEqual(set(proof), {"commandId", "game", "round", "stage", "mode", "before", "after"})
        self.assertEqual(live.ledger, original)
        self.assertNotIn("ready", e.receipts)
        self.assertFalse(e.queue)
        live.choose_end_layout.assert_not_called()
        live.mark_holdings_dirty.assert_not_called()
        live.guard.check.assert_called()
        live.state.check_prep_time.assert_called()

    def test_joint_rejection_preserves_board_and_split_stack(self):
        for device, mode in DEVICES:
            for facing in ("RIGHT", None):
                with self.subTest(device=device, facing=facing):
                    live = fixture(device, mode)
                    for p in (live.ledger["board"][0], live.end.st["self"]["board"][0], live.end.plan["board"][0]):
                        p["dir"] = facing
                    prepare(live)
                    live.state._deadline -= 1
                    self.assert_held(live)

    def test_all_summons_on_board_and_free_slots(self):
        live = fixture()
        own = live.end.st["self"]
        own["hand"][-1] = None
        token = own["board"][-1]
        own["board"].extend([dict(token, uid=6, col=6), dict(token, uid=7, col=5)])
        live.ledger.update(board=deepcopy(own["board"]), hand=deepcopy(own["hand"]))
        self.assert_held(prepare(live))

    def test_guarded_swap_is_bound_after_core_protection(self):
        for pending in (True, False):
            with self.subTest(pending=pending):
                live = fixture()
                e = live.end
                meta = e.plan["adapterLayout"]
                del meta["reason"]
                meta.update(retained=False, swaps=[[4, 2]], links=[[1, 4]])
                live.backend.policy.preparation.links = [[1, 4]]
                e.plan["board"][1] = dict(e.st["self"]["hand"][0], row=11, col=8, dir="LEFT")
                if pending:
                    e.row["decisionSource"] = guard.SOURCE
                    live._core_guard = dict(status="pending", action="end", id=e.row["commandId"],
                                            mode=live.state.mode_id, stage=e.stage, round=15, game=7, board=[1, 2])
                with patch.object(guard, "_late_loss", return_value="eliteCore") as loss:
                    prepare(live)
                self.assertEqual(loss.call_count, int(not pending))
                self.assertEqual(meta["endGuard"], "pendingCore" if pending else "eliteCore")
                self.assertEqual(meta["proposedSwaps"], [[4, 2]])
                self.assert_held(live)

    def test_regular_dispatch_not_claimed(self):
        for mode in ("solo", "old", "normal", "handOnly"):
            with self.subTest(mode=mode):
                live = fixture()
                e = live.end
                if mode == "solo":
                    live.req.update(mode="solo")
                    live.a.multi = False
                elif mode == "old":
                    del e.plan["adapterLayout"]["native040"]
                elif mode == "normal":
                    e.plan["adapterLayout"]["retained"] = False
                else:
                    for cards in (e.st["self"], live.ledger):
                        cards["board"].pop()
                        cards["hand"][-1]["count"] = 3
                prepare(live)
                previous = deepcopy(e.receipts)
                self.assertFalse(guard.skip_retained_summons(live))
                self.assertFalse(guard.check_retained(live))
                self.assertFalse(guard.keep_full_tail(live))
                self.assertEqual(e.receipts, previous)

    def test_missing_plan_binding_and_duplicate_dispatch_are_errors(self):
        with self.assertRaises(ValueError):
            guard.skip_retained_summons(roster(fixture()))
        live = prepare(fixture())
        self.assertTrue(guard.skip_retained_summons(live))
        saved = deepcopy(live.end.receipts)
        with self.assertRaises(ValueError):
            guard.skip_retained_summons(live)
        self.assertEqual(live.end.receipts, saved)

    def test_invalid_summon_must_not_fall_through_to_withdrawal(self):
        for fields in (dict(ownerUid=None), dict(ownerUid=True), dict(ownerUid=4), dict(ownerUid=2),
                       dict(count=True), dict(count=0), dict(count=2), dict(id="different"), dict(items=["gear"]),
                       dict(uid=4), dict(uid=-1)):
            with self.subTest(fields=fields):
                live = fixture()
                for cards in (live.ledger, live.end.st["self"]):
                    cards["board"][-1].update(fields)
                with self.assertRaises(ValueError):
                    guard.skip_retained_summons(prepare(live))
                self.assertNotIn("layout", live.end.receipts)

    def test_limits_and_tracker_must_both_prove_the_whole_stack(self):
        for source in ("catalog", "count", "shortStack"):
            with self.subTest(source=source):
                live = fixture()
                if source == "catalog":
                    live.track._placeable_tokens = lambda cid: []
                else:
                    live.track._token_count = lambda uid, tid: 2
                    if source == "shortStack":
                        for cards in (live.ledger, live.end.st["self"]):
                            cards["hand"][-1]["count"] = 1
                with self.assertRaises(ValueError):
                    guard.skip_retained_summons(prepare(live))

    def test_no_retention_on_preexisting_conflict(self):
        for key in ("position", "sidecar", "shortHand", "overflow", "temp", "canReady", "links", "income",
                    "noCommand", "emptyCommand", "sidecarOps", "wrongCount", "deploy", "planOps"):
            with self.subTest(key=key):
                live = fixture()
                e = live.end
                if key == "position":
                    e.plan["board"][0]["col"] += 1
                if key == "links":
                    e.plan["adapterLayout"]["links"] = [[1, 2]]
                if key == "canReady":
                    e.st["self"]["canReady"] = False
                if key == "shortHand":
                    for cards in (e.st["self"], live.ledger):
                        cards["hand"].pop(1)
                if key == "temp":
                    for cards in (e.st["self"], live.ledger):
                        cards["temp"].pop()
                if key == "overflow":
                    live.ledger["temp"].append(dict(uid=27, id="spare", kind="chess", items=[]))
                if key == "income":
                    live.income_rules = True
                if key == "noCommand": del e.row["commandId"]
                if key == "emptyCommand": e.row["commandId"] = "  "
                if key == "wrongCount": e.st["self"]["deployCount"] = 1
                if key == "deploy": live.track.deployed_chess_count = lambda: 1
                if key == "planOps": e.plan["ops"].append(dict(op="sell", uid=2))
                with self.assertRaises(ValueError):
                    prepare(live)
                    if key == "sidecar":
                        del e.receipts["sidecar"]
                    if key == "sidecarOps":
                        del e.receipts["sidecar"]["ops"]
                    guard.skip_retained_summons(live)
                self.assertNotIn("layout", e.receipts)

    def test_binding_cannot_be_lost_or_repurposed_before_layout(self):
        for key in ("detached", "flag", "source", "command", "shift", "game", "mode", "stage", "round",
                    "clock", "extended", "stopped", "expired", "merged", "replacedHand", "temp"):
            with self.subTest(key=key):
                live = prepare(fixture())
                e, state = live.end, live.state
                if key == "detached": del e.joint_roster
                if key == "flag": e.plan["adapterLayout"]["retained"] = False
                if key == "source": e.plan["adapterLayout"].pop("native040")
                if key == "command": e.row["commandId"] = "other"
                if key == "shift": e.final[1]["col"] -= 1
                if key == "game": state.game += 1
                if key == "mode": state.mode_id = "mode_single"
                if key == "stage": state.stage_id = "different"
                if key == "round": state.round -= 1
                if key == "clock": state.clock_round -= 1
                if key == "extended": state._deadline += 1
                if key == "stopped": live.guard.check.side_effect = RuntimeError("stop")
                if key == "expired": state.check_prep_time.side_effect = RuntimeError("expired")
                if key == "merged": live.ledger["board"][0]["id"] = "chess_char_4_22_b"
                if key == "replacedHand": live.ledger["hand"][0]["uid"] = 99
                if key == "temp": live.ledger["temp"][2] = dict(uid=36, id="gear", kind="item")
                with self.assertRaises(RuntimeError if key in ("stopped", "expired") else ValueError):
                    guard.skip_retained_summons(live)
                self.assertNotIn("layout", e.receipts)
                if key in ("merged", "replacedHand", "temp"):
                    live.mark_holdings_dirty.assert_called_once_with("board", "hand", "temp")

    def test_synchronised_identity_drift_does_not_rebind_the_plan(self):
        # Even when the latest reader and state agree, the original request wins.
        for phase in ("layout", "tail", "ready"):
            for field in ("mode", "stage", "round", "side"):
                with self.subTest(phase=phase, field=field):
                    live = prepare(fixture())
                    e, s = live.end, live.state
                    if phase != "layout":
                        self.assertTrue(guard.skip_retained_summons(live))
                    if phase == "ready":
                        self.assertTrue(guard.keep_full_tail(live))
                    if field == "mode":
                        s.mode_id = e.st["config"]["modeId"] = "mode_multi_hard"
                    elif field == "stage":
                        s.stage_id = e.stage = e.st["match"]["stageId"] = "act3autochess_m06"
                        e.board["stageId"] = e.stage
                    elif field == "side":
                        e.st["self"]["deployField"] = e.board["deployField"] = "bossLeft"
                    else:
                        s.round = s.clock_round = e.rnd = e.st["match"]["round"] = 14
                    with self.assertRaises(ValueError):
                        if phase == "layout": guard.skip_retained_summons(live)
                        elif phase == "tail": guard.keep_full_tail(live)
                        else: guard.check_retained(live, ready=True)

    def test_numeric_equality_cannot_replace_an_integer_uid(self):
        for source in ("target", "tracker", "roster", "before"):
            for value in (True, 1.0):
                with self.subTest(source=source, value=value):
                    live = prepare(fixture())
                    e = live.end
                    if source in ("target", "tracker"):
                        piece = e.final[0] if source == "target" else live.ledger["board"][0]
                        piece["uid"] = value
                        with self.assertRaises(ValueError):
                            guard.skip_retained_summons(live)
                    else:
                        self.assertTrue(guard.skip_retained_summons(live))
                        self.assertTrue(guard.keep_full_tail(live))
                        if source == "roster":
                            e.receipts["rosterUids"][0] = value
                        else:
                            e.receipts[SKIP]["before"]["board"][0]["uid"] = value
                        with self.assertRaises(ValueError):
                            guard.check_retained(live, ready=True)

    def test_after_is_written_only_once_by_the_final_gate(self):
        for prewritten in (True, False):
            with self.subTest(prewritten=prewritten):
                live = prepare(fixture())
                self.assertTrue(guard.skip_retained_summons(live))
                self.assertTrue(guard.keep_full_tail(live))
                proof = live.end.receipts[SKIP]
                if prewritten:
                    proof["after"] = deepcopy(proof["before"])
                else:
                    self.assertTrue(guard.check_retained(live, ready=True))
                saved = deepcopy(proof)
                with self.assertRaises(ValueError):
                    guard.check_retained(live, ready=True)
                self.assertEqual(live.end.receipts[SKIP], saved)
                self.assertNotIn("ready", live.end.receipts)

    def test_unsettled_actions_or_mutations_block_every_phase(self):
        for phase in ("layout", "afterTemp", "tail", "ready"):
            for key in ("dirty", "pending", "queue", "equipment", "tokens", "projected", "links", "sidecar",
                        "reconnect", "extended", "replacedOwner", "swaps", "reward", "mimic", "step", "room",
                        "timing", "sold", "withdrawn", "changedHand", "notReady", "emptyPending"):
                with self.subTest(phase=phase, key=key):
                    live = prepare(fixture("adb"))
                    e = live.end
                    if phase != "layout":
                        self.assertTrue(guard.skip_retained_summons(live))
                    if phase == "ready":
                        self.assertTrue(guard.keep_full_tail(live))
                    if key == "dirty": live.state.dirty_areas = ["board"]
                    if key == "pending": live.state.pending_action = dict(action="sell")
                    if key == "emptyPending": live.state.pending_action = {}
                    if key == "reward": live.state.pending_equipment_reward = dict(slot=1)
                    if key == "mimic": live.state.pending_mimic_recruit = dict(slot=3)
                    if key == "step": live.state.layout_step = dict(uid=3)
                    if key == "room": e.room = dict(op="sell", uid=2)
                    if key == "timing": e.receipts["layoutTiming"] = dict(selectedSteps=1)
                    if key == "sold": e.receipts["tail"] = [dict(op="sell", uid=2)]
                    if key == "withdrawn": e.receipts["temp"] = [dict(op="bench", uid=2)]
                    if key == "changedHand":
                        for own in (e.st["self"], live.ledger):
                            own["hand"][0], own["hand"][1] = own["hand"][1], own["hand"][0]
                    if key == "notReady": e.st["self"]["canReady"] = False
                    if key == "queue": e.queue = deque([("sell", 1)])
                    if key == "equipment": e.equipment.append(dict(op="equip"))
                    if key == "tokens": e.tokens.append(dict(uid=3))
                    if key == "projected": e.projected.append(2)
                    if key == "links": live.backend.policy.preparation.links = [[1, 2]]
                    if key == "sidecar": e.receipts["sidecar"]["ops"].append(dict(op="sell", uid=1))
                    if key == "reconnect": live.state.reconnecting = True
                    if key == "extended": live.state._deadline += 1
                    if key == "replacedOwner": live.ledger["board"][-1]["ownerUid"] = 2
                    if key == "swaps": e.plan["adapterLayout"]["swaps"] = [[4, 1]]
                    with self.assertRaises(ValueError):
                        if phase == "layout": guard.skip_retained_summons(live)
                        elif phase == "tail": guard.keep_full_tail(live)
                        else: guard.check_retained(live, ready=phase == "ready")
                    self.assertNotIn("ready", e.receipts)
                    self.assertIsNone(e.receipts.get(SKIP, {}).get("after"))

    def test_tampered_receipt_cannot_be_reused_as_ready(self):
        for key in ("marker", "ids", "proposal", "proof", "ledger", "before", "game", "tail", "ready", "command"):
            with self.subTest(key=key):
                live = prepare(fixture())
                self.assertTrue(guard.skip_retained_summons(live))
                self.assertTrue(guard.keep_full_tail(live))
                e = live.end
                if key == "marker": e.receipts["layout"]["skipped"] = "noFreeSlot"
                if key == "ids": e.receipts["rosterUids"].reverse()
                if key == "proposal": e.receipts["adapterLayout"]["links"] = [[1, 2]]
                if key == "proof": e.receipts.pop(SKIP)
                if key == "ledger": live.ledger["hand"][0]["uid"] += 10
                if key == "before": e.receipts[SKIP]["before"]["board"][0]["id"] = "different"
                if key == "game": e.receipts[SKIP]["game"] += 1
                if key == "tail": e.receipts.pop("tailSkipped")
                if key == "ready": e.receipts["ready"] = dict(submitted=True)
                if key == "command": e.row["commandId"] = "other"
                with self.assertRaises(ValueError):
                    guard.check_retained(live, ready=True)


class RetainedAudit(unittest.TestCase):
    """Round-trip the guard's real receipts, simulating only Ready and the catalog."""
    def row(self, device="pc", mode="mode_multi_abyss"):
        live = prepare(fixture(device, mode))
        self.assertTrue(guard.skip_retained_summons(live))
        self.assertTrue(guard.check_retained(live))
        live.end.queue = deque()
        self.assertTrue(guard.check_retained(live))
        self.assertTrue(guard.keep_full_tail(live))
        self.assertTrue(guard.check_retained(live, ready=True))
        e = live.end
        self.assertNotIn("ready", e.receipts)
        row = dict(e.row, decision="prep", command={"name": "end"}, round=e.rnd,
                   action="end",actionId=0,alphaArk=dict(action=dict(kind="end")),
                   result=e.receipts, state=e.st)
        row["result"]["ready"] = dict(submitted=True)
        return json.loads(json.dumps(row))

    @staticmethod
    def valid(row, game=7, mode="mode_multi_abyss"):
        def limit(cid, tid):
            return 3 if (cid, tid) == (OWNER, TOKEN) else 0
        with patch("desktop_core_guard._summon_limit", side_effect=limit):
            return guard.valid_retained_summons(row, game, mode)

    def test_records_need_an_independent_ready_submission_and_matching_session(self):
        for device, mode in DEVICES:
            with self.subTest(device=device):
                row = self.row(device, mode)
                self.assertTrue(self.valid(row, mode=mode))
                self.assertFalse(self.valid(row, game=8))
                self.assertFalse(self.valid(row, mode="mode_multi_hard"))
                row["result"]["ready"]["submitted"] = False
                self.assertFalse(self.valid(row))
                del row["result"]["ready"]
                self.assertFalse(self.valid(row))

    def test_rejects_partial_proof_and_nonempty_action_logs(self):
        original = self.row()
        for field in ("before", "after", "command", "commandId", "clock", "model", "tail", "hand", "actions",
                      "sidecar", "roster", "token", "temp", "error", "mode", "swaps"):
            with self.subTest(field=field):
                row = deepcopy(original)
                result = row["result"]
                if field in ("before", "after"): del result[SKIP][field]
                if field == "command": row["command"]["name"] = "sell"
                if field == "commandId": row["commandId"] += "-old"
                if field == "clock": result["layoutTiming"] = dict(selectedSteps=1)
                if field == "model": result["adapterLayout"]["native040"]["model"] = "other"
                if field == "tail": del result["tailSkipped"]
                if field == "hand": result[SKIP]["after"]["hand"][0] = None
                if field == "actions": result["layout"]["actions"].append(dict(op="bench", uid=3))
                if field == "sidecar": result["sidecar"]["ops"].append(dict(op="sell", uid=4))
                if field == "roster": result["rosterUids"][0] = True
                if field == "token": result["summons"] = [dict(ownerUid=1)]
                if field == "temp": result["temp"] = [dict(op="sell", uid=1)]
                if field == "error": row["error"] = "cutoff"
                if field == "mode": row["state"]["config"]["modeId"] = "mode_multi_normal"
                if field == "swaps": result["adapterLayout"]["swaps"] = [[4, 1]]
                self.assertFalse(self.valid(row))

    def test_matching_snapshots_still_need_valid_owners_cells_and_counts(self):
        original = self.row()
        for field in ("owner", "amount", "type", "uid", "alias", "tile", "handOnly"):
            with self.subTest(field=field):
                row = deepcopy(original)
                proof = row["result"][SKIP]
                for snapshot in (row["state"]["self"], proof["before"], proof["after"]):
                    token = snapshot["board"][-1]
                    if field == "owner": token["ownerUid"] = 2
                    if field == "amount": token["count"] += 1
                    if field == "type": token["id"] = "foreign"
                    if field == "uid": token["uid"] = 4
                    if field == "alias": token["ownerUid"] = True
                    if field == "tile": token.update(row=12, col=4)
                    if field == "handOnly":
                        snapshot["board"].pop()
                        snapshot["hand"][-1]["count"] = 3
                self.assertFalse(self.valid(row))


if __name__ == "__main__":
    unittest.main()
