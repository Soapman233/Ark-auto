"""Joint full-hand Ready guard, replayable against the portable bundle without a device."""
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(Path(__file__).resolve().parent), str(BUNDLE / "tools")]
from test_desktop_economy import Replay, example, catalog
from desktop_clock import _AWARDS
from desktop_hand_guard import MIMIC_ITEM, RECRUIT_ITEMS, identify, mimic_unavailable
from desktop_worker import KIT, Report
from harness.core.execution import equipment_execution


PAGER = "chess_item_4_01_e_a"
GRANT = "chess_item_2_02_e_a"


def fill(own):
    """Add distinct, positive test UIDs without replacing an existing card."""
    used = {p["uid"] for k in ("board", "hand", "temp") for p in own[k] if p}
    first = max(used) + 1
    codes = ("1_06", "3_13", "3_15", "2_15", "3_16", "5_07", "2_16", "3_09", "4_07", "2_06")
    for i, card in enumerate(own["hand"]):
        if card is None:
            own["hand"][i] = dict(uid=first+i, kind="chess", id=f"chess_char_{codes[i]}_a", items=[])


class _NativeStub:
    """Stand in for only the device side of flow. Never start Maa or call an input API."""

    def flow(self, action, *, screen_tasks=None, **kw):
        assert action == "ready-battle"
        self.sent += 1
        self.tasker.screen_recognizers.desktop_ready_proof = self.proof
        return dict(submitted=True, startedRound=kw["expected_round"])

    def log(self, row):
        self.rows.append(row)


class Session(Replay, _NativeStub):
    def flow(self, *args, **kwargs):
        # Replay.select uses a synthetic clock starting at zero. Keep its
        # relative deadline in the same time domain through native dispatch.
        with patch("desktop_worker.time.perf_counter", return_value=.5):
            return super().flow(*args, **kwargs)

    def dispatch(self):
        result = self.flow("ready-battle", expected_round=self.state.round)
        self.log(dict(self.row, result=result))


def candidate(seconds=80, item=PAGER, rnd=9, *, target=1, slots=10, mode="joint"):
    view = example(rnd)
    own = view["self"]
    fill(own)
    own["hand"][slots:] = [None]*(10-slots)
    own["temp"][4] = dict(uid=35, kind="item", id=item, items=[])
    alpha = dict(action=dict(kind="equip", item=35, target=target), ok=True, count=7)
    s = Session(view, seconds, alpha)
    s.tasker = NS(screen_recognizers=NS())
    s.rows, s.sent = [], 0
    s.proof = dict(round=rnd, signal="Battle.MultiReadyWaiting", clicks=1, confirmedPrompt=False)
    s.req.update(mode=mode, session="offline")
    s.report = Report(None, s.req)
    s.report.write = Mock()
    if mode == "solo":
        s.a.multi = False
        s.clock = None
    return s


