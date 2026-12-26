"""No device connection. Reproduce the two N18 failure boundaries."""

from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_recovery as recovery


class LayoutUnverified(RuntimeError):
    areas = ("board",)


class SaleNotSent(RuntimeError):
    stale_area = "hand"


def sample(layout, *, joint=False, pc=False, seconds=100):
    stage, band = "act3autochess_m11", "band_jesica"
    mode = "mode_multi_normal" if joint else "mode_single_18"
    rnd = 8 if layout else 15
    piece = Obj(kind="chess", uid=32 if layout else 10, id="chess_char_4_18_a")
    cmd = {"name": "end"} if layout else {"name": "sell", "uid": 10}
    step = dict(round=rnd, stageId=stage, uid=32, id=piece.id, source=(9, 5), target=(10, 4), handSlot=None)
    state = Obj(game=0, round=rnd, prep_round=rnd, holdings_round=rnd, stage_id=stage, band_id=band,
                mode_id=mode, clock_round=rnd, dirty_areas=[] if layout else ["hand"],
                end_round=rnd if layout else None, layout_step=step if layout else None,
                layout_before=dict(round=rnd, stageId=stage, holdings={"hand": []}) if layout else None,
                pending_action=None, pending_opening=None, pending_equipment_reward=None,
                pending_mimic_recruit=None, pending_upgrade_round=None, shop_level_uncertain=False,
                reconnecting=False, actions=10, freezes=1, sold_bases=["sold"], check_prep_time=Mock())
    frame = {"config": {"modeId": mode}, "match": {"stageId": stage, "round": rnd},
             "self": dict(canReady=True, deployCount=8, deployCap=8, funds=0, lp=22, shop={})}
    clock = Obj(clear_pending=Mock(), layout_reserve=lambda steps, boss: 26 if boss else 12) if joint else None
    live = Obj(state=state, observed=frame, req=dict(device="pc" if pc else "adb", commander=band,
               mode="joint" if joint else "solo", modeId=mode, stageId=stage, round=1),
               a=Obj(start="attach", multi=joint), guard=Obj(pc=pc), multi_modes={mode} if joint else set(),
               command=cmd, end=Obj(receipts={}, rnd=rnd, stage=stage),
               facts=dict(command=cmd["name"], start="current", screen="preparation"),
               stop_event=Event(), observe=Mock(return_value="preparation"), command_band=Mock(return_value=band),
               _observation=dict(screen="preparation", canReady=True, round=rnd, prepSeconds=seconds),
               reader=Obj(mode_id_hint=mode, stage_hint=stage, resolve_stage=Mock()), clock=clock,
               tasker=Obj(screen_recognizers=Obj(pending_facing=object())),
               gd=Obj(boss_round=14, hidden_round=15, mode={"rounds": {str(rnd): {"prepTime": 120}}}),
               start_prep_timer=Mock(), prep_deadline=Mock(return_value=100+seconds),
               track=Obj(board={"9,5": piece}, deployed_chess_count=Mock(return_value=8)),
               backend=Obj(turn=(0, rnd), counts={"sells": 2}),
               _removal=Obj(loc={"area": "hand", "piece": piece, "idx": 8}, piece=piece, rnd=rnd, stage=stage),
               save=Mock(), log=Mock(), board_calibration=Mock(return_value={"stageId": stage}),
               ready_battle=Mock(return_value=dict(submitted=True, startedRound=rnd)))

    def read(entry):
        assert entry == "ReadScreen" and live.reader.mode_id_hint is live.reader.stage_hint is None
        return deepcopy(frame)

    def scan(view, board, force):
        assert force and set(state.dirty_areas) == {"hand", "board", "temp"} and view is not frame
        live.facts["holdingsApplied"] = True
        state.dirty_areas = []
        state.layout_step = None
        return dict(boardSource="screen", reads=dict.fromkeys(recovery._AREAS), scanMs=3000)

    live.read_observation = Mock(side_effect=read)
    live.refresh_holdings = Mock(side_effect=scan)
    live.track.to_screen = Mock(return_value={"self": dict(hand=[None] * 10, board=[])})
    live.style = dict(id="leithanien", status="rules", core=["霍尔海雅"])
    live.gd.raw = {"chess": {"old": {"name": "霍尔海雅"}, "new": {"name": "空弦"}}}
    live.io_battle = Mock()
    live.mark_holdings_dirty = Mock(side_effect=lambda *areas: setattr(state, "dirty_areas", list(areas)))
    if layout:
        error = LayoutUnverified("Layout stopped after 4 completed action(s)")
        error.__cause__ = RuntimeError(recovery._PICKER_MISSING)
        error.receipts = tuple(dict(uid=i, receipt=dict(submitted=True, stageId=stage, round=rnd))
                               for i in range(4))
    else:
        error = SaleNotSent("No sale click was sent for hand slot 8")
    bridge = Obj(dispatch=Mock(side_effect=error))
    live.guard.check = Mock()
    recovery._install(bridge, live.guard.check, LayoutUnverified, SaleNotSent)
    live.step = lambda: bridge.dispatch(live, "Live.Step", live.facts)
    return live, error


