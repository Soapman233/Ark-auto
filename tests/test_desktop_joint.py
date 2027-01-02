"""Offline multiplayer budget tests. The Maa test uses only its 4x4 data router."""
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(APP / "tools"))
import desktop_joint as joint
from desktop_clock import PrepClock


class RecordingPort:
    """No gameplay methods. Capture the instructions selected by the routing table."""

    def io_ledger(self):
        self.trace.append("ledger")
        self.facts.update(ending=self.state.end_round == self.state.round,
                          started=self.state.prep_round == self.state.round,
                          boardDirty="board" in self.state.dirty_areas,
                          dirty=bool(self.state.dirty_areas), deployDelta=False)

    def ready_battle(self, state):
        self.trace.append("ready")
        return self.receipt

    def io_battle(self):
        self.trace.append("battle")

    def io_watch(self, entry, message=None):
        self.trace.append(("watch", entry, message))

    def log(self, row):
        self.rows.append(row)


class Client(joint.JointTiming, RecordingPort):
    multi_modes = {"mode_multi_normal", "mode_multi_abyss"}

    def __init__(self, rnd=9, seconds=20):
        self.trace, self.rows = [], []
        self.a = NS(multi=True)
        self.gd = NS(boss_round=14, hidden_round=15)
        self.clock, self.guard = PrepClock(), Mock()
        self.state = NS(game=0, mode_id="mode_multi_abyss", stage_id="act3autochess_m06", band_id="band_jesica",
                        round=rnd, clock_round=rnd, prep_round=None, end_round=None, dirty_areas=[],
                        check_prep_time=Mock())
        self.observed = dict(config={"modeId": self.state.mode_id}, match=dict(stageId=self.state.stage_id, round=rnd),
                             self=dict(canReady=True, deployCap=8, deployCount=8, funds=6,
                                       shop=dict(level=4, rewardPhase=False, rewardPending=False)))
        self.facts = dict(screen="preparation")
        self.receipt = dict(startedRound=rnd, submitted=True)
        self.seconds = seconds

    def prep_deadline(self):
        return None if self.seconds is None else perf_counter() + self.seconds


class RankClient(Client):
    multi_modes = {"mode_multi_funny"}

    def __init__(self, rnd=10):
        super().__init__(rnd)
        state = self.state
        state.mode_id, state.stage_id, state.band_id = "mode_multi_funny", "act3autochess_m01", "band_amiya"
        state.reconnecting = state.shop_level_uncertain = False
        state.dirty_areas = ["board", "hand", "temp"]
        self.facts.update(holdingsApplied=False, multi=True)
        self.observed["config"]["modeId"] = state.mode_id
        self.observed["match"]["stageId"] = state.stage_id
        self.observed["self"].update(deployCount=7, lp=25, funds=11)
        self.reader = NS(mode_id_hint=state.mode_id, stage_hint=state.stage_id)
        self.stop_event = None
        self._observation = dict(screen="preparation", round=rnd, prepSeconds=20, canReady=True)
        self.observe = Mock(return_value="preparation")
        self.start_prep_timer = Mock()
        self.command_band = Mock(return_value=state.band_id)
        self.read_observation = Mock(side_effect=lambda entry: deepcopy(self.observed))
        a, b = "chess_char_4_05_a", "chess_char_4_05_b"
        records = {a: dict(name="温蒂", isGolden=False), b: dict(name="温蒂", isGolden=True)}
        self.gd.mode = dict(rounds={str(rnd): dict(prepTime=125)})
        self.gd.chess = records.get
        self.gd.base_id_of = lambda key: key.removesuffix("_b") + "_a" if key.endswith("_b") else key
        row = dict(row=9, col=8, name="温蒂", kind=None, id=None, baseId=a, candidateIds=[a, b], facing="RIGHT")
        self.calibration = dict(screen="preparation", round=rnd, decision="calibration",
                                result=dict(applied=False, unresolvedBoard=[row],
                                            issues=["board:9,8: exact identity unresolved"]))


