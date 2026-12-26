"""Joint preparation budget checks and read-only replay of archived PC and MuMu logs."""
from collections import defaultdict
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
from desktop_clock import PrepClock
from desktop_policy import should_ready


LOGS = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark"
MUMU = ROOT / "runs/desktop/joint034-live-01-c/live/alpha-ark/game00/decisions.jsonl"


def _ledger(view):
    kit = BUNDLE / ".runtime/ark-full/ArkHarness"
    if str(kit) not in sys.path:
        sys.path.insert(0, str(kit))
    from harness.catalog import NEWSIM_CATALOG, load
    from harness.core.track import Track
    gd = load(NEWSIM_CATALOG).for_mode(view["config"]["modeId"])
    track = Track(gd, legacy_equip_snapshot=False)
    track.calibrate(view)
    return track


def _merge_replay(path):
    """Only use the current observation for classification and later ones to measure cost."""
    rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    measured = []
    for i, row in enumerate(rows):
        command = row.get("command") or {}
        if row.get("decision") != "prep" or command.get("name") != "buy":
            continue
        view, rnd = row["state"], row["round"]
        track = _ledger(view)
        boss = rnd in (track.gd.boss_round, track.gd.hidden_round)
        budget = PrepClock().reserve(command, row.get("timeLeftSec", 90), rnd=rnd, boss=boss,
                                     view=view, track=track)
        next_prep = next((j for j in range(i + 1, len(rows))
                          if rows[j].get("decision") == "prep" and rows[j].get("round") == rnd), None)
        if next_prep is None:
            continue  # No receipt of a following decision, so no duration to score.
        rewards = sum(r["decision"] == "recruitment reward" for r in rows[i+1:next_prep])
        if not rewards:
            assert budget == (38.1 if boss else 24.1)
            continue
        end = rows[next_prep]
        timed = "timeLeftSec" in row and "timeLeftSec" in end
        gap = row["timeLeftSec"] - end["timeLeftSec"] if timed else end["t"] - row["t"]
        measured.append(dict(round=rnd, rewards=rewards, seconds=round(gap, 2), reserve=budget,
                             source="decision" if timed else "receipt"))
    return measured


def _prep(game):
    path = LOGS / f"game{game:02}/decisions.jsonl"
    rows = (json.loads(line) for line in path.read_text(encoding="utf8").splitlines())
    return [r for r in rows if r.get("decision") == "prep"
            and r["state"]["config"]["modeId"] == "mode_multi_abyss"]


def _calibration():
    """Earlier rounds have receipt timestamps, not seconds at decision time."""
    rows = [r for r in _prep(0) if 5 <= r["round"] <= 9]
    samples = defaultdict(list)
    for left, right in zip(rows, rows[1:]):
        if left["round"] != right["round"]:
            continue
        gap = right["t"] - left["t"]
        if right["command"]["name"] == "end":
            layout = right["result"]["layout"]
            samples["end"].append(gap - layout["totalMs"] / 1000)
            for i, step in enumerate(layout["actions"]):
                samples["first" if not i else "step"].append(step["ms"] / 1000)
        else:
            samples[left["command"]["name"]].append(gap)
            samples["all"].append(gap)
    return {k: {"n": len(v), "p80": math.ceil(sorted(v)[math.ceil(.8 * len(v)) - 1] * 10) / 10}
            for k, v in samples.items()}