@patch.object(recovery, "perf_counter", return_value=100)
class RecoveryTests(unittest.TestCase):
    def test_prior_slow_pc_scan_reserves_second_hud_and_ready(self, _):
        from desktop_clock import PrepClock
        path = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark/game02/decisions.jsonl"
        if not path.is_file():
            self.skipTest("Local PC archive unavailable")
        live, _ = sample(True, joint=True, pc=True, seconds=44)
        live.clock = PrepClock()
        rows = map(json.loads, path.read_text(encoding="utf-8").splitlines())
        scan = next(row for row in rows if row["decision"] == "prep start" and row["round"] == 10)
        live.clock.observe(scan)
        self.assertEqual(recovery._budget(live), 45.2)
        self.assertEqual(live.step(), "Live.Yield")
        live.refresh_holdings.assert_not_called()
        live.ready_battle.assert_called_once()
        self.assertEqual(live.read_observation.call_count, 2)

    def test_native_timer_can_only_shorten_during_repeated_frame_reads(self, now):
        sys.path.insert(0, str(BUNDLE / ".runtime/ark-full/ArkHarness"))
        from harness.core.checkpoint import GameState
        from desktop_worker import DesktopLive
        live, _ = sample(True, joint=True, seconds=15)
        clock = GameState(round=8, mode_id=live.state.mode_id, stage_id=live.state.stage_id,
                          band_id=live.state.band_id)
        clock.arm_prep_clock(8, 100, 120, observed_end=115)
        live.state, live._uncertain_attach_round = clock, None
        live.prep_deadline = lambda: DesktopLive.prep_deadline(live)
        live.start_prep_timer = lambda rnd, start, remaining: clock.arm_prep_clock(
            rnd, 100, 120, observed_end=start+remaining)
        for stamp, observed, expected in ((101, 90, 115), (102, 7, 109), (103, 100, 109)):
            now.return_value = stamp
            live._observation["prepSeconds"] = observed
            self.assertIsNotNone(recovery._frame(live, live.guard.check))
            self.assertEqual(live.prep_deadline(), expected)
        now.return_value = 104
        self.assertIsNone(recovery._frame(live, live.guard.check))
        self.assertEqual(live.observe.call_count, 3)

    def test_budget_exhausted_during_checkpoint_or_calibration_keeps_ready_path(self, now):
        for phase in ("save", "calibration"):
            with self.subTest(phase=phase):
                now.return_value = 100
                live, _ = sample(True, joint=True, seconds=43)
                def delay(*_):
                    now.return_value = 102
                    return {"stageId": live.state.stage_id}
                (live.save if phase == "save" else live.board_calibration).side_effect = delay
                self.assertEqual(live.step(), "Live.Yield")
                self.assertEqual(live.read_observation.call_count, 2)
                self.assertEqual(live.command_band.call_count, 2)
                self.assertEqual(live.board_calibration.call_count, int(phase == "calibration"))
                live.refresh_holdings.assert_not_called()
                live.ready_battle.assert_called_once()
                row = live.log.call_args.args[0]
                self.assertEqual(row["result"]["budgetTransition"], "before_scan")
                self.assertEqual(row["timeLeftSec"], 41)
                self.assertEqual(set(live.state.dirty_areas), set(recovery._AREAS))

    def test_budget_exhausted_after_scan_needs_full_confirmed_board_and_positive_margin(self, now):
        for layout, remaining, expected in ((True, 9, "ready"), (True, 13, "redecide"),
                                            (False, 20, "ready"), (False, 27, "redecide"),
                                            (True, 5, "reject")):
            with self.subTest(layout=layout, remaining=remaining):
                now.return_value = 100
                seconds = 43 if layout else 57
                live, error = sample(layout, joint=True, seconds=seconds)
                original = live.refresh_holdings.side_effect
                def late_scan(*args, **kw):
                    now.return_value = 100+seconds-remaining
                    return original(*args, **kw)
                live.refresh_holdings.side_effect = late_scan
                if expected == "reject":
                    with self.assertRaises(type(error)):
                        live.step()
                    live.ready_battle.assert_not_called()
                    continue
                self.assertEqual(live.step(), "Live.Yield")
                live.refresh_holdings.assert_called_once()
                self.assertEqual(live.read_observation.call_count, 2)
                self.assertEqual(live.ready_battle.call_count, int(expected == "ready"))
                row = live.log.call_args.args[0]
                self.assertEqual(row["result"]["continuation"], expected)
                if expected == "ready":
                    self.assertEqual(row["result"]["budgetTransition"], "after_scan")
                    self.assertEqual(row["result"]["verifiedBoard"]["deployed"], 8)
                    self.assertEqual(row["timeLeftSec"], remaining)

    def test_budget_transition_cannot_override_incomplete_or_changed_board(self, now):
        for partial in (True, False):
            now.return_value = 100
            live, _ = sample(True, joint=True, seconds=43)
            if partial:
                live.observed["self"]["deployCount"] = 7
                live.track.deployed_chess_count.return_value = 7
            else:
                changed = deepcopy(live.observed)
                changed["self"]["funds"] += 1
                live.read_observation.side_effect = [deepcopy(live.observed), changed]
            live.save.side_effect = lambda: setattr(now, "return_value", 102)
            with self.assertRaises(LayoutUnverified):
                live.step()
            live.ready_battle.assert_not_called()
            live.refresh_holdings.assert_not_called()

    def test_full_reconcile_both_modes_and_transports(self, _):
        for layout in (True, False):
            for joint in (True, False):
                for pc in (True, False):
                    with self.subTest(layout=layout, joint=joint, pc=pc):
                        live, error = sample(layout, joint=joint, pc=pc)
                        self.assertEqual(live.step(), "Live.Yield")
                        self.assertEqual(live.read_observation.call_count, 2)
                        self.assertEqual(live.command_band.call_count, 2)
                        live.refresh_holdings.assert_called_once()
                        live.ready_battle.assert_not_called()
                        live.io_battle.assert_not_called()
                        self.assertIsNone(live.state.layout_before)
                        self.assertIsNone(live.tasker.screen_recognizers.pending_facing)
                        self.assertIsNone(live.state.end_round)
                        self.assertEqual(live.backend.counts["sells"], 2 if layout else 1)
                        self.assertEqual((live.state.actions, live.state.freezes, live.state.sold_bases),
                                         (10, 1, ["sold"]))
                        result = live.log.call_args.args[0]["result"]
                        self.assertFalse(result["inputReplayed"])
                        self.assertEqual(len(result.get("completed", [])), 4 if layout else 0)
                        self.assertEqual(result["continuation"], "redecide")
                        self.assertEqual(live.reader.stage_hint, live.state.stage_id)
                        with self.assertRaises(type(error)):
                            live.step()

    def test_real_n18_checkpoints_when_present(self, _):
        for suffix, layout in (("r1", True), ("r8", False)):
            root = ROOT / "runs/desktop" / ("trial10-n18-" + suffix)
            path = root / "live/alpha-ark/game00/state.json"
            if not path.exists():
                self.skipTest("Local N18 trial records absent")
            live, error = sample(layout)
            snapshot = json.loads(path.read_text("utf-8"))
            live.state.__dict__.update(snapshot["state"])
            live.req = json.loads((root / "request.json").read_text("utf-8-sig"))
            live.track.board = {k: Obj(**p) for k, p in snapshot["track"]["board"].items()}
            live._removal.piece.__dict__.update(snapshot["track"]["hand"][8] or {})
            action = json.loads((root / "trial.jsonl").read_text("utf-8").splitlines()[-1])["request"]
            live.command = action["desktopCommand"]
            live.observed = action["state"]
            error.args = (json.loads((root / "status.json").read_text("utf-8"))["message"],)
            self.assertEqual(live.step(), "Live.Yield")
            live.ready_battle.assert_not_called()

    def test_only_typed_verified_unsent_or_interrupted_input(self, _):
        for layout, mutate in [
            (True, lambda x, e: setattr(e, "__cause__", RuntimeError("facing uncertain"))),
            (True, lambda x, e: x.end.receipts.update(ready={})),
            (True, lambda x, e: x.state.layout_step.update(source=(0, 0))),
            (True, lambda x, e: e.receipts[0]["receipt"].update(submitted=False)),
            (False, lambda x, e: setattr(e, "stale_area", None)),
            (False, lambda x, e: setattr(x._removal, "receipt", {})),
            (False, lambda x, e: x.command.update(uid=999)),
            (False, lambda x, e: setattr(x.state, "pending_action", {"action": "sell"})),
            (False, lambda x, e: setattr(x.state, "reconnecting", True)),
            (False, lambda x, e: x.facts.update(rewardVisible=True)),
        ]:
            live, error = sample(layout)
            mutate(live, error)
            with self.assertRaises(type(error)):
                live.step()
            live.observe.assert_not_called()
            live.ready_battle.assert_not_called()

    def test_unreadable_or_changed_frames_never_ready(self, _):
        for mutate in [
            lambda x: x._observation.update(screen="directionPicker"),
            lambda x: x._observation.update(round=7),
            lambda x: x._observation.update(canReady=False),
            lambda x: x._observation.update(prepSeconds=None),
            lambda x: setattr(x.command_band, "return_value", "other"),
            lambda x: setattr(x.prep_deadline, "return_value", None),
            lambda x: setattr(x.prep_deadline, "return_value", 103),
            lambda x: setattr(x.track.deployed_chess_count, "return_value", 7),
            lambda x: x.stop_event.set(),
        ]:
            live, _error = sample(True, joint=True, seconds=14)
            mutate(live)
            with self.assertRaises(LayoutUnverified):
                live.step()
            live.refresh_holdings.assert_not_called()
            live.ready_battle.assert_not_called()
        for key, field, value in [("self", "deployCount", 7), ("self", "funds", 2), ("self", "canReady", False),
                                  ("self", "shop", {"rewardPending": True}), ("match", "stageId", None),
                                  ("config", "modeId", "mode_multi_hard")]:
            live, _error = sample(True, joint=True, seconds=14)
            last = deepcopy(live.observed)
            last[key][field] = value
            live.read_observation.side_effect = [deepcopy(live.observed), last]
            with self.assertRaises(LayoutUnverified):
                live.step()
            live.ready_battle.assert_not_called()

    def test_joint_budget_no_blind_retry(self, _):
        for layout in (True, False):
            live, _error = sample(layout, joint=True, pc=layout, seconds=13)
            self.assertEqual(live.step(), "Live.Yield")
            live.ready_battle.assert_called_once()
            live.io_battle.assert_called_once()
            live.track.to_screen.assert_not_called()
            live.refresh_holdings.assert_not_called()
            self.assertEqual(live.read_observation.call_count, 2)
            self.assertEqual(set(live.state.dirty_areas), {"board", "temp", "hand"})
            self.assertEqual(live.log.call_args.args[0]["result"]["continuation"], "ready")
        live, _error = sample(True, joint=True, seconds=15)
        live.ready_battle.return_value["startedRound"] = 9
        with self.assertRaisesRegex(RuntimeError, "Unverified"):
            live.step()
        live.ready_battle.assert_called_once()
        live.log.assert_not_called()
        live.io_battle.assert_not_called()

    def test_core_conflicts_only_after_same_game_reconciliation(self, _):
        from desktop_core_guard import protect_core
        for same_game in (False, True):
            live, _error = sample(True)
            pieces = [dict(uid=i, kind="chess", id="other", row=9, col=i) for i in range(1, 9)]
            old, new = deepcopy(pieces), deepcopy(pieces)
            old[0].update(uid=32, id="old")
            new[0].update(uid=91, id="new")
            live.track.to_screen.side_effect = [{"self": {"hand": [None]*10, "board": p}} for p in (old, new)]
            if not same_game:
                scan = live.refresh_holdings.side_effect
                def changed_game(*args, **kwargs):
                    live.state.game += 1
                    return scan(*args, **kwargs)
                live.refresh_holdings.side_effect = changed_game
                with self.assertRaises(LayoutUnverified):
                    live.step()
                self.assertFalse(hasattr(live, "core_conflicts"))
                continue
            self.assertEqual(live.step(), "Live.Yield")
            self.assertEqual(live.core_conflicts, {91: "霍尔海雅"})
            self.assertEqual(live.log.call_args.args[0]["result"]["coreConflicts"], live.core_conflicts)
            live.row, live.command = dict(decision="prep"), dict(name="sell", uid=91)
            with self.assertRaisesRegex(ValueError, "身份冲突"):
                protect_core(live)
            self.assertEqual(new[0]["id"], "new")

    def test_partial_read_or_stop_cannot_continue(self, _):
        live, _error = sample(True)
        live.refresh_holdings.side_effect = lambda *a, **kw: {"applied": False}
        with self.assertRaises(LayoutUnverified):
            live.step()
        self.assertIsNotNone(live.state.layout_before)
        live.log.assert_not_called()
        live, _error = sample(False, joint=True)
        live.guard.check.side_effect = RuntimeError("lost foreground")
        with self.assertRaisesRegex(RuntimeError, "foreground"):
            live.step()
        live.observe.assert_not_called()


