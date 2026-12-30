"""No controller, launches, writes or model changes. Replay receipts remain immutable."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve() / "tools"))
from desktop_worker import DesktopLive, KIT, STYLES
from desktop_core_guard import protect_core, observe_core_guard, reconnect_conflicts, _ready_proof, _roster_proof
from desktop_clock import PrepClock
sys.path.insert(0, str(KIT))
from harness.adapters.alpha import AlphaBackend, decode
from harness.catalog import GameData, NEWSIM_CATALOG
from harness.core.actions import action_name
from harness.core.bond_derive import derive_bonds
from harness.core.track import Track


GD = GameData(NEWSIM_CATALOG).for_mode("mode_single_18")
CHESS = GD.raw["chess"]
STYLES_BY_ID = {s["id"]: s for s in json.loads(STYLES.read_text("utf8"))}
ARCHIVE = ROOT / "runs/desktop"
EVENTS = ARCHIVE / "trial10-n18-r8/live/alpha-ark/game00/decisions.jsonl"
CHECKPOINT = ARCHIVE / "trial10-n18-r1/live/alpha-ark/game00/state.json"
JOINT = ARCHIVE / "joint034-live-01-c/live/alpha-ark/game00/decisions.jsonl"


def card(name, uid, golden=False):
    key = next(k for k, x in CHESS.items() if x["name"] == name and bool(x["isGolden"]) == golden)
    return dict(uid=uid, id=key, kind="chess", items=[])


def ready(rnd, joint=True):
    receipt = dict(startedRound=rnd, submitted=True)
    if joint:
        receipt["readyProof"] = dict(round=rnd, signal="Battle.MultiReadyWaiting", clicks=1, confirmedPrompt=False)
    return receipt


def example(name="折光", style="leithanien"):
    preset = STYLES_BY_ID[style]
    names = [name] + [n for n in preset["core"] if n != name][:3]
    board = [dict(card(n, i), row=9, col=i+2, dir="RIGHT") for i, n in enumerate(names, 1)]
    cap = len(names)
    return dict(config=dict(modeId="mode_single_18"), match=dict(round=11, stageId="act3autochess_m11"),
                self=dict(funds=7, hand=[None]*10, temp=[None]*5, board=board, canReady=True,
                          bonds=[dict(bondId=preset["main"], active=True, tier=1, layers=50)],
                          deployCount=cap, deployCap=cap, deployTiles={f"9,{i+3}":"melee" for i in range(cap)},
                          shop=dict(level=4, slots=[], rewardPhase=False)))


class Fixture(DesktopLive):
    policy_action_name = staticmethod(action_name)

    def __init__(self, name="折光", *, row=None, style="leithanien", joint=False):
        self.style, self.gd = STYLES_BY_ID[style], GD
        self.a = NS(multi=joint)
        self.req = {"mode":"joint" if joint else "solo"}
        self.guard = NS(check=Mock())
        self.backend = AlphaBackend(None)
        if row:
            self.row = deepcopy(row)
            self.row.pop("result", None)
        else:
            st = example(name, style)
            if joint:
                st["config"]["modeId"] = "mode_multi_normal"
            act = dict(kind="sell", uid=1)
            code, cmd = decode(act, st["self"])
            self.row = dict(commandId="select", round=11, decision="prep", state=st,
                            actionId=code, command=cmd, action=action_name(code),
                            alphaArk=dict(ok=True, action=act, count=8))
        self.command, self.action = self.row["command"], self.row["actionId"]
        self.model_state = self.row["state"]
        self.observed = deepcopy(self.model_state)
        own, rnd = self.model_state["self"], self.row["round"]
        self.state = NS(game=0, round=rnd, prep_round=rnd, stage_id=self.model_state["match"]["stageId"],
                        mode_id=self.model_state["config"]["modeId"], dirty_areas=set(),
                        _deadline=perf_counter()+90, clock_round=rnd)
        self.backend.turn, self.backend.counts = (0, rnd), dict(sells=1, buys=1, refreshes=7)
        act = self.row.get("alphaArk", {}).get("action", {})
        self.backend.benched = {act["uid"]} if act.get("kind") == "bench" else set()
        self.backend.fielded = set()
        self.facts = dict(screen="preparation", command=self.command["name"])
        self.track = NS(deployed_chess_count=lambda: len(own["board"]),
                        to_screen=lambda **_: {"self":deepcopy(own)})
        if joint:
            self.clock = PrepClock()
            self.row["reserveSec"] = self.clock.reserve(self.command, 90, rnd=rnd, boss=False)

    def receipt(self):
        uids = [p["uid"] for p in self.model_state["self"]["board"]]
        return dict(self.row, result=dict(ready=ready(self.row["round"], self.a.multi),
                    rosterSource="alpha-ark", rosterUids=uids, layout=dict(stageId=self.state.stage_id,
                    round=self.row["round"], board=[dict(uid=i) for i in uids], actions=[]),
                    sidecar=dict(ops=[])))

    def bench(self, uid=1):
        own = self.model_state["self"]
        act = dict(kind="bench", uid=uid, to=dict(area="hand", idx=own["hand"].index(None)))
        self.action, self.command = decode(act, own)
        self.row["alphaArk"]["action"] = act
        self.row.update(actionId=self.action, action="move", command=self.command)
        self.facts.update(command="move")
        self.backend.benched.add(uid)


class GuardTests(unittest.TestCase):
    def test_all_cores_use_native_end_once_without_selling_or_spending(self):
        for key in ("court", "leithanien"):
            for name in STYLES_BY_ID[key]["core"]:
                with self.subTest(style=key, name=name):
                    live = Fixture(name, style=key)
                    before = deepcopy(live.model_state)
                    self.assertTrue(protect_core(live))
                    self.assertEqual(live.command, {"name":"end"})
                    self.assertEqual(live.action, 0)
                    self.assertEqual(live.facts["command"], "end")
                    self.assertEqual(live.row["proposedCommand"], {"name":"sell", "uid":1})
                    self.assertEqual(live.row["decisionSource"], "core-guard")
                    self.assertEqual(live.backend.counts, dict(sells=0, buys=1, refreshes=7))
                    self.assertEqual(live.model_state, before)
                    self.assertFalse(protect_core(live))
                    self.assertFalse(observe_core_guard(live, dict(commandId="else", result={})))
                    event = live.receipt()
                    self.assertTrue(observe_core_guard(live, event))
                    self.assertFalse(observe_core_guard(live, event))
                    self.assertEqual(event["coreGuard"]["status"], "confirmed")
                    self.assertEqual(live.backend.counts["sells"], 0)

    def test_golden_duplicate_and_out_of_scope(self):
        for live in (Fixture("陨星"), Fixture(style="precision")):
            self.assertFalse(protect_core(live))
        for golden in (True, False):
            live = Fixture()
            live.model_state["self"]["hand"][0] = card("折光", 5, golden)
            self.assertFalse(protect_core(live))
            self.assertEqual(live.backend.counts["sells"], 1)
        live = Fixture()
        live.pending_trial = {"id":"committed elsewhere"}
        self.assertFalse(protect_core(live))

    def test_bench_undo_only_the_selected_model_move(self):
        for joint in (True, False):
            live = Fixture(joint=joint)
            live.bench()
            live.backend.benched.add(19)
            before = deepcopy(live.model_state)
            self.assertTrue(protect_core(live))
            self.assertEqual(live.command, {"name": "end"})
            self.assertEqual(live.row["proposedCommand"]["name"], "move")
            self.assertEqual(live.backend.benched, {19})
            self.assertEqual(live.backend.counts["sells"], 1)
            self.assertEqual(live.model_state, before)
            self.assertTrue(observe_core_guard(live, live.receipt()))
        for change in (lambda x: x.backend.benched.clear(), lambda x: x.backend.fielded.add(1),
                       lambda x: x.row["alphaArk"]["action"].update(kind="field"),
                       lambda x: x.command["to"].update(area="board"),
                       lambda x: x.command["to"].update(idx=2),
                       lambda x: x.command["to"].update(idx=False),
                       lambda x: x.model_state["self"]["hand"].__setitem__(9, card("折光", 20))):
            live = Fixture(joint=True)
            live.bench()
            change(live)
            before = deepcopy(live.backend.benched)
            self.assertFalse(protect_core(live))
            self.assertEqual(live.backend.benched, before)
            self.assertEqual(live.command["name"], "move")
        live = Fixture()
        live.bench()
        with self.assertRaisesRegex(ValueError, "身份冲突"):
            protect_core(live, conflicts={1:"霍尔海雅"})

    def test_joint_confirmation_needs_positive_same_round_proof_and_intact_board(self):
        for change in (lambda r: r["ready"].pop("readyProof"),
                       lambda r: r["ready"]["readyProof"].update(signal="Recovery.Notice"),
                       lambda r: r["ready"]["readyProof"].update(round=12),
                       lambda r: r["ready"]["readyProof"].update(clicks=True),
                       lambda r: r["ready"]["readyProof"].update(clicks=2),
                       lambda r: r["ready"]["readyProof"].update(roundSource="leaderTransition"),
                       lambda r: r["layout"].update(round=10),
                       lambda r: r["layout"]["board"][0].update(uid=7),
                       lambda r: r["layout"].update(stageId="other"),
                       lambda r: r.pop("layout")):
            live = Fixture(joint=True)
            self.assertTrue(protect_core(live))
            event = live.receipt()
            change(event["result"])
            self.assertFalse(observe_core_guard(live, event))
            self.assertEqual(event["coreGuard"]["status"], "unverified")
        live = Fixture(joint=True)
        self.assertTrue(protect_core(live))
        event = live.receipt()
        event["result"]["layout"] = dict(skipped="clock", moves=5, actions=[])
        self.assertTrue(observe_core_guard(live, event))

    def test_missing_evidence_does_not_allow_another_sale_or_leak_into_next_round(self):
        for missing in (True, False):
            prior = Fixture(joint=True)
            self.assertTrue(protect_core(prior))
            if not missing:
                event = prior.receipt()
                event["result"]["ready"]["submitted"] = False
                self.assertFalse(observe_core_guard(prior, event))
            live = Fixture(joint=True)
            live._core_guard = prior._core_guard
            with self.assertRaisesRegex(ValueError, "重复执行"):
                protect_core(live)
            live.row["commandId"] = "new"
            with self.assertRaisesRegex(ValueError, "本回合已保护"):
                protect_core(live)
            live.state.round = live.state.prep_round = live.state.clock_round = live.row["round"] = 12
            live.backend.turn = (0, 12)
            live.observed["match"]["round"] = live.model_state["match"]["round"] = 12
            self.assertTrue(protect_core(live))
            self.assertEqual(live.command, {"name": "ready"})
            self.assertFalse(observe_core_guard(live, prior.receipt()))
            self.assertTrue(observe_core_guard(live, dict(live.row, result=ready(12))))

    def test_layout_recovery_may_only_fall_back_once_after_full_rescan(self):
        for mutation in ("clear", "partial", "already_ready"):
            prior = Fixture(joint=True)
            self.assertTrue(protect_core(prior))
            prior._desktop_recovery = (0, 11)
            scan = dict(boardSource="screen", reads=dict(board=True, hand=True, temp=True))
            if mutation == "partial":
                scan["reads"].pop("temp")
            report = dict(reason="layout_picker_missing", continuation="redecide", inputReplayed=False, scan=scan)
            self.assertFalse(observe_core_guard(prior, dict(decision="prep recovery", round=11, result=report)))
            current = Fixture(joint=True)
            current._core_guard = prior._core_guard
            current.row["commandId"] = "after-rescan"
            if mutation == "already_ready":
                current._ready_attempt = (0, 11)
            if mutation != "clear":
                with self.assertRaisesRegex(ValueError, "本回合已保护"):
                    protect_core(current)
                continue
            self.assertTrue(protect_core(current))
            self.assertEqual(current.command, {"name": "ready"})
            self.assertTrue(observe_core_guard(current, dict(current.row, result=ready(11))))

    def test_no_unsafe_end_or_repeated_guard(self):
        for mutate in (
            lambda x: x.model_state["self"].update(deployCap=5),
            lambda x: x.model_state["self"]["bonds"][0].update(active=False),
            lambda x: x.model_state["self"]["bonds"][0].update(tier=2),
            lambda x: x.model_state["self"]["temp"].append(card("镜匠", 11)),
            lambda x: x.model_state["self"]["shop"].update(rewardPending=True),
            lambda x: x.observed["self"].update(canReady=False),
            lambda x: x.observed["match"].update(round=10),
            lambda x: x.state.dirty_areas.add("board"),
            lambda x: x.backend.counts.update(sells=0),
            lambda x: x.row["alphaArk"].update(action=dict(kind="sell", uid=2)),
            lambda x: x.row["alphaArk"].update(count=1),
            lambda x: setattr(x, "_core_guard", {"status":"confirmed", "round":11}),
            lambda x: setattr(x, "_core_guard", {"status":"pending", "round":10}),
        ):
            live = Fixture()
            mutate(live)
            self.assertFalse(protect_core(live))
            self.assertEqual(live.command["name"], "sell")
            self.assertNotIn("coreGuard", live.row)
            live.guard.check.assert_not_called()

    def test_three_cores_only_if_main_tier_lost(self):
        live = Fixture()
        own = live.model_state["self"]
        own["board"][3].update(card("灰喉", 4))
        self.assertTrue(protect_core(live))
        self.assertEqual(live.row["coreGuard"]["reason"], "mainTierLoss")
        live = Fixture()
        live.model_state["self"]["board"][3].update(card("车尔尼", 4))
        self.assertFalse(protect_core(live))
        live.model_state["self"]["board"][2].update(card("艾雅法拉", 3))
        self.assertFalse(protect_core(live))

    def test_full_hand_and_joint_short_budget_use_direct_ready(self):
        for joint in (False, True):
            live = Fixture(joint=joint)
            if joint:
                live.state._deadline = perf_counter()+21
            else:
                live.model_state["self"]["hand"] = [card("灰喉", i+20) for i in range(10)]
            self.assertTrue(protect_core(live))
            self.assertEqual(live.command, {"name":"ready"})
            self.assertIsNone(live.action)
            self.assertTrue(observe_core_guard(live, dict(live.row, result=ready(11, joint))))

    def test_joint_budget_and_clock_priority(self):
        live = Fixture(joint=True)
        self.assertTrue(protect_core(live))
        self.assertIsNone(live.clock._pending)
        for value in (None, float("inf"), perf_counter()-1):
            live = Fixture(joint=True)
            live.state._deadline = value
            self.assertFalse(protect_core(live))
            self.assertEqual(live.command["name"], "sell")
        live = Fixture(joint=True)
        live.replace_command("clock", {"name":"ready"}, None, "ready")
        self.assertFalse(protect_core(live))
        self.assertEqual(live.command, {"name":"ready"})

    def test_tracked_summon_preserves_joint_board_only(self):
        for joint in (True, False):
            live = Fixture(joint=joint)
            live.gd = GD.for_mode(live.state.mode_id)
            live.track._placeable_tokens = Track(live.gd)._placeable_tokens
            own = live.model_state["self"]
            own["board"][3].update(card("温蒂", 4))
            own["hand"][9] = dict(kind="token", uid=5, id="token_10009_weedy_cannon",
                                    ownerUid=4, items=[], count=1)
            own["bonds"] = derive_bonds(own["board"], live.gd, own["hand"])
            live.observed = deepcopy(live.model_state)
            self.assertEqual(protect_core(live), joint)
            self.assertEqual(live.command["name"], "ready" if joint else "sell")
            self.assertEqual(live.model_state, live.observed)

    def test_reassigned_reserve_pair_with_an_unrelated_sale_mismatch(self):
        from desktop_recovery import _before_scan, _record_conflicts
        from harness.core.actions import ACT
        from harness.screen.holdings import reconcile_holdings

        for count in (2, 4, 6):
            for changed in (None, "霜叶"):
                with self.subTest(purchases=count, changed=changed):
                    live = Fixture(joint=True)
                    live.state.mode_id = live.model_state["config"]["modeId"] = "mode_multi_abyss"
                    live.gd = GD.for_mode(live.state.mode_id)
                    own = live.model_state["self"]
                    live.state.band_id = own["bandId"] = "band_bonus"
                    own["board"][0].update(card("杰克", 1))
                    live.track = Track(live.gd)
                    live.track.calibrate(live.model_state)
                    for name in ["折光"] * count + ["蓝毒"]:
                        cid = card(name, 0)["id"]
                        offer = dict(kind="chess", id=cid, sold=False, price=CHESS[cid]["price"])
                        self.assertTrue(live.track.apply(ACT["BUY"], dict(self=dict(shop=dict(slots=[offer])))))
                    before = _before_scan(live)
                    prior = before["track"]["hand"]
                    self.assertEqual(sum(live.gd.is_golden(p["id"]) for p in prior if p), count // 3)
                    hand = [dict(screenSlot=i, status="empty") for i in range(10)]
                    for idx, name in ((3, "折光"), (4, "折光"), (7, changed)):
                        if name:
                            cid = card(name, 0)["id"]
                            hand[idx].update(status="occupied", id=cid, candidateIds=[cid])
                    scan = dict(round=live.state.round, hand=hand, remaining=0, unreadTiles=[],
                                temp=[dict(screenSlot=i, status="empty") for i in range(5)],
                                board=[dict(p, facing=p["dir"], candidateIds=[p["id"]]) for p in own["board"]])
                    report = reconcile_holdings(live.track, scan, deploy_cap=own["deployCap"])
                    self.assertTrue(report["applied"])
                    own.update(live.track.to_screen(include_overflow=True)["self"])
                    live.observed = deepcopy(live.model_state)
                    _record_conflicts(live, before, live.observed, report)
                    uids = [live.track.hand[i].uid for i in (3, 4)]
                    self.assertEqual(report.get("coreConflicts", {}), {u: "折光" for u in uids} if count >= 3 else {})
                    for uid in uids:
                        action = dict(kind="sell", uid=uid)
                        live.action, live.command = decode(action, own)
                        live.row["alphaArk"]["action"] = action
                        live.row.update(actionId=live.action, command=live.command, action=action_name(live.action))
                        if count >= 3:
                            with self.assertRaisesRegex(ValueError, "身份冲突.*折光"):
                                protect_core(live)
                        else:
                            self.assertFalse(protect_core(live))

    def test_rejected_and_missing_receipts_do_not_confirm(self):
        for change in (lambda r: r.update(round=9), lambda r: r.update(decisionSource="clock"),
                       lambda r: r.update(command={"name":"sell"}),
                       lambda r: r["result"]["rosterUids"].pop(),
                       lambda r: r["result"]["ready"].update(submitted=False),
                       lambda r: r["result"]["ready"].update(startedRound=14),
                       lambda r: r["result"]["sidecar"]["ops"].append({"op":"sell"}),
                       lambda r: r["result"].update(tail=[{"op":"sell"}]),
                       lambda r: r.update(decision="stop")):
            live = Fixture()
            protect_core(live)
            event = live.receipt()
            change(event)
            self.assertFalse(observe_core_guard(live, event))
            self.assertFalse(observe_core_guard(live, live.receipt()))
            self.assertNotEqual(live._core_guard["status"], "confirmed")


@unittest.skipUnless(EVENTS.is_file() and CHECKPOINT.is_file(), "N18 trial archive unavailable")
class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = [json.loads(s) for s in EVENTS.read_text("utf8").splitlines()]

    def test_original_sales(self):
        sales = [r for r in self.events if r.get("decision") == "prep"
                 and (r.get("command") or {}).get("name") == "sell"]
        changes = []
        for r in sales:
            live = Fixture(row=r)
            if protect_core(live):
                changes.append((r["round"], r["command"]["uid"], r["result"]["name"]))
                self.assertEqual(live.command, {"name":"end"})
                self.assertEqual(live.model_state["self"]["funds"], 7)
                self.assertEqual(live.row["alphaArk"], r["alphaArk"])
        self.assertEqual(changes, [(11, 5, "折光")])

    def test_r11_bench_counterfactual_and_real_duplicate_withdrawals(self):
        # Use the archived complete R11 board and the native R13 BENCH
        # command shape. R11 actually sold Reflector, it did not bench her.
        sale = next(r for r in self.events if r.get("round") == 11
                    and r.get("command") == {"name": "sell", "uid": 5})
        real = [r for r in self.events if (r.get("alphaArk", {}).get("action") or {}).get("kind") == "bench"]
        self.assertTrue(any(r["round"] == 13 and r["command"]["uid"] == 45 for r in real))
        for row in real:
            live = Fixture(row=row)
            self.assertFalse(protect_core(live))
            self.assertEqual(live.command, row["command"])
        live = Fixture(row=sale)
        live.bench(5)
        self.assertTrue(protect_core(live))
        self.assertEqual(live.command["name"], "end")
        self.assertEqual(live.row["coreGuard"]["name"], "折光")
        self.assertEqual(live.model_state["self"], sale["state"]["self"])
        self.assertNotIn(5, live.backend.benched)

    def test_reconnect_conflicting_hand_sale(self):
        old = json.loads(CHECKPOINT.read_text("utf8"))
        attach = next(r["state"] for r in self.events if r.get("decision") == "prep")
        conflicts = reconnect_conflicts(old, attach, CHESS, STYLES_BY_ID["leithanien"])
        self.assertEqual(conflicts, {4:"霍尔海雅"})
        sell = next(r for r in self.events if r.get("round") == 9
                    and r.get("command") == {"name":"sell", "uid":4})
        live = Fixture(row=sell)
        self.assertFalse(protect_core(live))
        with self.assertRaisesRegex(ValueError, "身份冲突"):
            protect_core(live, conflicts=conflicts)
        live.guard.check.assert_not_called()
        other = deepcopy(attach)
        other["match"]["round"] += 1
        self.assertEqual(reconnect_conflicts(old, other, CHESS, live.style), {})


class JointReplayTests(unittest.TestCase):
    @unittest.skipUnless(JOINT.is_file(), "joint R4-6 archive unavailable")
    def test_archived_joint_roster_does_not_prove_ready_by_itself(self):
        checked = []
        for row in map(json.loads, JOINT.read_text("utf8").splitlines()):
            if row.get("decision") != "prep" or row.get("command", {}).get("name") != "end":
                continue
            view = row["state"]
            guard = dict(mode=view["config"]["modeId"], round=row["round"], stage=view["match"]["stageId"],
                         board=sorted(p["uid"] for p in view["self"]["board"]))
            receipt = row["result"]
            self.assertTrue(_roster_proof(receipt, guard))
            self.assertTrue(receipt["ready"]["submitted"])
            self.assertFalse(_ready_proof(receipt["ready"], guard))
            checked.append(row["round"])
        self.assertEqual(checked, [4, 5, 6])

    @unittest.skipUnless(JOINT.is_file(), "joint R7 archive unavailable")
    def test_standard_r7_summon_hand_counterfactual(self):
        # The recorded R7 action is a BUY. Preserve its exact Weedy, summon,
        # frame, funds and clock. Inject a counterfactual three-core sale.
        row = next(r for r in map(json.loads, JOINT.read_text("utf8").splitlines())
                   if r.get("decision") == "prep" and r["round"] == 7 and
                   any(p and p["kind"] == "token" for p in r["state"]["self"]["hand"]))
        self.assertEqual(row["command"], {"name": "buy", "slot": 2})
        self.assertFalse(protect_core(Fixture(row=row, joint=True)))
        state = row["state"]
        own = state["self"]
        token = own["hand"][9]
        self.assertEqual((token["id"], token["ownerUid"]), ("token_10009_weedy_cannon", 14))
        self.assertEqual(own["board"][-1]["uid"], token["ownerUid"])
        gd = GD.for_mode(state["config"]["modeId"])
        for p, name in zip(own["board"], STYLES_BY_ID["leithanien"]["core"][:3]):
            p.update(card(name, p["uid"]))
        own["bonds"] = derive_bonds(own["board"], gd, own["hand"])
        act = {"kind": "sell", "uid": own["board"][0]["uid"]}
        code, cmd = decode(act, own)
        row.update(commandId="simulated", actionId=code, command=cmd, action=action_name(code),
                   alphaArk={"ok": True, "action": act, "count": 2})

        def scenario():
            live = Fixture(row=row, joint=True)
            live.gd = gd
            live.track._placeable_tokens = Track(gd)._placeable_tokens
            live.state._deadline = perf_counter() + row["timeLeftSec"]
            return live

        live = scenario()
        self.assertTrue(protect_core(live))
        self.assertEqual(live.row["coreGuard"]["reason"], "mainTierLoss")
        self.assertEqual(live.command, {"name": "ready"})
        self.assertEqual(live.model_state["self"]["hand"], own["hand"])
        self.assertEqual(live.backend.counts["sells"], 0)
        self.assertFalse(observe_core_guard(live, dict(live.row, result={"submitted": True, "startedRound": 8})))
        live = scenario()
        self.assertTrue(protect_core(live))
        self.assertTrue(observe_core_guard(live, dict(live.row, result=ready(7))))
        live = scenario()
        live.model_state["self"]["hand"][9] = None
        self.assertTrue(protect_core(live))
        self.assertEqual(live.command, {"name": "end"})
        for patch in (dict(ownerUid=None), dict(ownerUid=8), dict(count=2), dict(count=True),
                      dict(id="unknown"), dict(uid=14), dict(items=["unexpected"]), dict(kind="item")):
            with self.subTest(patch=patch):
                live = scenario()
                live.model_state["self"]["hand"][9].update(patch)
                self.assertFalse(protect_core(live))
                self.assertEqual(live.command, cmd)
                self.assertEqual(live.backend.counts["sells"], 1)
        live = scenario()
        live.model_state["self"]["hand"][8] = dict(token, uid=17)
        self.assertFalse(protect_core(live))
        live = scenario()
        live.observed["self"]["canReady"] = False
        self.assertFalse(protect_core(live))
        live = scenario()
        live.state.pending_upgrade_round = 7
        self.assertFalse(protect_core(live))
        live = scenario()
        live.state.pending_opening = {"modeId": gd.mode_id}
        self.assertFalse(protect_core(live))
        live = scenario()
        live.state._deadline = None
        self.assertFalse(protect_core(live))
        live = scenario()
        ledger = deepcopy(own)
        ledger["hand"][9] = None
        live.track.to_screen = lambda **_: {"self": ledger}
        self.assertFalse(protect_core(live))

    def test_recorded_joint_frames(self):
        logs = sorted((ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark").glob("game0[0-5]/decisions.jsonl"))
        if not logs:
            self.skipTest("joint archive unavailable")
        frames = sales = timed = 0
        changes = []
        for log in logs:
            for line in log.read_text("utf8").splitlines():
                row = json.loads(line)
                if (row.get("decision") != "prep"
                        or row["state"]["config"]["modeId"] != "mode_multi_abyss"):
                    continue
                frames += 1
                sales += int(row["command"]["name"] == "sell")
                seconds = row.get("timeLeftSec")
                timed += int(seconds is not None)
                for style in ("court", "leithanien"):
                    live = Fixture(row=row, style=style, joint=True)
                    live.state._deadline = None if seconds is None else perf_counter()+seconds
                    if protect_core(live):
                        changes.append((log.parent.name, row["round"], style))
        self.assertEqual((frames, sales, timed), (96, 14, 54))
        self.assertEqual(changes, [])


if __name__ == "__main__":
    unittest.main()