class HandGuardTests(unittest.TestCase):
    def test_use_only_extra_interval_and_preserve_original_command(self):
        for item, base, rnd in ((PAGER, 67, 9), (PAGER, 81, 14), (GRANT, 42, 9), (GRANT, 56, 15)):
            for left in (base, base+.01, base+30, base+30.01):
                with self.subTest(item=item, rnd=rnd, left=left):
                    s = candidate(left, item, rnd)
                    self.assertEqual(s.select(), "ready" if left <= base+30 else "equip")
                    self.assertEqual("handGuard" in s.row, base < left <= base+30)
                    self.assertEqual(s.row["reserveSec"], base+30 if "handGuard" in s.row else base)
                    if "handGuard" in s.row:
                        self.assertEqual(s.row["decisionSource"], "clock")
                        self.assertEqual(s.row["handGuard"]["reason"], "fullHandScan")
                        self.assertEqual(s.row["proposedCommand"], dict(name="equip", itemUid=35, targetUid=1))
                        self.assertEqual(s.row["handGuard"]["scanSec"], 30)
                        self.assertEqual(s.facts["command"], "ready")
                        self.assertIsNone(s.clock._pending)
                        self.assertEqual(s.row["state"], s.model_state)
                        self.assertEqual(s.track.to_screen()["self"]["temp"][4]["id"], item)

    def test_only_recruiting_effects_add_a_hand_rescan(self):
        for item in _AWARDS["rewardItems"] + _AWARDS["grantItems"]:
            with self.subTest(item=item):
                award = item in _AWARDS["rewardItems"]
                s = candidate(70, item, target=9)
                effect = equipment_execution(s.gd.item(item))
                self.assertEqual(effect.reward == "chess", item in RECRUIT_ITEMS)
                expect = effect.reward == "chess" or not award
                self.assertEqual(s.select(), "ready" if expect else "equip")
                self.assertEqual("handGuard" in s.row, expect)
                if expect:
                    self.assertEqual(s.row["handGuard"]["kind"], "equip+award" if award else "equip+grant")
                    self.assertEqual(s.row["handGuard"]["targetUid"], 9)
                else:
                    self.assertIn(effect.reward, ("command", "item"))
                    self.assertEqual(s.row["reserveSec"], 67)
        plain = candidate(20, "chess_item_3_14_e_a")
        self.assertEqual(plain.select(), "equip")
        self.assertEqual(plain.row["reserveSec"], 17.8)

    def test_observed_scan_adjustment_does_not_pay_ready_twice(self):
        s = candidate(103)
        s.clock.observe(dict(decision="prep start", result=dict(boardSource="screen", prepMs=36780, scanMs=34000,
                                                              reads=dict(board=1, temp=1, hand=1))))
        self.assertEqual(s.select(), "ready")
        self.assertEqual(s.row["handGuard"]["scanSec"], 36.8)
        self.assertEqual(s.row["reserveSec"], 103.8)
        self.assertEqual(candidate(103).select(), "equip")

    def test_no_guard_for_solo_ordinary_actions_or_partial_and_unknown_hands(self):
        for s in (candidate(mode="solo"), candidate(slots=0), candidate(slots=9)):
            self.assertEqual(s.select(), "equip")
            self.assertNotIn("handGuard", s.row)
        for action in (dict(kind="refresh"), dict(kind="buy", idx=0), dict(kind="end")):
            s = candidate()
            s.backend.policy.predict.return_value.update(action=action)
            self.assertEqual(s.select(), action["kind"])
            self.assertNotIn("handGuard", s.row)
        for hand in (None, [], [None]*10, [{}]*10, [False]*10, [dict(uid=1, kind="chess", id="a")]*10):
            own = candidate().model_state["self"]
            own.update(hand=hand)
            self.assertIsNone(identify(dict(name="equip", itemUid=35, targetUid=1), own))

    def test_require_trusted_joint_state_ledger_and_item_identity(self):
        for change in (
            lambda s: s.observed["self"].update(canReady=False),
            lambda s: s.model_state["self"].update(canReady=False),
            lambda s: s.observed["self"]["shop"].update(rewardPending=True),
            lambda s: s.observed["match"].update(round=8),
            lambda s: s.facts.update(equipmentReward=True),
            lambda s: s.req.update(mode="solo"),
            lambda s: s.req.update(finishLayoutOnly=True),
            lambda s: setattr(s.state, "holdings_round", 8),
            lambda s: setattr(s.state, "dirty_areas", ["hand"]),
            lambda s: setattr(s.state, "pending_equipment_reward", dict(item=35)),
            lambda s: setattr(s.track.hand[0], "uid", 379),
            lambda s: s.track.board.clear(),
            lambda s: s.model_state["self"]["temp"][4].update(kind="chess"),
            lambda s: s.model_state["self"]["temp"][4].update(uid=99),
            lambda s: s.model_state["self"]["board"][0].update(uid=35),
            lambda s: s.backend.policy.predict.return_value.update(ok=False),
        ):
            s = candidate()
            change(s)
            self.assertEqual(s.select(), "equip")
            self.assertNotIn("handGuard", s.row)
        # The board must be nonempty but need not be at capacity.
        s = candidate()
        s.observed["self"]["deployCap"] = s.model_state["self"]["deployCap"] = 9
        self.assertEqual(s.select(), "ready")
        self.assertIn("handGuard", s.row)

    def test_acknowledgement_single_click_and_status(self):
        s = candidate()
        self.assertEqual(s.select(), "ready")
        s.dispatch()
        self.assertEqual(s.rows[-1]["handGuard"]["status"], "confirmed")
        self.assertEqual(s.report.doc["earlyReady"], 1)
        self.assertEqual(s.report.doc["handGuardReady"], 1)
        with self.assertRaises(RuntimeError):
            s.dispatch()
        with self.assertRaises(RuntimeError):
            s.select()
        self.assertEqual(s.sent, 1)
        self.assertEqual(s.backend.policy.predict.call_count, 1)

    def test_full_mimic_without_a_trackable_recruit_is_separate_from_the_timer(self):
        for left, rnd in ((72.01, 9), (125, 9), (165, 14)):
            s = candidate(left, item=MIMIC_ITEM, target=2, rnd=rnd)
            self.assertEqual(s.select(), "ready")
            self.assertEqual(s.row["decisionSource"], "hand-guard")
            self.assertEqual(s.row["reserveSec"], 56 if rnd == 14 else 42)
            self.assertEqual(s.row["timeLeftSec"], left)
            info = s.row["handGuard"]
            self.assertEqual(info["reason"], "mimicUnavailable")
            self.assertTrue(mimic_unavailable(s.gd, s.model_state["self"], info))
            self.assertIsNone(s.clock._pending)
            s.dispatch()
            self.assertEqual(s.rows[-1]["handGuard"]["status"], "confirmed")
            self.assertEqual(s.report.doc["handGuardReady"], 1)
            self.assertEqual(s.report.doc["earlyReady"], 1)
        narrow = candidate(72, item=MIMIC_ITEM, target=2)
        self.assertEqual(narrow.select(), "ready")
        self.assertEqual(narrow.row["handGuard"]["reason"], "fullHandScan")

    def test_allow_immediate_mimic_merge_and_other_recruitments_with_time(self):
        for s in (candidate(120, item=MIMIC_ITEM, target=1), candidate(120, item=MIMIC_ITEM, target=9),
                  candidate(120, item=MIMIC_ITEM, target=2, slots=9), candidate(120, item=GRANT),
                  candidate(120, item=PAGER)):
            self.assertEqual(s.select(), "equip")
            self.assertNotIn("handGuard", s.row)
            self.assertIsNotNone(s.clock._pending)
        stale = candidate(120, item=MIMIC_ITEM, target=2)
        stale.state.dirty_areas = ["hand"]
        self.assertEqual(stale.select(), "equip")

    def test_missing_proof_never_resubmits_ready_or_equipment(self):
        for broken in (None, "clicks", "round", "signal", "pending"):
            s = candidate()
            s.select()
            if broken == "pending":
                pass  # Even before dispatch a duplicate decision would be unsafe.
            elif broken in ("clicks", "signal"):
                s.proof[broken] = 2 if broken == "clicks" else "unknown"
                s.dispatch()
                self.assertEqual(s.rows[-1]["handGuard"]["status"], "unverified")
            else:
                if broken is None:
                    s.proof = None
                else:
                    s.proof["round"] -= 1
                with self.assertRaises(RuntimeError):
                    s.dispatch()
                s.log(dict(decision="ready unverified", round=9))
                self.assertEqual(s.rows[-1]["interruptedHandGuard"]["status"], "unverified")
            with self.assertRaises(RuntimeError):
                s.select()
            self.assertLessEqual(s.sent, 1)
            self.assertNotIn("handGuardReady", s.report.doc)
            self.assertNotIn("earlyReady", s.report.doc)

    def test_stale_click_or_foreign_receipt_is_not_credited(self):
        for damaged in ("attempt", "proposal", "round", "stage", "reserve"):
            s = candidate(100, item=MIMIC_ITEM, target=2)
            self.assertEqual(s.select(), "ready")
            receipt = s.flow("ready-battle", expected_round=9)
            row = dict(s.row, result=receipt)
            if damaged == "attempt":
                s._ready_attempt = (0, 8)
            elif damaged == "proposal":
                row["proposedCommand"] = dict(row["proposedCommand"], itemUid=36)
            elif damaged == "round":
                row["round"] -= 1
            elif damaged == "stage":
                s.state.stage_id = "act3autochess_m01"
            else:
                row["reserveSec"] += 30
            s.log(row)
            self.assertEqual(s.rows[-1]["handGuard"]["status"], "unverified")
            self.assertNotIn("handGuardReady", s.report.doc)
            with self.assertRaises(RuntimeError):
                s.select()
            self.assertEqual(s.sent, 1)