class ReadyTests(unittest.TestCase):
    def test_gate_ready_and_confirmation_without_changing_other_tasks(self):
        for round_read, stop in ((5, False), (6, False), (None, False), (5, True)):
            guard = Mock()
            if stop:
                guard.side_effect = [None, RuntimeError("stop")]
            analyze = Mock(return_value=Obj(detail={"readyRound": round_read}))
            nav = Obj(expected_round=5, analyze=analyze)
            tasker = Obj(screen_recognizers=Obj(_recognizers={"ArkNavigation": Obj(active=nav)}))
            argv = Obj(custom_recognition_param='"rememberRound"', task_detail=Obj(task_id=1))

            def task(t, entry, override):
                if entry == "Other":
                    return override
                for key in ("Battle.ClickReady", "Battle.ConfirmReady"):
                    self.assertIn("Battle.RememberRound", override[key]["all_of"])
                return nav.analyze(None, argv)

            flow = Obj(run_task=task)
            recovery._install_ready(flow, guard)
            recovery._install_ready(flow, guard)
            self.assertEqual(flow.run_task(None, "Other", {"x": 1}), {"x": 1})
            if round_read == 5 and not stop:
                self.assertIs(flow.run_task(tasker, "Battle.ReadyBattle"), analyze.return_value)
            else:
                with self.assertRaises(RuntimeError):
                    flow.run_task(tasker, "Battle.ReadyBattle")
            self.assertIs(nav.analyze, analyze)

    def test_dimmed_confirmation_requires_this_tasks_recent_click(self):
        for failure in ("", "other-task", "stale", "unsubmitted", "wrong-click-round", "different-round",
                        "no-prompt", "intervening", "no-click", "already-confirmed", "stop"):
            with self.subTest(failure=failure):
                hud = Obj(detail={"readyRound": 3})
                action = Obj(name="Battle.ClickReady", action=Obj(value="Click"), success=failure!="unsubmitted")
                nodes = [Obj(completed=True, name="Battle.ReadyOnce", recognition=[hud.detail]),
                         Obj(completed=True, name="Battle.ClickReady", action=action,
                             recognition=[{"readyRound": 4 if failure=="wrong-click-round" else 3}])]
                if failure=="intervening":
                    nodes.append(Obj(completed=True, name="Other"))
                if failure=="no-click":
                    nodes.pop()
                nav = Obj(expected_round=3, analyze=Mock(side_effect=[
                    hud, hud, Obj(detail={"readyRound": 4}) if failure=="different-round" else None, None]))
                resource = Obj(get_node_data=lambda _: dict(repeat=1, pre_delay=0,
                    action=dict(type="Click", param=dict(target="Battle.ReadyOnce",target_offset=[0]*4))))
                tasker = Obj(screen_recognizers=Obj(resource=resource,_recognizers={"ArkNavigation": Obj(active=nav)}))
                guard = Mock()
                def task(t, entry, override):
                    arg = Obj(custom_recognition_param='"rememberRound"', task_detail=Obj(task_id=11, nodes=[]), image=1)
                    for _ in range(2):
                        self.assertIs(nav.analyze(None, arg), hud)
                    arg.task_detail = Obj(task_id=12 if failure=="other-task" else 11, nodes=nodes)
                    if failure=="stop":
                        guard.side_effect = RuntimeError("stopped")
                    result = nav.analyze(resource, arg)
                    if failure=="already-confirmed":
                        return nav.analyze(None, arg)
                    return result
                flow = Obj(run_task=task, Frame=lambda *_: Obj(hit=lambda k: failure!="no-prompt"),
                           recognition_data=lambda x: x)
                recovery._install_ready(flow, guard)
                with patch.object(recovery, "perf_counter", side_effect=[100, 100.1, 103 if failure=="stale" else 100.7]):
                    if failure:
                        with self.assertRaises(RuntimeError):
                            flow.run_task(tasker, "Battle.ReadyBattle")
                    else:
                        self.assertEqual(flow.run_task(tasker, "Battle.ReadyBattle"), (0, 0, 1, 1))

    def test_dimmed_prompt_rejects_cross_device_and_changed_pc_action(self):
        def node(kind):
            params = {
                "Click": dict(target="Battle.ReadyOnce", target_offset=[0]*4),
                "LongPress": dict(target=[1197,102,1,1], target_offset=[0]*4, duration=100),
                "LongPressKey": dict(key=[67], duration=100)
            }
            return dict(repeat=1, pre_delay=0, action=dict(type=kind,param=params[kind]))
        def source(data):
            return Obj(get_node_data=lambda name: data if name=="Battle.ClickReady" else None)
        for kind in ("Click","LongPress","LongPressKey"):
            pc = kind!="Click"
            expected = node(kind)
            s = Obj(resource=source(expected))
            click = Obj(name="Battle.ClickReady", action=Obj(value=kind), success=True,
                        result=Obj(duration=100, point=[1197,102], keycode=[67]))
            ctx = source(expected)
            with self.subTest(action=kind):
                self.assertTrue(recovery._prompt_action(click,pc,s,ctx))
                self.assertFalse(recovery._prompt_action(click,not pc,s,ctx))
                self.assertFalse(recovery._prompt_action(click,pc,Obj(),ctx))
                self.assertFalse(recovery._prompt_action(click,pc,s,None))
                for other in {"Click","LongPress","LongPressKey"}-{kind}:
                    wrong=source(node(other))
                    self.assertFalse(recovery._prompt_action(click,pc,Obj(resource=wrong),ctx))
                    self.assertFalse(recovery._prompt_action(click,pc,s,wrong))
                for mutation in (dict(repeat=2),dict(pre_delay=50)):
                    self.assertFalse(recovery._prompt_action(click,pc,s,source(dict(expected,**mutation))))
                bad=deepcopy(expected)
                bad["action"]["param"]["key" if kind=="LongPressKey" else "target"]=[68]
                self.assertFalse(recovery._prompt_action(click,pc,s,source(bad)))
                if pc:
                    for field,value in (("duration",125),("point",[1196,102]) if kind=="LongPress" else ("keycode",[68])):
                        changed=deepcopy(click)
                        setattr(changed.result,field,value)
                        self.assertFalse(recovery._prompt_action(changed,pc,s,ctx))
                    click.result=None
                    self.assertFalse(recovery._prompt_action(click,pc,s,ctx))