class UnresolvedRankTests(unittest.TestCase):
    def test_failed_initial_or_dirty_scan_keeps_same_board_and_calls_ready_once(self):
        for dirty in (False, True):
            c = RankClient()
            c.facts["start"] = "current"
            c.log(c.calibration)
            if dirty:
                c.log(dict(round=10, decision="holdings refresh", result=dict(applied=False, scanMs=3100)))
            c.io_watch("Live.Wait")
            self.assertEqual(c.trace, ["ready", "battle"])
            self.assertEqual(c.read_observation.call_count, 2)
            self.assertEqual(c.command_band.call_count, 2)
            self.assertEqual(c.rows[-1]["result"]["reason"], "rank_unverified")
            self.assertEqual(c.rows[-1]["result"]["deployed"], 7)
            self.assertEqual(c.state.dirty_areas, ["board", "hand", "temp"])
            self.assertIsNone(c._failed_scan)
            self.assertFalse(c.facts["holdingsApplied"])
            self.assertEqual(c.facts["screen"], "battle")
            c.facts["screen"] = "preparation"
            self.assertFalse(joint.unresolved_ready(c, c.calibration))
            self.assertEqual(c.trace, ["ready", "battle"])

    def test_missing_or_stale_current_scan_stops_before_reading_or_submitting(self):
        for decision in (None, "disconnect", "reconnect", "manual takeover", "operator observed roster",
                         "match attached", "match resumed", "match reattached", "interrupted action",
                         "prep interrupted", "ready unverified", "prep cutoff", "deployment unverified",
                         "stop", "match end", "unresolved mimic recruit"):
            with self.subTest(decision=decision):
                c = RankClient()
                c.facts["start"] = "current"
                if decision:
                    c.log(c.calibration)
                    c.log(dict(round=10, decision=decision))
                    c.log(dict(round=10, decision="holdings refresh", result=dict(applied=False)))
                self.assertIsNone(c._failed_scan)
                with self.assertRaisesRegex(RuntimeError, "缺少整备校准.*手动接管"):
                    c.io_watch("Live.Wait")
                c.read_observation.assert_not_called()
                self.assertFalse(c.trace)

    def test_missing_scan_leaves_other_waits_unchanged(self):
        for multi, facts, entry, message in (
                (False, {}, "Live.Wait", None), (True, {"multi": False}, "Live.Wait", None),
                (True, {"start": "attach"}, "Live.Wait", None), (True, {"start": None}, "Live.Wait", None),
                (True, {"screen": "battle"}, "Live.Wait", None), (True, {"holdingsApplied": True}, "Live.Wait", None),
                (True, {"holdingsApplied": None}, "Live.Wait", None), (True, {}, "Other", None),
                (True, {}, "Live.Wait", "native")):
            with self.subTest(multi=multi, facts=facts, entry=entry, message=message):
                c = RankClient()
                c.a.multi = multi
                c.facts["start"] = "current"
                c.facts.update(facts)
                c.io_watch(entry, message)
                self.assertEqual(c.trace, [("watch", entry, message)])
                c.read_observation.assert_not_called()

    def test_malformed_unknown_or_other_issues_stop_without_submission(self):
        for mutate in (lambda data, row: data.update(applied=True),
                       lambda data, row: data.update(issues=["hand:1: exact identity unresolved"]),
                       lambda data, row: data["issues"].append("another issue"),
                       lambda data, row: row.update(id=row["baseId"]),
                       lambda data, row: row.update(baseId="missing_a", candidateIds=["missing_a", "missing_b"]),
                       lambda data, row: row.update(kind="token"),
                       lambda data, row: row.update(name="其他"),
                       lambda data, row: row.update(col=None),
                       lambda data, row: row["candidateIds"].append(row["baseId"])):
            c = RankClient()
            data = c.calibration["result"]
            mutate(data, data["unresolvedBoard"][0])
            c.log(c.calibration)
            with self.assertRaisesRegex(RuntimeError, "手动接管"):
                c.io_watch("Live.Wait")
            self.assertFalse(c.trace)
            c.observe.assert_not_called()

    def test_guard_and_state_change_checks(self):
        for mutate in (lambda c: c.facts.update(rewardVisible=True),
                       lambda c: setattr(c.state, "pending_action", {}),
                       lambda c: setattr(c.state, "clock_round", 9),
                       lambda c: setattr(c.state, "shop_level_uncertain", True),
                       lambda c: setattr(c.state, "reconnecting", True),
                       lambda c: setattr(c.state, "layout_step", {}),
                       lambda c: setattr(c.state, "end_round", 10),
                       lambda c: c.state.dirty_areas.clear(),
                       lambda c: c.observed["self"].update(deployCount=0),
                       lambda c: c.calibration.update(round=9),
                       lambda c: c._observation.update(prepSeconds=4),
                       lambda c: setattr(c, "seconds", 4),
                       lambda c: setattr(c.command_band, "return_value", "other"),
                       lambda c: setattr(c.observe, "side_effect", ["preparation", "battle"])):
            c = RankClient()
            mutate(c)
            self.assertFalse(joint.unresolved_ready(c, c.calibration))
            self.assertFalse(c.trace)
        for key, value in (("lp", 24), ("deployCount", 6), ("deployCap", 9), ("funds", 10), ("canReady", False)):
            c = RankClient()
            wrong = deepcopy(c.observed)
            wrong["self"][key] = value
            c.read_observation.side_effect = [deepcopy(c.observed), wrong]
            self.assertFalse(joint.unresolved_ready(c, c.calibration))
            self.assertFalse(c.trace)
        c = RankClient()
        c.state.check_prep_time.side_effect = RuntimeError("cutoff")
        with self.assertRaisesRegex(RuntimeError, "cutoff"):
            joint.unresolved_ready(c, c.calibration)
        self.assertFalse(c.trace)

    def test_rejected_receipt_and_stop_never_replay(self):
        for receipt in (None, {}, dict(submitted=True, startedRound=True), dict(submitted=False, startedRound=1),
                        dict(submitted=True, startedRound=2)):
            c = RankClient(1)
            c.receipt = receipt
            with self.assertRaisesRegex(RuntimeError, "回执"):
                joint.unresolved_ready(c, c.calibration)
            self.assertFalse(joint.unresolved_ready(c, c.calibration))
            self.assertEqual(c.trace, ["ready"])
        c = RankClient()
        c.guard.check.side_effect = RuntimeError("stop")
        with self.assertRaisesRegex(RuntimeError, "stop"):
            joint.unresolved_ready(c, c.calibration)
        self.assertFalse(c.trace)

    def test_non_recovery_watch_and_new_game_discard_previous_failure(self):
        for adjust in (lambda c: setattr(c.a, "multi", False), lambda c: c.facts.update(screen="battle"),
                       lambda c: c.log(dict(decision="match attached")),
                       lambda c: c.log(dict(decision="holdings refresh", result={"scanMs": 10}))):
            c = RankClient()
            c.log(c.calibration)
            adjust(c)
            c.io_watch("Live.Wait", "native")
            self.assertEqual(c.trace, [("watch", "Live.Wait", "native")])
        c = RankClient()
        c.log(c.calibration)
        c.io_watch("Other")
        self.assertEqual(c.trace, [("watch", "Other", None)])


