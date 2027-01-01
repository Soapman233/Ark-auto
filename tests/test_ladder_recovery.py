"""No device access. Run with --frames in the portable Python for MaaFW replay."""

import os
from pathlib import Path
import sys
import tempfile
from threading import Event
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ladder_recovery as recovery


def node(name, action):
    return Obj(name=name, action=Obj(action=Obj(value=action)), completed=True, recognition=None)


def preflight():
    return Obj(succeeded=True, nodes=[node("Shop.Buy", "DoNothing"),
                node("Scene.ShopChoice", "DoNothing"),
                Obj(name="", action=None, completed=False, recognition=None),
                node("Observe.UnexpectedScreen", "StopTask")])


def selected_trace():
    job = preflight()
    job.nodes.insert(2, node("Shop.BuySlot", "Click"))
    job.nodes[-1] = node("Shop.ConfirmationUnavailable", "StopTask")
    for step in job.nodes:
        if step.name:
            step.action.success = True
            step.recognition = object()
    return job


def sample(command):
    state = Obj(game=2, round=9, prep_round=9, pending_action=None, end_round=None, actions=6,
                layout_step=None, layout_before=None, reconnecting=False,
                pending_equipment_reward=None, check_prep_time=Mock(), dirty_areas=["board", "hand"])
    return Obj(state=state, command=dict(name=command), facts=dict(command=command, screen="preparation"),
               observed={"match": {"round": 9}}, stop_event=Event(), log=Mock(),
               _observation=dict(round=9, canReady=True), observe=Mock(return_value="preparation"),
               _refresh_base={"old": True}, _inventory_verified=object())


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.missing = RuntimeError(recovery._PICKER_MISSING)
        self.bridge = Obj(dispatch=Mock(side_effect=self.missing))
        self.shop = Obj(run_task=Mock(return_value=preflight()))
        self.guard = Mock()
        recovery._install(self.bridge, self.shop, self.guard)

    def step(self, live):
        return self.bridge.dispatch(live, "Live.Step", live.facts)

    def test_capacity_stop_requires_exact_input_free_trace(self):
        order = Obj(_operator_full=True, _shop_blocked=True, reward_kind=None)
        job = selected_trace()
        del job.nodes[2:4]
        job.nodes[-1].name = "Desktop.OperatorFull"
        self.assertTrue(recovery._capacity_stop(job,order))
        self.assertFalse(recovery._unsent(job))
        for obj, key, value in ((order,"_operator_full",1),(order,"_shop_blocked",False),
                                (order,"reward_kind","chess"),(order,"_joint_selection",(1,)),
                                (job,"succeeded",False),(job.nodes[0],"completed",False),
                                (job.nodes[1],"recognition",None),(job.nodes[-1].action,"success",False),
                                (job.nodes[-1].action.action,"value","Click")):
            with patch.object(obj,key,value,create=True):
                self.assertFalse(recovery._capacity_stop(job,order))
        job.nodes.insert(2,node("Shop.BuySlot","Click"))
        self.assertFalse(recovery._capacity_stop(job,order))

    def test_name_veto_uses_one_verified_passive_recovery(self):
        order=Obj(_name_blocked=True,_shop_blocked=True,reward_kind=None)
        job=selected_trace()
        del job.nodes[2:4]
        job.nodes[-1].name="Desktop.OperatorNameUnverified"
        def check():
            return recovery._passive_stop(job,order,"_name_blocked",job.nodes[-1].name)
        self.assertTrue(check())
        job.nodes.insert(2,node("Shop.BuySlot","LongPress"))
        self.assertFalse(check())
        live=sample("buy")
        self.bridge.dispatch.__wrapped__.side_effect=recovery._OperatorNameUnverified("mismatch")
        self.assertEqual(self.step(live),"Live.Yield")
        proof=live.log.call_args.args[0]["result"]
        self.assertIs(proof["operatorNameUnverified"],True)
        self.assertIs(proof["inputReplayed"],False)
        with self.assertRaises(recovery._OperatorNameUnverified):
            self.step(live)

    def test_buy_window_expiry_proves_no_input_only_before_selection(self):
        order = Obj(_buy_window_closed=True, _shop_blocked=True, reward_kind=None)
        job = selected_trace()
        del job.nodes[2:4]
        job.nodes[-1].name = "Desktop.BuyWindowClosed"
        def accepted():
            return recovery._passive_stop(job,order,"_buy_window_closed","Desktop.BuyWindowClosed")
        self.assertTrue(accepted())
        self.assertFalse(recovery._unsent(job))
        order._joint_selection = ("card",)
        self.assertFalse(accepted())
        order._joint_selection = None
        job.nodes.insert(2,node("Shop.BuySlot","Click"))
        self.assertFalse(accepted())
        live = sample("buy")
        err = recovery._BuyWindowClosed("no input")
        self.bridge.dispatch.__wrapped__.side_effect = err
        self.assertEqual(self.step(live),"Live.Yield")
        proof = live.log.call_args.args[0]["result"]
        self.assertIs(proof["buyWindowClosed"], True)
        self.assertIs(proof["inputReplayed"], False)
        with self.assertRaises(recovery._BuyWindowClosed):
            self.step(live)

    def test_full_banner_recovery_is_bounded_and_never_marks_a_receipt(self):
        live=sample("buy")
        err=recovery._OperatorFull("no input")
        self.bridge.dispatch.__wrapped__.side_effect=err
        self.assertEqual(self.step(live),"Live.Yield")
        proof=live.log.call_args.args[0]["result"]
        self.assertIs(proof["operatorFull"],True)
        self.assertIs(proof["inputReplayed"],False)
        self.assertNotIn("receipt",proof)
        with self.assertRaises(recovery._OperatorFull):
            self.step(live)
        live.observe.assert_called_once()
        with self.assertRaises(recovery._OperatorFull):
            self.step(sample("reward"))

    def test_revoked_popup_requires_single_selection_and_irreversible_block(self):
        order = Obj(expected_round=7, expected_id="black", slot=3, expected_price=2, reward_kind=None)
        purchase = dict(slot=3, id="black", kind="chess", round=7, shopLevel=3, price=2, fundsBefore=2)
        data = Mock(return_value=dict(position=dict(engineIndex=3), purchase=purchase))
        job = selected_trace()
        job.nodes[-1].name = "Desktop.ShopBlocked"
        order._shop_blocked = True
        self.assertIsNone(recovery._selected(job, order, data))
        del job.nodes[3]
        self.assertEqual(recovery._selected(job, order, data), purchase)
        for flag in (False, 1, None):
            order._shop_blocked = flag
            self.assertIsNone(recovery._selected(job, order, data))
        order._shop_blocked = True
        job.nodes[-1].action.action.value="Click"
        self.assertIsNone(recovery._selected(job, order, data))

    def test_one_selection_only_and_matching_order(self):
        order = Obj(expected_round=7, expected_id="black", slot=3, expected_price=0, reward_kind="chess")
        purchase = dict(slot=3, id="black", kind="chess", round=7, shopLevel=3, price=0, fundsBefore=2)
        data = Mock(return_value=dict(position=dict(engineIndex=3), purchase=purchase))
        job = selected_trace()
        self.assertEqual(recovery._selected(job, order, data), purchase)
        del job.nodes[3]
        self.assertEqual(recovery._selected(job, order, data), purchase)
        for key, value in dict(round=8, slot=1, price=1, fundsBefore=None, id="wrong",
                               pendingConfirmation=True).items():
            with self.subTest(key=key):
                data.return_value["purchase"] = {**purchase, key:value}
                self.assertIsNone(recovery._selected(job, order, data))

    def test_reopen_confirmation_or_incomplete_node_invalidates_trace(self):
        for change in (lambda j: j.nodes.__setitem__(slice(3, 3), [
                           node("Scene.ReopenPurchase", "DoNothing"),
                           node("__ScenePrivate.Shop.OpenSlot", "Click")]),
                       lambda j: j.nodes.__setitem__(3, node("Shop.BuyPopup", "Click")),
                       lambda j: j.nodes.__setitem__(2, node("Scene.ConfirmPurchase", "Click")),
                       lambda j: setattr(j.nodes[2].action, "success", False),
                       lambda j: setattr(j.nodes[2], "completed", False),
                       lambda j: setattr(j.nodes[2], "recognition", None),
                       lambda j: setattr(j, "succeeded", False)):
            job, data = selected_trace(), Mock()
            change(job)
            self.assertIsNone(recovery._selected(job, None, data))
            data.assert_not_called()

    def test_selected_only_never_reopens_on_solo_or_changed_round(self):
        purchase = dict(slot=1, id="card", round=9, shopLevel=3, price=2, fundsBefore=2)
        for joint in (True, False):
            live = sample("buy")
            live.facts.update(multi=joint)
            live.state.shop_level = 3
            if joint:
                live.clock = object()
                live.state.round = 10
            error = recovery._SelectedOnly(purchase, False)
            self.assertFalse(recovery._recover(live, error, self.guard))
            live.observe.assert_not_called()

    def test_rescan_without_receipt_or_retry(self):
        live = sample("move")
        self.assertEqual(self.step(live), "Live.Yield")
        self.guard.assert_called_once()
        self.assertEqual(live.state.actions, 6)
        self.assertEqual(live.state.dirty_areas, ["board", "hand"])
        self.assertIsNone(live._refresh_base)
        self.assertIsNone(live._inventory_verified)
        self.assertEqual(live.log.call_args.args[0]["result"]["reason"], "picker_missing")
        # A second identical failure must not become an endless recovery loop.
        with self.assertRaises(RuntimeError):
            self.step(live)
        live.observe.assert_called_once()
        live.state.round = live.state.prep_round = 10
        live.observed["match"]["round"] = live._observation["round"] = 10
        self.assertEqual(self.step(live), "Live.Yield")

    def test_only_verified_preflight_never_clicks_twice(self):
        self.bridge = Obj(dispatch=lambda *_: self.shop.run_task(None, "Shop.Buy"))
        recovery._install(self.bridge, Obj(run_task=Mock()), self.guard)
        live = sample("buy")
        self.assertEqual(self.step(live), "Live.Yield")
        self.assertEqual(live.log.call_args.args[0]["result"]["reason"], "shop_preflight")
        for name in ("Shop.BuySlot", "Shop.BuyPopup", "Scene.ConfirmPurchase",
                     "Scene.ReopenPurchase", "Shop.ConfirmationUnavailable", "Scene.OpenRack", ""):
            trace = preflight()
            trace.nodes[2] = node(name, "Click")
            self.assertFalse(recovery._unsent(trace))
        trace = preflight()
        del trace.nodes[2]
        self.assertTrue(recovery._unsent(trace))
        trace.nodes[1] = node("Scene.ShopChoice", "Click")
        self.assertFalse(recovery._unsent(trace))

    def test_ambiguous_status_propagates(self):
        for error in ("Shop purchase did not complete for engine slot 0 (last node: Observe.UnexpectedScreen)",
                      "Purchase confirmation did not open for engine slot 0; no confirmation sent",
                      "The direction picker opened, but its swipe center could not be located",
                      "STOP-MUMU"):
            self.bridge = Obj(dispatch=Mock(side_effect=RuntimeError(error)))
            recovery._install(self.bridge, Obj(run_task=Mock()), self.guard)
            for command in ("buy", "move"):
                with self.assertRaises(RuntimeError):
                    self.step(sample(command))
        self.guard.assert_not_called()

    def test_wrong_round_scene_stop_and_unfinished_action(self):
        for change in (lambda l: l.stop_event.set(),
                       lambda l: setattr(l.observe, "return_value", "directionPicker"),
                       lambda l: l._observation.update(round=10),
                       lambda l: l._observation.update(canReady=False),
                       lambda l: l.facts.update(screen="unknown"),
                       lambda l: l.facts.update(rewardPending=True),
                       lambda l: setattr(l.state, "pending_action", {"action": "layout"}),
                       lambda l: setattr(l.state, "dirty_areas", ["hand"])):
            live = sample("move")
            change(live)
            with self.assertRaises(RuntimeError):
                self.step(live)
            live.log.assert_not_called()

    def test_preserves_guard_and_deadline(self):
        live = sample("move")
        self.guard.side_effect = RuntimeError("foreground")
        with self.assertRaisesRegex(RuntimeError, "foreground"):
            self.step(live)
        self.guard.side_effect = None
        live.state.check_prep_time.side_effect = RuntimeError("cutoff")
        with self.assertRaisesRegex(RuntimeError, "cutoff"):
            self.step(live)
        live.observe.assert_not_called()

    def test_desktop_joint_recovery_checks_time_before_and_after_observing(self):
        for times, reads in [([None], 0), ([115], 0), ([130, 113], 1), ([130, 125], 1)]:
            live = sample("move")
            live.clock, live.gd = object(), Obj(boss_round=14, hidden_round=15)
            live.prep_deadline = Mock(side_effect=times)
            with patch.object(recovery, "perf_counter", return_value=100):
                if times[-1] == 125:
                    self.assertEqual(self.step(live), "Live.Yield")
                else:
                    with self.assertRaises(RuntimeError):
                        self.step(live)
                    live.log.assert_not_called()
            self.assertEqual(live.observe.call_count, reads)