def replay():
    """Optional portable MaaFW run with only a static, in-memory controller."""
    import os
    import tempfile
    kit = BUNDLE / ".runtime/ark-full/ArkHarness"
    records = ROOT / "runs/desktop"
    sys.path.insert(0, str(kit))
    os.environ["ARK_HARNESS_CONFIG"] = str(records / "trial10-n18-r1/config.yaml")
    os.environ["PATH"] = str(kit / "runtime") + os.pathsep + os.environ["PATH"]
    import numpy as np
    from PIL import Image
    from harness.config import settings
    from harness.core.execution import SaleNotSent as NativeSale, device_action
    from harness.screen import capture, commander, flow, live_bridge
    from harness.screen.board.layout import LayoutUnverified as NativeLayout
    from harness.screen.native import OfflineController
    from harness.screen.read import read_screen
    from harness.screen.session import task_recognition
    from desktop_portrait import identify_commander
    import desktop_terrain

    class Static(OfflineController):
        clicks = 0

        def click(self, *args, **kwargs):
            self.clicks += 1
            return True

        def touch_down(self, *args, **kwargs):
            self.clicks += 1
            return True

        def touch_up(self, *args, **kwargs):
            return True

        key_down = touch_down
        key_up = touch_up

    def frame(rnd, scene="stop"):
        with Image.open(records / f"trial10-n18-evidence/r{rnd}-{scene}.png") as im:
            return np.asarray(im.convert("RGB").resize((1280, 720)))[:, :, ::-1].copy()

    ctrl = Static(frame(8))
    ctrl.set_screenshot_use_raw_size(True)
    assert ctrl.post_connection().wait().succeeded
    desktop_terrain.install()
    class OfflineGuard:
        pc = False
        def check(self):
            pass
    guard = OfflineGuard()
    recovery.install(guard.check)
    with (tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
          patch.object(capture, "connect", side_effect=AssertionError("No devices")),
          patch.object(commander, "build_card_templates", return_value=None)):
        ses = capture.session(controller=ctrl, catalog=settings("paths").catalog, log_dir=Path(tmp))
        for rnd, scene in ((8, "stop"), (8, "shop"), (15, "stop"), (15, "shop")):
            ctrl.image = frame(rnd, scene)
            snap = flow.observe_snapshot(ses.tasker)
            live, _error = sample(rnd == 8)
            live.reader = ses.reader
            with recovery._unhinted(live):
                view = read_screen(ses.tasker, ses.reader)
            band = identify_commander(ses.tasker, False)
            print("snapshot", rnd, snap, view["config"]["modeId"], view["match"]["stageId"],
                  band, {k: view["self"][k] for k in ("funds", "lp", "deployCount", "deployCap")})
            assert ctrl.clicks == 0
            assert view["match"]["stageId"] == "act3autochess_m11" and band == "band_jesica"
            assert view["self"]["deployCount"] == view["self"]["deployCap"] == 8
        # Exercise the actual Live.Step -> End.Layout / Prep.Sell pipeline
        # with the native typed exception crossing device_action. No physical
        # input can be issued. A spy stands in for the multi-frame roster scan.
        for rnd in (8, 15):
            ctrl.image = frame(rnd)
            live, error = sample(rnd == 8)
            live.reader, live.tasker = ses.reader, ses.tasker
            live.facts.update(screen="unknown", previous="Prep.BoardNext", hasCheckpoint=False,
                              loop=False, multi=False, confirm=False, limit=False, collected=False,
                              fullScan=False, rewardKind=None, rewardEffect=None)
            live.io_board_observation = lambda: live.facts.update(screen="preparation")
            live.io_decide = lambda: live.facts.update(command=live.command["name"], moveVisits=0)
            live.io_end = lambda: live.facts.update(incomeRules=False)
            live.io_end_plan = lambda: live.facts.update(makeRoom=False)
            live.io_end_roster = lambda: live.facts.update(projected=False)

            def throw():
                live.state.dirty_areas = []
                with device_action(live.state, live.save, "layout" if rnd == 8 else "sell"):
                    if rnd == 8:
                        raise NativeLayout(str(error), list(error.receipts), ("board",)) from error.__cause__
                    raise NativeSale(str(error), stale_area="hand")

            def observe():
                live._observation = flow.observe_snapshot(ses.tasker)
                return live._observation["screen"]

            live.io_end_layout = live.io_sell = throw
            live.observe = observe
            live.read_observation = lambda entry: read_screen(ses.tasker, ses.reader, entry=entry)
            live.command_band = lambda: identify_commander(ses.tasker, False)
            outcome = live_bridge.dispatch(live, "Live.Step", live.facts)
            live.refresh_holdings.assert_called_once()
            live.ready_battle.assert_not_called()
            assert outcome == "Live.Yield" and ctrl.clicks == 0
            print("boundary", rnd, outcome, live.log.call_args.args[0]["result"]["reason"], ctrl.clicks)
        ctrl.image = frame(8)
        for expected in (9, 8):
            nav = flow.NavigationRecognition({}, "ready-battle", None, None, expected)
            # Exercise real ReadyOnce and ClickReady. End at the in-memory click.
            options = {"Battle.ReadyBattle": {"next": ["Battle.ReadyOnce"], "timeout": 350},
                       "Battle.ClickReady": {"next": [], "post_delay": 0}}
            with task_recognition(ses.tasker, "ArkNavigation", nav):
                try:
                    job = flow.run_task(ses.tasker, "Battle.ReadyBattle", options)
                except RuntimeError as exc:
                    assert expected == 9 and "Ready round" in str(exc), exc
                else:
                    assert expected == 8 and job.finished("Battle.ClickReady"), job.names
            print("expected", expected, "offline clicks", ctrl.clicks)
            assert ctrl.clicks == (1 if expected == 8 else 0)
        # The R3 on_error screenshot was recorded after the dialog vanished.
        # Reproduce its sequence with a synthetic prompt, an unreadable HUD
        # and real, lazy-loaded Maa task/recognition/action details.
        nav = flow.NavigationRecognition({}, "ready-battle", None, None, 8)
        original = nav.analyze
        def masked(context, argv):
            if ctrl.clicks == 2 and json.loads(argv.custom_recognition_param) == "rememberRound":
                return None
            return original(context, argv)
        nav.analyze = masked
        options = {"Battle.ReadyBattle": {"next": ["Battle.ReadyOnce"], "timeout": 350},
                   "Battle.ClickReady": {"next": ["Battle.ConfirmReady"], "post_delay": 0, "timeout": 800},
                   "Battle.ReadyPrompt": {"recognition": "DirectHit"},
                   "Battle.ConfirmReady": {"next": [], "post_delay": 0}}
        with task_recognition(ses.tasker, "ArkNavigation", nav):
            job = flow.run_task(ses.tasker, "Battle.ReadyBattle", options)
            assert job.finished("Battle.ConfirmReady") and ctrl.clicks == 3, job.names
            print("dimmed HUD, offline nodes", job.names)

        # The picture is from ADB. Script the PC HUD and exercise the real
        # overlaid nodes, actual Maa ActionDetail and the offline controller.
        guard.pc = True
        resource = ses.tasker.screen_recognizers.resource
        options.update({"Rest.Active": {"recognition": "DirectHit"},
                        "Prep.ReadyText": {"recognition": "DirectHit"}})
        for overlay, action in (("resource_pc","LongPress"), ("resource_pc_keys","LongPressKey")):
            assert resource.post_bundle(kit/overlay).wait().succeeded
            start = ctrl.clicks
            nav = flow.NavigationRecognition({}, "ready-battle", None, None, 8)
            original = nav.analyze
            def pc_round(context, argv):
                if json.loads(argv.custom_recognition_param) == "rememberRound":
                    return nav.AnalyzeResult((0,0,1,1),dict(readyRound=8)) if ctrl.clicks==start else None
                return original(context, argv)
            nav.analyze = pc_round
            with task_recognition(ses.tasker, "ArkNavigation", nav):
                job = flow.run_task(ses.tasker, "Battle.ReadyBattle", options)
                assert job.finished("Battle.ConfirmReady") and ctrl.clicks==start+2, job.names
                assert job.nodes[-2].action.action.value==action
                print("scripted PC dimmed HUD, offline action", action, job.names)


if __name__ == "__main__":
    if "--frames" in sys.argv:
        replay()
    else:
        unittest.main()