class JointBudgetTests(unittest.TestCase):
    def test_full_board_cold_start_rescan_and_boss_cutoffs(self):
        c = Client()
        with patch.object(joint, "remaining_seconds", side_effect=[30, 30.01, 24, 24.01, 3]):
            self.assertEqual(joint.check(c)["reserveSec"], 30)
            self.assertIsNone(joint.check(c))
            c.state.prep_round, c.state.dirty_areas = 9, ["hand"]
            self.assertFalse(joint.check(c)["start"])
            self.assertIsNone(joint.check(c))
            self.assertIsNone(joint.check(c))
        for rnd in (14, 15):
            self.assertEqual(joint.check(Client(rnd=rnd, seconds=42))["reserveSec"], 44)
            self.assertIsNone(joint.check(Client(rnd=rnd, seconds=45)))
        for remaining in (None, float("nan"), float("inf"), -1, 2.9):
            self.assertIsNone(joint.check(Client(seconds=remaining)))

    def test_unbound_pending_incomplete_and_wrong_mode_use_native_routes(self):
        mutations = [
            lambda c: setattr(c.a, "multi", False), lambda c: setattr(c, "clock", None),
            lambda c: setattr(c, "observed", None), lambda c: c.observed.pop("match"),
            lambda c: c.facts.update(screen="battle"), lambda c: c.facts.update(rewardVisible=True),
            lambda c: c.facts.update(rewardPending=True), lambda c: c.facts.update(equipmentReward=True),
            lambda c: c.facts.update(ending=True), lambda c: setattr(c.state, "end_round", 9),
            lambda c: setattr(c.state, "prep_round", 9), lambda c: setattr(c.state, "clock_round", 8),
            lambda c: setattr(c.state, "mode_id", "mode_single_18"), lambda c: setattr(c.state, "band_id", None),
            lambda c: c.observed["config"].update(modeId="mode_multi_normal"),
            lambda c: c.observed["match"].update(round=8), lambda c: c.observed["match"].update(stageId="m11"),
            lambda c: c.observed["self"].update(bandId="other"), lambda c: c.observed["self"].update(funds=-1),
            lambda c: c.observed["self"].update(canReady=False), lambda c: c.observed["self"].update(deployCount=7),
            lambda c: c.observed["self"].update(deployCount=13, deployCap=13),
            lambda c: c.observed["self"].update(deployCount=True, deployCap=1),
            lambda c: c.observed["self"].update(shop=None), lambda c: c.observed["self"].update(funds=True),
        ]
        for i, mutate in enumerate(mutations):
            c = Client()
            mutate(c)
            with self.subTest(index=i):
                self.assertIsNone(joint.check(c))
        for key in ("layout_step", "layout_before", "pending_action", "pending_equipment_reward",
                    "pending_mimic_recruit", "pending_upgrade_round", "pending_opening",
                    "reconnecting", "shop_level_uncertain"):
            c = Client()
            setattr(c.state, key, True if key in ("reconnecting", "shop_level_uncertain") else {})
            with self.subTest(key=key):
                self.assertIsNone(joint.check(c))
        for field in ("rewardOffer", "rewardPending", "levelPreview", "rewardPhase"):
            c = Client()
            c.observed["self"]["shop"][field] = True
            self.assertIsNone(joint.check(c))

    def test_learning_keeps_p90_and_distinct_bounded_start_and_rescan_windows(self):
        c = Client()
        for ms in (True, -50, 0, "bad", float("nan"), float("inf")):
            c.log(dict(decision="prep start", result=dict(prepMs=ms)))
        self.assertFalse(hasattr(c, "_scan_costs"))
        for sec in range(15, 29):
            c.log(dict(decision="prep start", result=dict(prepMs=sec * 1000)))
        c.log(dict(decision="holdings refresh", result=dict(scanMs=77000)))
        self.assertEqual(len(c._scan_costs[True]), 12)
        self.assertEqual(joint.check(c)["reserveSec"], 12 + 27)
        c.state.prep_round, c.state.dirty_areas = 9, ["hand"]
        self.assertEqual(joint.check(c)["reserveSec"], 12 + 35)

    def test_ready_shortcut_waits_for_payment_and_inventory(self):
        for name in ("_pending_debit", "_debit_scan"):
            with self.subTest(ticket=name):
                c = Client()
                c.state.prep_round, c.state.dirty_areas = c.state.round, ["hand", "temp"]
                c.seconds = 20
                self.assertIsNotNone(joint.check(c))
                setattr(c, name, {})
                c.io_ledger()
                self.assertFalse(c.facts["readyBeforeScan"])
                self.assertIsNone(c._scan_check)
                setattr(c, name, None)
                self.assertIsNotNone(joint.check(c))

    def test_guard_time_and_identity_rechecked_before_ready(self):
        for change in (lambda c: c.observed["self"].update(funds=0), lambda c: setattr(c, "seconds", 2.8),
                       lambda c: setattr(c.state, "game", 1), lambda c: setattr(c.state, "band_id", "other"),
                       lambda c: c.facts.update(readyBeforeScan=False),
                       lambda c: setattr(c, "_pending_debit", {}),
                       lambda c: setattr(c, "_debit_scan", {}),
                       lambda c: setattr(c.state, "pending_action", {"action": "buy"}),
                       lambda c: setattr(c.guard.check, "side_effect", RuntimeError("stop"))):
            c = Client()
            c.io_ledger()
            self.assertTrue(c.facts["readyBeforeScan"])
            change(c)
            with self.assertRaises(RuntimeError):
                c.io_budget_ready()
            self.assertEqual(c.trace, ["ledger"])
        c = Client()
        with self.assertRaises(RuntimeError):
            c.io_budget_ready()

    def test_break_consumes_scan_even_if_same_game_round_and_funds(self):
        for row in (dict(decision="reconnect"),dict(decision="unresolved mimic recruit"),
                    dict(screen="disconnect"),dict(result=dict(screen="leaveConfirm"))):
            with self.subTest(row=row):
                c = Client()
                c.io_ledger()
                self.assertTrue(c.facts["readyBeforeScan"])
                c.log(row)
                self.assertFalse(c.facts["readyBeforeScan"])
                self.assertIsNone(c._scan_identity)
                self.assertIsNone(c._scan_check)
                with self.assertRaises(RuntimeError):
                    c.io_budget_ready()
                self.assertEqual(c.trace, ["ledger"])
                c.io_ledger()
                c.io_budget_ready()
                self.assertEqual(c.trace, ["ledger","ledger","ready"])

    def test_single_ready_and_explicit_same_round_receipt_required(self):
        for invalid in (None, {}, dict(startedRound=1, submitted=False),
                        dict(startedRound=True, submitted=True), dict(startedRound=2, submitted=True)):
            c = Client(rnd=1)
            c.receipt = invalid
            c.io_ledger()
            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    c.io_budget_ready()
            self.assertEqual(c.trace, ["ledger", "ready"])
            self.assertFalse(c.rows)
            self.assertEqual(c.facts["screen"], "preparation")
        c = Client()
        c.io_ledger()
        c.io_budget_ready()
        c.guard.check.assert_called_once()
        c.state.check_prep_time.assert_called_once()
        self.assertEqual(c.facts["screen"], "battle")
        self.assertFalse(c.facts["readyBeforeScan"])
        self.assertEqual(c.rows[0]["decisionSource"], "scan-clock")
        self.assertEqual(c.rows[0]["command"], {"name": "ready"})

    def test_unfamiliar_pipeline_remains_untouched(self):
        for missing in (True, False):
            r = Mock()
            node = dict(action=dict(type="Custom", param=dict(custom_action="ArkLive", custom_action_param=["ledger"])),
                        next=[dict(name=n) for n in joint.NATIVE])
            if missing:
                node["next"].pop()
            else:
                node["next"][0]["jump_back"] = True
            r.get_node_data.return_value = node
            self.assertFalse(joint.install(r))
            r.override_pipeline.assert_not_called()