def replay():
    """Exercise Live.Step from unknown screen through the real device_action boundary.

    A static frame cannot animate. The simulated drag never opens a picker, and
    the simulated previous shop offer deliberately differs from the visible one.
    """
    kit = ROOT / ".runtime/ark-full/ArkHarness"
    sys.path.insert(0, str(kit))
    os.environ["ARK_HARNESS_CONFIG"] = str(ROOT / ".runtime/ladder/solo.yaml")
    os.environ["PATH"] = str(kit / "runtime") + os.pathsep + os.environ["PATH"]
    import numpy as np
    from PIL import Image
    from harness.config import settings
    from harness.live import Live
    from harness.core.checkpoint import GameState
    from harness.screen import capture, commander, live_bridge
    from harness.screen.native import OfflineController

    def frame(token):
        files = (kit / "logs/live/strong/maa/on_error").glob(f"2026.12.21-02.{token}*.png")
        with Image.open(next(files)) as im:
            return np.asarray(im.convert("RGB"))[:, :, ::-1].copy()

    class Static(OfflineController):
        gestures = 0

        def touch_down(self, *args, **kwargs):
            self.gestures += 1
            return True

        def touch_move(self, *args, **kwargs):
            return True

        def touch_up(self, *args, **kwargs):
            return True

    ctrl = Static(frame("20.05.421"))
    ctrl.set_screenshot_use_raw_size(True)
    assert ctrl.post_connection().wait().succeeded
    recovery.install()
    with (tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
          patch.object(capture, "connect", side_effect=AssertionError("No devices")),
          patch.object(commander, "build_card_templates", return_value=None)):
        ses = capture.session(controller=ctrl, catalog=settings("paths").catalog, log_dir=Path(tmp))
        ses.reader.shop_level_hint = 4
        for rnd, token in [(8, "20.05.421"), (9, "23.15.315"), (10, "28.11.937")]:
            ctrl.image = frame(token)
            live = object.__new__(Live)  # No startup, policy, real controller or checkpoint.
            live.tasker, live.reader = ses.tasker, ses.reader
            live.stop_event, live.log, live.save = Event(), Mock(), Mock()
            live.track = Mock()
            live.track.deployed_chess_count.return_value = 5
            live.track._loc_by_uid.return_value = dict(area="hand", idx=8, piece=Obj(id="A", kind="chess"))
            live.track.gd.chess.return_value = dict(name="A")
            live.state = GameState(game=2, round=rnd, prep_round=rnd, holdings_round=rnd,
                                   band_id="fixture", lp0=18, mode_id="mode_single_17")
            stage = "act3autochess_m05"
            offer = dict(kind="chess", id="unmatched", price=3)
            live.model_state = live.observed = dict(match=dict(stageId=stage, round=rnd),
                                                    self=dict(deployCount=5, shop=dict(slots=[offer])))
            live.facts = dict(previous="Prep.ShopNext" if rnd == 10 else "Prep.BoardNext",
                              screen="unknown", start="current", hasCheckpoint=False, loop=False,
                              multi=False, confirm=False, limit=False, collected=False, fullScan=False,
                              rewardKind=None, rewardEffect=None)
            drag = dict(heightCorrection=[], groundCenters=[[9, 3, 558, 283]])
            live.board_calibration = Mock(return_value=dict(stageId=stage, views=dict(drag=drag)))
            live.command = (dict(name="buy", slot=0) if rnd == 10 else
                            dict(name="move", uid=4, to=dict(area="board", row=9, col=3), dir="UP"))
            live.io_decide = lambda: live.facts.update(command=live.command["name"], moveVisits=0)
            live.gd = Obj(mode={"rounds": {str(rnd): {}}})
            live.action = 1
            live.policy_action_name = Mock(return_value="buy")
            live.action_areas = Mock(return_value=("hand",))
            live.tactic_chess_purchase = Mock(return_value=False)
            live.read = Mock(return_value=live.observed)
            live.apply_round_promotions = Mock()
            before = ctrl.gestures
            result = live_bridge.dispatch(live, "Live.Step", live.facts)
            assert result == "Live.Yield" and live.state.pending_action is None
            assert live.state.dirty_areas == (["hand"] if rnd == 10 else ["board", "hand"])
            assert live.state.actions == 0 and ctrl.gestures - before == (0 if rnd == 10 else 1)
            print(rnd, result, live.log.call_args.args[0]["result"]["reason"], live.state.dirty_areas)
            # Check the actual next pipeline edge. Static images cannot open
            # the rack or show inventory details, so stop at the mandatory
            # reconciliation boundary, before any new decision can run.
            class Reconcile(Exception):
                pass

            live.facts.update(previous=result, screen="unknown")
            live.io_shop_entry = lambda _: live.facts.update(phaseNode="Scene.RackVisible")
            live.io_dirty = Mock(side_effect=Reconcile)
            live.io_decide = Mock(side_effect=AssertionError("Stale decision"))
            live.read.reset_mock()
            try:
                live_bridge.dispatch(live, "Live.Step", live.facts)
            except Reconcile:
                live.read.assert_called_once_with(entry="Screen.ReadPreparation")
                live.io_dirty.assert_called_once()
                live.io_decide.assert_not_called()
            else:
                raise AssertionError("Recovery skipped the ledger refresh")


if __name__ == "__main__":
    if sys.argv[1:] == ["--frames"]:
        replay()
    else:
        unittest.main()