def replay():
    """Score each observed state independently. Never invent post-intervention states."""
    result = dict(calibration=_calibration(), timed=0, nextObserved=0,
                  oldWouldStartAcrossFloor=0, newWouldStartAcrossFloor=0, extraCautions=0,
                  rounds={}, layouts=[])
    for game in (2, 3, 4, 5):
        clock = PrepClock()
        prior = None
        for row in _prep(game):
            left = row.get("timeLeftSec")
            if left is None:
                prior = None
                clock.clear_pending()
                continue
            result["timed"] += 1
            rnd = row["round"]
            config, own = row["state"]["config"], row["state"]["self"]
            boss = rnd in (config.get("bossRound"), config.get("hiddenRound"))
            floor = 26 if boss else 12
            deployed = any(c and c.get("kind") == "chess" for c in own.get("board", ()))
            can = bool(own.get("canReady"))
            command = row.get("proposedCommand") if row.get("decisionSource") == "clock" else row["command"]
            old = should_ready(command, left, deployed=deployed, can_ready=can, boss=boss)
            budget = clock.reserve(command, left, rnd=rnd, boss=boss,
                                   view=row["state"], track=_ledger(row["state"]))
            new = can and deployed and command["name"] != "ready" and left <= budget
            first = result["rounds"].setdefault(str(rnd), dict(old=None, adaptive=None))
            if old and not first["old"]:
                first["old"] = dict(seconds=left, action=command["name"])
            if new and not first["adaptive"]:
                first["adaptive"] = dict(seconds=left, action=command["name"], budget=budget)
            # Evaluate the previous action only after this next timestamp is known.
            if prior and prior[0] == rnd and prior[1] > floor:
                result["nextObserved"] += 1
                result["oldWouldStartAcrossFloor"] += int(not prior[2] and left <= floor)
                result["newWouldStartAcrossFloor"] += int(not prior[3] and left <= floor)
                result["extraCautions"] += int(not prior[2] and prior[3] and left > floor)
            prior = (rnd, left, old, new)
            if command["name"] == "end":
                layout = row["result"].get("layout") or {}
                count = len(layout.get("actions") or ())
                if count:
                    result["layouts"].append(dict(round=rnd, steps=count, endDecisionLeft=left,
                                                  layoutMs=layout["totalMs"],
                                                  old=round(8 + 3.1 * count, 1),
                                                  adaptive=clock.layout_reserve(count, boss=boss)))
            # Keep the observed trajectory even after counterfactual early ready.
            clock.observe(row)
    result["mergePurchases"] = dict(pc=[p for game in (0, 2, 3, 4, 5)
                                        for p in _merge_replay(LOGS / f"game{game:02}/decisions.jsonl")],
                                    mumu=_merge_replay(MUMU) if MUMU.is_file() else [])
    return result