@unittest.skipUnless(Path(sys.executable).resolve().parent == KIT / "runtime",
                     "Use the ArkHarness portable Python to exercise MaaFramework")
class NativeBudgetTests(unittest.TestCase):
    def test_empty_mimic_slot_invalidates_board_calibration(self):
        with patch.object(sys, "path", [str(KIT), *sys.path]):
            from harness.runtime.rewards import LiveRewardMixin
            for stale in (False, True):
                c = RankClient()
                c.facts.update(start="current", holdingsApplied=True)
                if stale:
                    c.log(c.calibration)
                c.state.pending_mimic_recruit = dict(handSlot=1, tier=2)
                c.tasker, c.save = object(), Mock()
                read = Mock(return_value=dict(slots=[dict(status="empty", screenSlot=1)]))
                with patch.dict(sys.modules, {"harness.screen.hand": NS(read_hand=read)}):
                    LiveRewardMixin.io_mimic_read(c)
                self.assertIs(c.facts["holdingsApplied"], False)
                self.assertEqual(c.rows[-1]["decision"], "unresolved mimic recruit")
                self.assertIsNone(c._failed_scan)
                with self.assertRaisesRegex(RuntimeError, "缺少整备校准.*手动接管"):
                    c.io_watch("Live.Wait")
                c.read_observation.assert_not_called()
                self.assertFalse(c.trace)

    def test_real_maa_resources_and_data_only_budget_route(self):
        with patch.dict(os.environ, PATH=str(KIT / "runtime") + os.pathsep + os.environ["PATH"]), \
                patch.object(sys, "path", [str(KIT), *sys.path]):
            from maa.define import LoggingLevelEnum
            from maa.resource import Resource
            from maa.tasker import Tasker
            Tasker.set_stdout_level(LoggingLevelEnum.Off)
            Tasker.set_log_dir("")
            Tasker.set_save_draw(False)
            Tasker.set_save_on_error(False)
            from harness.screen.live_bridge import dispatch
            from harness.screen.session import SessionRecognizers

            for pc in (False, True):
                resource = Resource()
                self.assertTrue(resource.use_cpu())
                bundles = ["resource", "resource_pc", "resource_pc_keys"] if pc else ["resource"]
                for name in bundles:
                    self.assertTrue(resource.post_bundle(KIT / name).wait().succeeded)
                session = SessionRecognizers(resource)
                before = resource.get_node_data("Prep.State")
                self.assertTrue(joint.install(resource))
                self.assertFalse(joint.install(resource))
                after = resource.get_node_data("Prep.State")
                self.assertEqual(after["next"][0]["name"], joint.EARLY)
                self.assertEqual(after["next"][1:], before["next"])
                early = resource.get_node_data(joint.EARLY)
                self.assertEqual(early["action"]["param"]["custom_action_param"], ["budget_ready"])
                self.assertEqual(early["recognition"]["param"]["custom_recognition_param"], {"readyBeforeScan": True})
                self.assertEqual(early["next"], resource.get_node_data("Prep.Ready")["next"])
                # The alternate branch ends at a sentinel instead of invoking inventory.
                # ArkHarness dispatch supplies its own constant 4x4 OfflineController.
                self.assertTrue(resource.override_pipeline({"Prep.Init": {"next": ["Live.Yield"]}}))
                for seconds, deployed, expected in ((20, 8, ["ledger", "ready", "battle"]),
                                                    (60, 8, ["ledger"]), (20, 7, ["ledger"])):
                    c = Client(seconds=seconds)
                    c.observed["self"]["deployCount"] = deployed
                    c.tasker = NS(screen_recognizers=session)
                    self.assertEqual(dispatch(c, "Prep.State", c.facts), "Live.Yield")
                    self.assertEqual(c.trace, expected)
                    self.assertEqual(c.facts["screen"], "battle" if "ready" in expected else "preparation")
                c = RankClient()
                c.log(c.calibration)
                c.tasker = NS(screen_recognizers=session)
                self.assertEqual(dispatch(c, "Prep.Unresolved", c.facts), "Live.Yield")
                self.assertEqual(c.trace, ["ready", "battle"])