def _archives():
    logs = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark"
    mu = ROOT / "runs/desktop"
    paths = sorted(logs.glob("game*/decisions.jsonl")) + sorted(mu.glob("joint034-*/live/alpha-ark/game*/decisions.jsonl"))
    cases, source = [], None
    for path in paths:
        prior = []
        for number, line in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
            row = json.loads(line)
            if row.get("decision") != "prep" or "alphaArk" not in row:
                continue
            st, rnd = row["state"], row["round"]
            if not st["config"]["modeId"].startswith("mode_multi_"):
                continue
            act = row["alphaArk"]["action"]
            if act["kind"] == "equip":
                own = st["self"]
                item = next(p for p in own["temp"] if p and p["uid"] == act["item"])
                left = row.get("timeLeftSec")
                # Timeless archives verify only item/hand identity, never a guessed decision time.
                detail = dict(path=path.relative_to(ROOT).as_posix(), line=number, round=rnd, itemId=item["id"],
                              leftSec=left, occupied=sum(p is not None for p in own["hand"]))
                if left is not None:
                    live = Replay(st, left, row["alphaArk"])
                    detail["replayed"] = live.select()
                    detail["guarded"] = "handGuard" in live.row
                cases.append(detail)
                if path.parent.name == "game04" and rnd == 14 and item["id"] == GRANT:
                    source = row, [a for r, a in prior if r == rnd]
            prior.append((rnd, act))
    assert source and len(cases) >= 16
    return cases, source