class ClockTests(unittest.TestCase):
    def test_recovery_reserve_counts_only_full_successful_scans(self):
        c = PrepClock()
        sample = dict(prepMs=33160, scanMs=27361, boardSource="screen",
                      reads=dict.fromkeys(("hand", "temp", "board"), "initial calibration"))
        for invalid in (dict(scanMs=33161), dict(scanMs=True), dict(prepMs=float("inf")),
                        dict(boardSource="cached"), dict(applied=False), dict(reads={"board": "only"})):
            c.observe(dict(decision="prep start", result={**sample, **invalid}))
        self.assertEqual(c.recovery_reserve(boss=False), 42)
        c.observe(dict(decision="prep start", result=sample))
        self.assertEqual(c.recovery_reserve(boss=False), 45.2)
        self.assertEqual(c.recovery_reserve(boss=True), 59.2)
        self.assertEqual(c.reserve({"name": "buy"}, 40, rnd=10, boss=False), 24.1)
        for _ in range(12):
            c.observe(dict(decision="prep start", result={**sample, "prepMs": 28000}))
        self.assertEqual(c.recovery_reserve(boss=False), 42)

    def test_joint_live_decision_on_mumu_reward_frame(self):
        if not MUMU.is_file():
            self.skipTest("Local MuMu replay unavailable")
        from desktop_worker import DesktopLive
        rows = [json.loads(line) for line in MUMU.read_text(encoding="utf8").splitlines()]
        sample = next(r for r in rows if r.get("round") == 5 and r.get("timeLeftSec") == 68.23)
        self.assertEqual(sample["command"], dict(name="buy", slot=3))
        track = _ledger(sample["state"])
        from harness.core.actions import ACT, action_name

        class RecordedProposal:
            policy_action_name = staticmethod(action_name)

            def io_decide(self):
                self.command = dict(name="buy", slot=self.slot)
                self.action = ACT["BUY"] + self.slot
                self.row = dict(decision="prep", command=self.command, action=action_name(self.action))

        class Offline(DesktopLive, RecordedProposal):
            pass

        def select(slot, left):
            # Actual R5 offers: 深靛 and 镜匠 both cost 2. The latter would
            # merge with two owned copies. Only the proposal and time vary.
            live = Offline()
            live.model_state = live.observed = deepcopy(sample["state"])
            live.track, live.gd = track, track.gd
            live.slot, live.guard, live.clock = slot, Mock(), PrepClock()
            live.state = SimpleNamespace(round=5, clock_round=5, _deadline=left,
                                         dirty_areas=set(), shop_level_uncertain=False, sold_bases=[])
            live.a, live.req = SimpleNamespace(multi=True), dict(mode="joint")
            live.style = dict(id="fixture", status="rules", core=["镜匠"])
            live._shop_open, live.facts = True, {}
            with patch("desktop_clock.time.perf_counter", return_value=0):
                live.io_decide()
            return live

        self.assertEqual(select(3, 68.23).command, sample["command"])
        timed = select(3, 30)
        self.assertEqual(timed.command, {"name": "ready"})
        self.assertEqual((timed.row["reserveSec"], timed.row["decisionSource"]), (50.8, "clock"))
        self.assertEqual(select(1, 24.1).command, {"name": "ready"})
        for seconds in (30, 39, 50.8):
            regular = select(1, seconds)
            self.assertEqual(regular.command, {"name": "buy", "slot": 1})
            self.assertEqual(regular.row["reserveSec"], 24.1)
            self.assertEqual(regular.row["preferredReserveSec"], 50.8)
            self.assertEqual(regular.row["preferenceSkipped"], "merge_budget")
            self.assertIsNone(regular._biased_round)
        merged = select(1, 50.9)
        self.assertEqual(merged.command, sample["command"])
        self.assertEqual(merged.row["decisionSource"], "style")
        self.assertEqual(merged.row["reserveSec"], 50.8)
        self.assertEqual(merged._biased_round, 5)

    def test_triple_purchase_uses_an_independent_reserve(self):
        c, track = PrepClock(), Mock()
        track._completes_chess_merge.side_effect = lambda cid: cid == "third"
        view = {"self": {"shop": {"slots": [
            dict(kind="chess", id="first", sold=False), dict(kind="chess", id="third", sold=False),
            dict(kind="item", id="gear", sold=False), dict(kind="chess", id="sold", sold=True)]}}}

        def purchase(slot, left, boss=False):
            return c.reserve(dict(name="buy", slot=slot), left, rnd=14 if boss else 10,
                             boss=boss, view=view, track=track)

        # 30 s looks safe for an ordinary buy but the measured 21.49 s
        # reward chain would leave 8.51 s, already below the 12 s floor.
        self.assertEqual(purchase(0, 30), 24.1)
        self.assertEqual(c.buy_reserve(1, view, boss=False, track=track), 39)
        self.assertEqual(c.buy_reserve(2, view, boss=False, track=track), 24.1)
        for i in (3, -1, 4, None, False):
            self.assertIsNone(c.buy_reserve(i, view, boss=False, track=track))
        c.observe(dict(decision="prep", decisionSource="style", command=dict(name="buy", slot=1)))
        self.assertEqual(purchase(0, 8.51), 24.1)
        self.assertEqual(purchase(1, 89), 39)
        c.observe(dict(decision="recruitment reward"))
        self.assertEqual(purchase(0, 60.3), 24.1)
        self.assertEqual(purchase(1, 58.3), 40.7)
        self.assertEqual(purchase(1, 50, boss=True), 54.7)
        self.assertEqual(purchase(2, 47, boss=True), 38.1)

    def test_joint_charge_matches_complete_archived_merge_purchases(self):
        paths = [LOGS / f"game{game:02}/decisions.jsonl" for game in (0, 2, 3, 4, 5)]
        if not all(p.is_file() for p in (*paths, MUMU)):
            self.skipTest("Local multiplayer archive unavailable")
        pc = [r for path in paths for r in _merge_replay(path)]
        mumu = _merge_replay(MUMU)
        # PC has band_bonus and another pair. Both complete MuMu chains
        # start with two more distinct pairs besides the purchased card.
        self.assertEqual([(p["seconds"], p["reserve"]) for p in pc],
                         [(26.92, 50.8), (21.49, 50.8), (20.31, 64.8), (19.44, 64.8)])
        self.assertEqual([(p["seconds"], p["reserve"]) for p in mumu], [(8.56, 50.8), (10.68, 50.8)])
        self.assertEqual(pc[0]["source"], "receipt")
        self.assertTrue(all(p["source"] == "decision" for p in pc[1:]+mumu))

    def test_never_less_than_ready_floor(self):
        for boss, floor in ((False, 12), (True, 26)):
            for name in ("ready", "move", "buy", "sell", "refresh", "end", "other"):
                c = PrepClock()
                cmd = {"name": name, "to": {"area": "board"}}
                self.assertGreaterEqual(c.reserve(cmd, floor, rnd=5, boss=boss), floor)
            self.assertGreaterEqual(PrepClock().layout_reserve(0, boss=boss), floor)

    def test_paid_shop_and_holdings_waits_follow_the_action(self):
        c = PrepClock()
        buy = {"name": "buy"}
        self.assertEqual(c.reserve(buy, 61, rnd=5, boss=False), 24.1)
        c.observe(dict(decision="prep", command=buy, result={"submitted": True}))
        for event in ("recruitment reward", "holdings refresh"):
            c.observe(dict(decision=event))
        self.assertEqual(c.reserve({"name": "refresh"}, 39.51, rnd=5, boss=False), 16.5)
        self.assertEqual(c.reserve(buy, 30, rnd=5, boss=False), 33.5)
        self.assertEqual(c.reserve(buy, 90, rnd=6, boss=False), 33.5)
        self.assertEqual(c.reserve(buy, 170, rnd=14, boss=True), 47.5)

    def test_pending_expires_at_boundaries_and_rejected_commands(self):
        for event in ({"decision": "stop"}, {"decision": "prep cutoff"},
                      {"decision": "starting battle"}, {"decision": "match attached"},
                      {"decision": "prep", "result": {"submitted": False}},
                      {"decision": "prep", "decisionSource": "clock"}):
            c = PrepClock()
            c.reserve({"name": "move"}, 70, rnd=6, boss=False)
            c.observe(event)
            self.assertEqual(c.reserve({"name": "move"}, 40, rnd=6, boss=False), 15.5)
        c = PrepClock()
        c.reserve({"name": "move"}, 70, rnd=6, boss=False)
        self.assertEqual(c.reserve({"name": "move"}, 40, rnd=7, boss=False), 15.5)
        c.clear_pending()
        self.assertEqual(c.reserve({"name": "move"}, 15, rnd=7, boss=False), 15.5)

    def test_missing_deadline_and_outlier_window(self):
        c = PrepClock()
        for seconds in (None, float("inf"), float("nan")):
            self.assertEqual(c.reserve({"name": "sell"}, seconds, rnd=4, boss=True), 26)
        c.reserve({"name": "sell"}, 145, rnd=4, boss=False)
        self.assertEqual(c.reserve({"name": "sell"}, 100, rnd=4, boss=False), 42)
        for n in range(12):
            reserve = c.reserve({"name": "sell"}, 95 - 5 * n, rnd=4, boss=False)
        self.assertEqual(reserve, 18.2)

    def test_layout_uses_first_and_following_steps_separately(self):
        c = PrepClock()
        self.assertEqual(c.layout_reserve(10, boss=False), 43.9)
        self.assertEqual(c.layout_reserve(10, boss=True), 57.9)
        data = dict(actions=[{"ms": 5411}, {"ms": 3901}, {"ms": 10}])
        c.observe(dict(decision="prep", result={"layout": dict(data, skipped="clock")}))
        self.assertEqual(c.layout_reserve(2, boss=False), 19.1)
        c.observe(dict(decision="prep", result={"layout": data}))
        self.assertEqual(c.layout_reserve(2, boss=False), 21.5)
        self.assertEqual(c.layout_reserve(2, boss=True), 35.5)

    def test_reference_match(self):
        if not all((LOGS / f"game{i:02}/decisions.jsonl").is_file() for i in (0, 2, 3, 4, 5)):
            self.skipTest("Local joint replay unavailable")
        data = replay()
        if not data["rounds"].get("10", {}).get("old") or data["rounds"]["10"]["old"]["seconds"] != 9.75:
            self.skipTest("Local logs are for a different match")
        self.assertEqual(data["calibration"]["all"], {"n": 34, "p80": 5.9})
        self.assertEqual((data["timed"], data["nextObserved"]), (54, 50))
        self.assertEqual((data["oldWouldStartAcrossFloor"], data["newWouldStartAcrossFloor"]), (2, 0))
        self.assertEqual(data["extraCautions"], 1)
        self.assertEqual(data["rounds"]["10"]["adaptive"]["seconds"], 21.43)
        self.assertEqual(data["rounds"]["14"]["adaptive"]["seconds"], 30.29)


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        print(json.dumps(replay(), ensure_ascii=False, indent=2))
    else:
        unittest.main()