def replay_ranks():
    """Replay the failed R8–10 scans with real OCR and a recording-only Ready port."""
    if Path(sys.executable).resolve().parent != KIT / "runtime":
        raise SystemExit("Use the ArkHarness portable Python with --rank-frames")
    sys.path.insert(0, str(KIT))
    os.environ["PATH"] = str(KIT / "runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness import catalog
    from harness.screen import flow, live_bridge
    from harness.screen.deploy import read_board, tile_point
    from harness.screen.device.hud import read_json
    from harness.screen.native import OfflineController
    from harness.screen.read import Reader, CATALOG, read_screen
    from harness.screen.session import SessionRecognizers
    from desktop_portrait import identify_commander
    import desktop_terrain

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    desktop_terrain.install()
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT / "resource").wait().succeeded
    assert joint.install(resource)
    ctl = OfflineController(np.zeros((720, 1280, 3), dtype=np.uint8))
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, ctl)
    tasker.screen_recognizers = SessionRecognizers(resource)
    for trial, name in (("d", "err7"), ("e", "9mid"), ("g", "clear")):
        folder = ROOT / f"runs/desktop/joint034-live-01-{trial}/live/alpha-ark/game00"
        events = (folder / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
        failed = next(row for row in map(json.loads, events) if row.get("decision") == "calibration")
        state = read_json(folder / "state.json")["state"]
        if "unresolvedBoard" not in failed["result"]:
            # The first two recordings predate the worker's diagnostic field.
            # Reconstruct it only from this scan's matching native Pick + detail.
            board = read_board(KIT / "calib/board.m01.json")
            xy = tile_point(board, 9, 8, view_name="normal")
            candidates = []
            selected = None
            with (folder.parent / "maa/maafw.log").open("rb") as logs:
                for line in logs:
                    if b"[name_=BoardRead." not in line or b"[all_results_=" not in line:
                        continue
                    timestamp = datetime.strptime(line[1:24].decode(), "%Y-%m-%d %H:%M:%S.%f").timestamp()
                    if not 0 <= failed["t"] - timestamp <= 35:
                        continue
                    records = json.loads(line.split(b"[all_results_=")[1].split(b"] [filtered_results_=")[0])
                    if b"[name_=BoardRead.Pick]" in line:
                        selected = records[0]["box"][:2] if records else None
                    elif b"[name_=BoardRead.ReadDetails]" in line and selected == list(xy) and records:
                        candidates.append(records[0]["detail"])
                        selected = None
            assert len(candidates) == 1 and candidates[0].get("name") == "温蒂"
            failed["result"]["unresolvedBoard"] = [dict(row=9, col=8, **candidates[0])]
        with Image.open(ROOT / f".runtime/trial10/joint034-{name}.png") as image:
            ctl.image = np.asarray(image.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR))[:, :, ::-1].copy()
        c = RankClient(failed["round"])
        c.gd = catalog.load().for_mode(state["mode_id"])
        c.reader = Reader(CATALOG, read_json(KIT / "calib/slots.json"))
        c.tasker = tasker
        c.observed = read_screen(tasker, c.reader)
        c.read_observation = lambda entry: read_screen(tasker, c.reader, entry=entry)
        c.command_band = lambda: identify_commander(tasker, False)

        def observe():
            c._observation = flow.observe_snapshot(tasker)
            return c._observation["screen"]

        c.observe = observe
        observe()
        remaining = c._observation["prepSeconds"]
        if state["clock_round"] == failed["round"]:
            remaining = min(remaining, state["prep_expires_at"] - failed["t"])
        c.log(failed)
        started = perf_counter()
        c.prep_deadline = lambda: started + remaining
        outcome = live_bridge.dispatch(c, "Prep.Unresolved", c.facts)
        assert outcome == "Live.Yield" and c.trace == ["ready", "battle"], c.trace
        assert c.rows[-1]["result"]["deployed"] == 7 and not c.facts["holdingsApplied"]
        print(f"R{failed['round']} {outcome} offline port {c.trace} deploy 7/8",
              f"verification {perf_counter()-started:.2f}s, initial budget {remaining:.2f}s")


if __name__ == "__main__":
    if "--rank-frames" in sys.argv:
        replay_ranks()
    else:
        unittest.main()