def _full_view(st, offset):
    """Fill empty slots from this board's singletons and unbanned stock pairs."""
    from harness.planning.rules import Rules
    view = deepcopy(st)
    gd = catalog(st["config"]["modeId"])
    own = view["self"]
    cards = Counter(p["id"] for p in own["board"] + own["hand"] if p)
    singles = [p["id"] for p in own["board"] if cards[p["id"]] == 1 and not gd.is_golden(p["id"])]
    stock = sorted(Rules(gd).pool_initial(st["match"]["disabledBonds"]))
    pool = [k for k in stock if k not in cards and gd.chess(k) and not gd.is_golden(k)
            and gd.tier_of(k) <= own["shop"]["level"]]
    recruits = singles + [k for k in pool[-(offset*3+6):][:3] for _ in range(2)]
    assert len(recruits) == own["hand"].count(None)
    first = max(p["uid"] for k in ("hand", "temp", "board") for p in own[k] if p) + 1
    for i, p in enumerate(own["hand"]):
        if p is None:
            own["hand"][i] = dict(uid=first+i, kind="chess", id=recruits.pop(0), items=[])
    return view


def replay():
    """Recompute an archived AlphaArk decision, then vary the hand and item."""
    from harness.catalog import NEWSIM_VERSION
    from harness.config import settings
    from harness.decision import checkpoint_backend
    from harness.sidecar import Sidecar
    archive, (row, prior) = _archives()
    os.chdir(KIT)
    os.environ["PATH"] = str(KIT / "runtime") + os.pathsep + os.environ["PATH"]
    sys.argv = sys.argv[:1]
    backend = checkpoint_backend(KIT / "models/alpha-ark/econ-v0.3.0")
    sc = Sidecar(str(settings("paths").newsim_engine), version=NEWSIM_VERSION, **backend.engine_options)
    counts = Counter(a["kind"] for a in prior)
    stats = dict(buys=counts["buy"], sells=counts["sell"], refreshes=counts["refresh"], steps=len(prior))

    def predict(view):
        return backend.policy.predict(sc, view, "econ", stats=stats, frozen=bool(counts["freeze"]),
                                      fielded=sorted({a["uid"] for a in prior if a["kind"] == "field"}),
                                      benched=sorted({a["uid"] for a in prior if a["kind"] == "bench"}))

    stress = []
    try:
        native = predict(row["state"])
        assert native["action"] == row["alphaArk"]["action"]
        assert abs(native["probability"] - row["alphaArk"]["probability"]) < 1e-5
        for offset in range(1, 7):
            for item in _AWARDS["grantItems"] + _AWARDS["rewardItems"]:
                view = _full_view(row["state"], offset)
                view["self"]["temp"][4]["id"] = item
                result = predict(view)
                action = result["action"]
                # Boss clock. Exercise the same predicted command inside and outside the extra interval.
                base = 26 + _AWARDS["costs"]["equip+grant" if item in _AWARDS["grantItems"] else "equip+award"]
                probe = dict(offset=offset, item=item, alpha=action, estimates=[])
                for left in (base+15, base+31):
                    live = Replay(view, left, result)
                    command = live.select()
                    detail = live.row.get("handGuard", {})
                    expected = (action["kind"] == "equip" and (item in _AWARDS["grantItems"] or item in RECRUIT_ITEMS))
                    if left == base+15:
                        assert (detail.get("reason") == "fullHandScan") == expected
                    elif detail:
                        assert item == MIMIC_ITEM and detail["reason"] == "mimicUnavailable"
                    probe["estimates"].append(dict(leftSec=left, command=command, reason=detail.get("reason")))
                stress.append(probe)
    finally:
        backend.close()
        sc.close()
    reasons = Counter(p["estimates"][0]["reason"] or "unchanged" for p in stress)
    assert reasons["fullHandScan"] > 0
    return dict(offline=True, archive=archive, reference=dict(action=native["action"], probability=native["probability"]),
                caveat="Recorded joint equipment observations and a separately recomputed PC R14 decision. "
                       "Stress probes fill the hand with stock pairs, replace one item and vary time. "
                       "They do not supply device receipts or demonstrate a match outcome.",
                stressSummary=dict(reasons), stress=stress)


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        print(json.dumps(replay(), ensure_ascii=False, indent=2))
    else:
        unittest.main()
