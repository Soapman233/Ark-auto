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


class PcAttachTests(unittest.TestCase):
    """The first PC shop must belong to the HUD that authorized attachment."""

    def test_pc_deadline_before_roster_navigation_with_fresh_game_state(self):
        from desktop_worker import DesktopLive

        class Native:
            def io_snapshot(self):
                self._snapshot_at = 100
                self.facts = dict(start="attach", screen="preparation")

            def io_attach_roster(self, entry):
                self.navigation(entry)

        class Offline(DesktopLive, Native):
            pass

        for seconds, deadline in ((0, None), (5, None), (8, None), (9, 109), (True, None),
                                  (66, None), (60, 120), (None, 112)):
            app = Offline()
            app.guard, app.navigation = Mock(), Mock()
            app.req = dict(device="pc", mode="joint", round=1, commander="a",
                           clientVersion="0.9.9", pcProbeTick=100000, pcProbeSeconds=20)
            app.multi_modes = {"mode_multi_abyss"}
            app.reader = SimpleNamespace(mode_records={"mode_multi_abyss":{"rounds":{"1":{"prepTime":65}}}})
            app.command_band = Mock(return_value="a")
            app.read_observation = Mock(return_value=dict(config=dict(modeId="mode_multi_abyss"),
                                                          match=dict(round=1)))
            app._observation = dict(screen="preparation", round=1, canReady=True, prepSeconds=seconds)

            def reread():
                app._observation["prepSeconds"] = 12
                return "preparation"

            app.observe = Mock(side_effect=reread)
            with self.subTest(seconds=seconds), patch("desktop_phase_watch.verify_waiting"), \
                    patch("desktop_worker._pc_ticks", return_value=103000), \
                    patch("desktop_worker.time.perf_counter", return_value=103) as now:
                if deadline is None:
                    with self.assertRaises(ValueError):
                        app.io_snapshot()
                    app.navigation.assert_not_called()
                    app.observe.assert_not_called()
                    continue
                app.io_snapshot()
                self.assertEqual(app.observe.call_count, int(seconds is None))
                self.assertEqual(app._pc_probe_deadline, deadline)
                app.state = SimpleNamespace()
                now.return_value = deadline - 5
                with self.assertRaisesRegex(ValueError, "阵容读取"):
                    app.io_attach_roster("Screen.ReadRoster")
                app.navigation.assert_not_called()
                now.return_value = deadline - 5.001
                app.io_attach_roster("Screen.ReadRoster")
                app.navigation.assert_called_once_with("Screen.ReadRoster")

    def attached(self, device="pc", *, probe=None, expected=110):
        from desktop_worker import DesktopLive

        class Native:
            def start_prep_timer(self, rnd, entered, remaining=None):
                self.armed.append(rnd)
                end = entered + (65 if remaining is None else remaining)
                if self.state.clock_round == rnd and self.state._deadline is not None:
                    end = min(end, self.state._deadline)
                self.state.clock_round, self.state._deadline = rnd, end

            def io_attach_info(self):
                return "info"

            def io_shop_entry(self, entry):
                return self.opened(entry)

            def read_observation(self, **kwargs):
                return self.reader_mock()

        class Offline(DesktopLive, Native):
            pass

        app = Offline()
        app.req, app.guard, app.clock = dict(device=device, mode="joint"), Mock(), PrepClock()
        if probe is not None:
            app.req.update(probe)
        app.gd = SimpleNamespace(mode=dict(rounds={"1": dict(prepTime=65), "2": dict(prepTime=65)}))
        app.state = SimpleNamespace(game=0, round=1, mode_id="mode_multi_abyss", stage_id="stage",
                                    reconnecting=False, clock_round=None, _deadline=None, check_prep_time=Mock())
        app.armed, app.opened, app._snapshot_at = [], Mock(), 100
        app._observation = dict(screen="preparation", canReady=True, round=1, prepSeconds=10)
        app.reader_mock = Mock(return_value={"match": dict(round=1, stageId="stage"),
                                             "self": dict(canReady=True), "config": dict(modeId="mode_multi_abyss")})
        with patch("desktop_worker.time.perf_counter", return_value=101):
            self.assertEqual(app.io_attach_info(), "info")
        self.assertAlmostEqual(app.prep_deadline(), expected)
        return app

    def test_pc_probe_binds_the_desktop_and_native_clock(self):
        probe = dict(round=1, clientVersion="0.9.0", pcProbeTick=100000, pcProbeSeconds=10)
        with patch("desktop_worker._pc_ticks", return_value=104999):
            app = self.attached(probe=probe, expected=106.001)
            app.start_prep_timer(1, 102, 60)
            self.assertAlmostEqual(app.prep_deadline(), 106.001)
            self.attached(probe=probe | dict(pcProbeSeconds=30))
            self.attached("adb", probe=dict(clientVersion="0.9.0"))
            self.attached(probe=dict(clientVersion="0.8.9"))
        with patch("desktop_worker._pc_ticks", return_value=2**34+104999):
            self.attached(probe=probe | dict(pcProbeTick=2**34+100000), expected=106.001)
        for ticks in (99999, 105000, 105001, 112000, 190001):
            with self.subTest(ticks=ticks), patch("desktop_worker._pc_ticks", return_value=ticks):
                with self.assertRaisesRegex(ValueError, "预检读秒已过期"):
                    self.attached(probe=probe)

    def test_pc_probe_cannot_use_another_round_or_partial_fields(self):
        probe = dict(round=1, clientVersion="v0.9.0", pcProbeTick=100000, pcProbeSeconds=10)
        invalid = [dict(clientVersion="0.9.0"), dict(clientVersion="0.10.0")]
        for key, values in (("round", (2, True, 1.0)), ("pcProbeTick", (0, False, 100000.0)),
                            ("pcProbeSeconds", (5, 216, True, 10.0, "10"))):
            invalid.append({k:v for k,v in probe.items() if k!=key})
            invalid.extend(probe | {key:value} for value in values)
        for params in invalid:
            with self.subTest(params=params), self.assertRaisesRegex(ValueError, "预检读秒"):
                self.attached(probe=params)

    def test_pc_panel_uses_preflight_only_during_attachment(self):
        import desktop_operator_details as details
        app = SimpleNamespace(facts={"start":"attach"}, _pc_probe_deadline=108)
        self.assertEqual(details._Check(app, None).deadline, 108)
        app.facts["start"] = "current"
        self.assertTrue(math.isinf(details._Check(app, None).deadline))

    def test_conflicting_hud_cannot_rearm_or_open_shop(self):
        for rnd in (2, True, 1.0, None):
            with self.subTest(rnd=rnd):
                app = self.attached()
                app._observation.update(round=rnd, prepSeconds=4)
                with self.assertRaisesRegex(RuntimeError, "PC 接管"):
                    app.start_prep_timer(rnd, 102, 4)
                with self.assertRaisesRegex(RuntimeError, "PC 接管"):
                    app.io_shop_entry("Shop.EnterExpanded")
                self.assertEqual((app.armed, app.state.clock_round, app.prep_deadline()), ([1], 1, 110))
                app.opened.assert_not_called()

    def test_pc_identity_is_checked_on_three_reads_and_released_only_on_success(self):
        app = self.attached()
        app._pc_probe_deadline = 110
        app.reader, app.facts, app.reverse = object(), {"start":"attach"}, None
        with patch("desktop_pc_stage.verify_identity") as verify:
            for i, entry in enumerate(("ReadScreen", "Screen.ReadRoster"), 1):
                app.read_observation(entry=entry)
                self.assertEqual(verify.call_count, i)
                verify.assert_called_with(app.reader, app.req)
                self.assertEqual(verify.return_value.__exit__.call_count, i)
            app.facts["start"] = "current"
            app.read_observation()
            self.assertEqual(verify.call_count, 2)
            verify.return_value.__enter__.side_effect = ValueError("地图不符")
            with self.assertRaisesRegex(ValueError, "地图不符"):
                app.read_observation(entry="Screen.ReadPreparation")
            self.assertEqual(app.reader_mock.call_count, 3)
            self.assertEqual(app._pc_probe_deadline, 110)
            self.assertIsNotNone(app._pc_attach_clock)
            verify.return_value.__enter__.side_effect = None
            app.read_observation(entry="Screen.ReadPreparation")
            self.assertIsNone(app._pc_probe_deadline)
            self.assertIsNone(app._pc_attach_clock)
            self.assertEqual(app.prep_deadline(), 110)
            app.read_observation(entry="Screen.ReadPreparation")
            self.assertEqual(verify.call_count, 4)

    def test_conflicting_first_shop_fails_before_apply(self):
        for key, change in (("match", dict(round=2)), ("match", dict(round=True)), ("match", dict(round=1.0)),
                            ("match", dict(round=None)), ("match", dict(stageId="other")),
                            ("config", dict(modeId="other")), ("self", dict(canReady=False))):
            with self.subTest(change=change):
                app = self.attached()
                app.start_prep_timer(1, 102, 4)
                app.reader_mock.return_value[key].update(change)
                with self.assertRaisesRegex(RuntimeError, "PC 接管"):
                    app.read_observation(entry="Screen.ReadPreparation")
                self.assertEqual((app.state.round, app.prep_deadline()), (1, 106))
                self.assertIsNotNone(app._pc_attach_clock)

    def test_context_or_shortened_bound_cannot_change_during_read(self):
        for change in (dict(game=1), dict(reconnecting=True), dict(_deadline=107),
                       dict(_deadline=math.nan), dict(clock_round=2), dict(round=2)):
            with self.subTest(change=change):
                app = self.attached()
                app.start_prep_timer(1, 102, 4)
                app.reader_mock.side_effect = lambda: vars(app.state).update(change) or app.reader_mock.return_value
                with self.assertRaisesRegex(RuntimeError, "PC 接管"):
                    app.read_observation(entry="Screen.ReadPreparation")

    def test_valid_first_shop_preserves_short_clock_then_releases_binding(self):
        app = self.attached()
        app.start_prep_timer(1, 102, 4)
        app.start_prep_timer(1, 103, None)
        app.start_prep_timer(1, 104, 60)
        app.io_shop_entry("Shop.EnterExpanded")
        app.opened.assert_called_once()
        app.reader_mock.return_value["match"]["stageId"] = None  # Terrain can be covered by operators.
        self.assertIs(app.read_observation(entry="Screen.ReadPreparation"), app.reader_mock.return_value)
        self.assertEqual(app.prep_deadline(), 106)
        self.assertIsNone(app._pc_attach_clock)
        app.start_prep_timer(2, 150, 20)
        self.assertEqual((app.state.clock_round, app.state._deadline), (2, 170))
        self.assertIsNone(self.attached(device="adb")._pc_attach_clock)

    def test_early_cutoff_requires_verified_battle_transition(self):
        good = (0, "mode_multi_abyss", 2, 150, 20)
        for bad in (None, good[:3], (0, "other", 2, 150, 20), (0, good[1], 2.0, 150, 20),
                    (1, *good[1:]), (0, good[1], 3, 150, 20)):
            with self.subTest(link=bad):
                app = self.attached()
                app.state._deadline, app._desktop_after_battle = None, bad
                with self.assertRaisesRegex(RuntimeError, "PC 接管"):
                    app.start_prep_timer(2, 150, 20)
                self.assertEqual(app.armed, [1])
        for field, link in (("_desktop_after_battle", good), ("_desktop_first_prep", good[:3] + (20,))):
            app = self.attached()
            setattr(app, field, link)
            with self.assertRaisesRegex(RuntimeError, "PC 接管"):
                app.start_prep_timer(2, 150, 20)
            app.state._deadline = None
            app.start_prep_timer(2, 150, 20)
            self.assertIsNone(app._pc_attach_clock)
            self.assertEqual(app.armed, [1, 2])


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
