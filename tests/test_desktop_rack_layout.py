"""Offline callbacks, no controller or third-party dependencies required."""
from contextlib import contextmanager
from importlib.util import find_spec
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP/"tools"))
import desktop_rack_layout as rack
import desktop_rack_pc as blue
import desktop_rack_receipt as receipt
from desktop_clock import PrepClock
import desktop_task_stop as stop

# Load once, before setUp patches sys.modules for the native callback stubs.
if find_spec("numpy") is not None:
    import numpy as np
else:
    np = None


class Session:
    def __init__(self):
        self._recognizers = {}

    @contextmanager
    def bind(self, name, recognition):
        self._recognizers[name] = NS(active=recognition)
        try:
            yield
        finally:
            del self._recognizers[name]


def overrides(prefix="Equip", sx=522):
    return {prefix+".Pick": {"target": [sx, 402]}, prefix+".Lift": {"target": [sx+5, 456]}}


class Rack(unittest.TestCase):
    def setUp(self):
        self.session = Session()
        self.reader = NS(slots={"equipment": {"centersByView": {"shopExpanded": rack.CENTERS}}})
        cmd = dict(name="equip", itemUid=20, targetUid=2)
        self.live = NS(reader=self.reader, tasker=NS(screen_recognizers=self.session),
                       req=dict(mode="joint"), state=NS(round=9, clock_round=9, holdings_round=9, dirty_areas=[]),
                       clock=PrepClock(), prep_deadline=Mock(return_value=rack.time.perf_counter()+60),
                       gd=NS(boss_round=14, hidden_round=15), command=cmd,
                       row=dict(command=cmd, decision="prep", round=9), facts={},
                       guard=Mock(), model_state={"self": dict(deployField="normal")})
        self.callback = NS(reader=self.reader, centers=rack.CENTERS, bare_slot=0, expected_hud=(9, 3),
                           item_slot=0, item_name="lens", expected_round=9, analyze=Mock(return_value="native"))
        self.frame = NS(hit=lambda key: key in self.hits, image=Mock(__getitem__=Mock(return_value="RGB")))
        self.rows = [dict(slot=i, occupied=i == 0, confidence=.95, p_empty=.01,
                          candidates=[dict(name="lens")]) for i in range(5)]
        self.icons = NS(recognize=Mock(return_value=self.rows))
        self.hits = {"Shop.Expanded"}
        self.native = NS(Frame=lambda context, image: self.frame)
        self.reader_api = NS(empty_rack_slots=Mock(return_value=[]), hud_status=Mock(return_value=(9, 3)),
                             equipment_recognizer=Mock(return_value=self.icons))
        self.shop = NS(shop_reward_phase=Mock(return_value=False))
        self.owner = NS(_own_hud=Mock())
        patches = (patch.dict(sys.modules, {"harness.screen.equipment_read": self.reader_api,
                                           "harness.screen.native": self.native,
                                           "harness.screen.read": self.shop, "desktop_recovery": self.owner}),
                   patch.object(rack, "position", return_value="standard"))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def call(self, name, kind):
        arg = NS(custom_recognition_param=json.dumps(kind), image=self.frame.image)
        return self.session._recognizers[name].active.analyze(None, arg)

    def test_optional_only(self):
        for field in ("bossLeft", "bossRight", "normal", None):
            self.live.model_state["self"]["deployField"] = field
            for operation in ("destroy", "equip", "g.equip", "g.destroy", "buy", "ready", "end", "move"):
                self.live.command["name"] = operation
                for boss in (False, True):
                    self.assertEqual(rack.intercept(self.live, boss=boss, deployed=7, can_ready=True),
                                     (field != "normal" or boss) and operation.split(".")[-1] in ("equip", "destroy"))
        self.live.command["name"] = "equip"
        self.live.req["mode"] = "solo"
        self.assertFalse(rack.intercept(self.live, boss=True, deployed=7, can_ready=True))

    def test_ready_evidence_rejects_wrong_slot_target_or_round(self):
        from desktop_joint_audit import _rack_ready
        own = dict(deployField="bossRight", deployCount=1, canReady=True,
                   board=[dict(uid=2, kind="chess")], hand=[], temp=[dict(uid=20, kind="item")])
        row = dict(decision="prep", decisionSource="rack-guard", round=14,
                   state={"match": dict(round=14), "self": own},
                   rackGuard=dict(task="proposal", reason="leader", field="bossRight"),
                   proposedCommand=self.live.command, proposedAction="equip",
                   alphaArk=dict(action=dict(kind="equip", item=20, target=2)),
                   action="ready", command={"name": "ready"}, actionId=None)
        self.assertTrue(_rack_ready(row))
        for changes in (dict(round=13), dict(decisionSource="clock"), dict(command=self.live.command),
                        dict(proposedCommand=dict(name="equip", itemUid=20, targetUid=5))):
            self.assertFalse(_rack_ready({**row, **changes}))
        own["temp"] = [None]*5 + own["temp"]
        self.assertFalse(_rack_ready(row))

    def test_never_replace_submitted_or_unresolved_action(self):
        for deployed, ready in ((0, True), (7, False), (True, True)):
            with self.assertRaises(RuntimeError):
                rack.intercept(self.live, boss=True, deployed=deployed, can_ready=ready)
        for key in ("pending_action", "end_round", "layout_before", "pending_equipment_reward"):
            setattr(self.live.state, key, {})
            with self.assertRaises(RuntimeError):
                rack.intercept(self.live, boss=True, deployed=8, can_ready=True)
            delattr(self.live.state, key)
        self.live.row["result"] = None
        with self.assertRaises(RuntimeError):
            rack.intercept(self.live, boss=True, deployed=7, can_ready=True)

    def test_local_bind_restored(self):
        with rack.monitor(self.live):
            with self.assertRaises(RuntimeError), rack.monitor(self.live):
                self.fail()
            with self.session.bind("ArkShop", self.callback):
                self.assertIs(self.session._recognizers["ArkShop"].active, self.callback)
            with self.session.bind("ArkEquip", self.callback):
                self.assertEqual(self.call("ArkEquip", "before"), "native")
        self.assertEqual(set(vars(self.session)), {"_recognizers"})
        self.live.req["mode"] = "solo"
        with rack.monitor(self.live):
            self.assertNotIn("bind", vars(self.session))

    def test_pose_or_obstruction_prevents_down(self):
        for node in ("Screen.BossRight", "Screen.EnemyPanel", "Shop.DismissibleDetails", "Scene.Obstruction",
                     "Equip.DragHint", "Multi.Spectating", "Screen.ReturnToDecision"):
            self.hits.add(node)
            with self.assertRaises(RuntimeError), rack.monitor(self.live), self.session.bind("ArkEquip", self.callback):
                self.assertIsNone(self.call("ArkEquip", "before"))
            self.hits.remove(node)
        self.callback.analyze.assert_not_called()

    def test_unverified_shop_never_reaches_native_cache(self):
        for result in (True, None):
            self.shop.shop_reward_phase.return_value = result
            with self.assertRaisesRegex(RuntimeError, "shop"), rack.monitor(self.live), \
                    self.session.bind("ArkEquipmentRead", self.callback):
                self.assertIsNone(self.call("ArkEquipmentRead", "bare"))
        self.callback.analyze.assert_not_called()

    def test_single_skip_refusal_is_sticky_until_task_end(self):
        for pos in ("unknown", "shifted"):
            with self.assertRaisesRegex(RuntimeError, pos), rack.monitor(self.live), \
                    self.session.bind("ArkEquipmentRead", self.callback):
                with patch.object(rack, "position", return_value=pos):
                    self.assertIsNone(self.call("ArkEquipmentRead", "bareSlot"))
                self.assertIsNone(self.call("ArkEquipmentRead", "before"))
        self.callback.analyze.assert_not_called()

    def test_unknown_phase_requires_pc_abyss_owner_and_clear_button(self):
        self.shop.shop_reward_phase.return_value = None
        self.live.req["device"] = "pc"
        self.live.guard.pc = True
        self.live.state.mode_id = self.reader.mode_id_hint = "mode_multi_abyss"
        self.frame.image.shape = (720, 1280, 3)
        self.frame.image.dtype.name = "uint8"
        self.frame.text = Mock(return_value="冻结")
        def reason():
            return rack._reason(self.live, self.callback, False, self.frame)
        with patch.object(blue, "_button", return_value=True) as button, \
                patch.object(blue, "_blocked", return_value=False) as blocked:
            self.assertIsNone(reason())
            self.frame.text.assert_called_once_with("Shop.FreezeText", min_score=.90)
            self.shop.shop_reward_phase.return_value = True
            self.assertEqual(reason(), "shop")
            self.shop.shop_reward_phase.return_value = None
            for obj, name, value in ((button, "return_value", False), (blocked, "return_value", True),
                                     (self.frame.text, "return_value", "解冻"), (self.live.guard, "pc", False),
                                     (self.reader, "mode_id_hint", ""), (self.live.state, "mode_id", "other"),
                                     (self.live.state, "pending_equipment_reward", {})):
                with self.subTest(name=name, value=value), patch.object(obj, name, value, create=True):
                    self.assertEqual(reason(), "shop")
                button.return_value, blocked.return_value = True, False
                self.frame.text.return_value = "冻结"
                self.assertIsNone(reason())
            with patch.dict(self.live.req, device="adb"):
                self.assertEqual(reason(), "shop")
            for key in ("rewardVisible", "rewardPending", "equipmentReward", "levelPreview"):
                with patch.dict(self.live.facts, {key: True}):
                    self.assertEqual(reason(), "shop")
            self.hits.add("Multi.Spectating")
            self.assertEqual(reason(), "spectator")
            self.hits.clear()
            self.assertEqual(reason(), "obstructed")

    if np is not None:  # Included in the shipped offline runtime.
        def test_tier_strokes_are_an_independent_empty_slot_veto(self):
            for pc, x, y in ((True, 805, 333), (False, 802, 324)):
                a = np.full((720, 1280, 3), 180, dtype=np.uint8)
                center = rack.CENTERS[4]
                a[y-10:y+11, x-10:x+11] = 21
                self.assertFalse(receipt.marker(a, center, pc))
                a[y-5:y+6, x] = 210
                self.assertTrue(receipt.marker(a, center, pc))
                self.assertTrue(receipt.conflict(a, center, pc))
                a[y-10:y+11, x-10:x+11] = 180
                self.assertFalse(receipt.conflict(a, center, pc))

        def test_blue_keys_and_overflow_pixels(self):
            a = np.zeros((720, 1280, 3), dtype=np.uint8)
            a[467:490, 1054:1066] = (112, 42, 20)
            for x in (1015, 1034):
                for y in (464, 480):
                    a[y:y+8, x:x+8] = (247, 199, 44)
            self.assertFalse(blue._button(a))
            for x in (1065, 1200):
                a[513:521, x-3:x+3] = 221
            self.assertTrue(blue._button(a))
            a[508:533, 430:455] = (18, 25, 148)
            self.assertFalse(blue._blocked(a))
            a[508:533, 430:852] = (18, 25, 148)
            self.assertTrue(blue._blocked(a))
            a[467:490, 1054:1066] = (114, 114, 114)
            self.assertFalse(blue._button(a))

    def test_deadline_cannot_be_extended_or_recovered_by_retry(self):
        with patch.object(rack.time, "perf_counter", return_value=100), rack.monitor(self.live):
            for deadline in (None, True, float("nan"), float("inf"), 99, 112):
                self.live.prep_deadline.return_value = deadline
                with self.assertRaisesRegex(RuntimeError, "deadline"), self.session.bind("ArkEquip", self.callback):
                    self.live.prep_deadline.return_value = 160
                    self.assertIsNone(self.call("ArkEquip", "before"))
                    self.assertIsNone(self.call("ArkEquip", "before"))
            with patch.object(self.live, "clock", None), self.assertRaisesRegex(RuntimeError, "deadline"), \
                    self.session.bind("ArkEquip", self.callback):
                self.assertIsNone(self.call("ArkEquip", "before"))
            self.callback.analyze.assert_not_called()
            self.live.prep_deadline.return_value = 112.01
            with self.session.bind("ArkEquip", self.callback):
                self.assertEqual(self.call("ArkEquip", "before"), "native")

    def test_slow_callback_cannot_press_or_strand_a_held_item(self):
        self.live.prep_deadline.return_value = 160
        with patch.object(rack.time, "perf_counter") as now, rack.monitor(self.live):
            for name, release in (("ArkEquip", "handHighlight"), ("ArkEquipmentRead", "name")):
                now.return_value = 100
                def stall(*args):
                    now.return_value = 158
                    return "native"
                self.callback.analyze.side_effect = stall
                with self.assertRaisesRegex(RuntimeError, "deadline"), self.session.bind(name, self.callback):
                    if name == "ArkEquipmentRead":
                        rack.options(self.session, "EquipmentRead.ScanSlot", overrides("EquipmentRead"))
                    self.assertIsNone(self.call(name, "before"))
                    self.assertEqual(self.call(name, release), "native")

    def test_earlier_deadline_changed_round_or_stop_denies_press(self):
        self.live.prep_deadline.return_value = 160
        state = self.live.state
        with patch.object(rack.time, "perf_counter", return_value=100), rack.monitor(self.live):
            for target, key, value in ((self.live.prep_deadline, "return_value", 105), (state, "game", 2),
                                       (state, "clock_round", 7), (state, "round", 10),
                                       (self.live, "stop_event", NS(is_set=lambda: True))):
                with self.assertRaisesRegex(RuntimeError, "deadline"), self.session.bind("ArkEquip", self.callback):
                    with patch.object(target, key, value, create=True):
                        self.assertIsNone(self.call("ArkEquip", "before"))
        self.callback.analyze.assert_not_called()

    def test_reject_empty_source_or_stale_round_and_callback_error(self):
        self.rows[0]["occupied"] = False
        for hud, why in ((None, "hud"), ((8, 3), "hud"), ((9, 3), "empty")):
            self.reader_api.hud_status.return_value = hud
            with self.assertRaisesRegex(RuntimeError, why), rack.monitor(self.live), \
                    self.session.bind("ArkEquip", self.callback):
                self.assertIsNone(self.call("ArkEquip", "before"))
        self.owner._own_hud.side_effect = RuntimeError("spectator")
        with self.assertRaisesRegex(RuntimeError, "unverified"), rack.monitor(self.live), \
                self.session.bind("ArkEquip", self.callback):
            self.assertIsNone(self.call("ArkEquip", "before"))
        self.callback.analyze.assert_not_called()

    def test_ambiguous_icon_is_not_a_positive_match(self):
        original = self.rows[0]
        self.assertIsNone(rack._source(self.rows, 0, "lens"))
        for changes in (dict(occupied=False), dict(confidence=float("nan")), dict(confidence=.79),
                        dict(p_empty=.1), dict(p_empty=-1), dict(candidates=[]),
                        dict(candidates=[dict(name="lens"), dict(name="other")]), dict(slot=1)):
            self.rows[0] = {**original, **changes}
            self.assertTrue(rack._source(self.rows, 0, "lens"))
        self.rows[0] = original
        self.assertTrue(rack._source(self.rows, 0, "other"))
        self.assertTrue(rack._source(self.rows[:-1], 0, "lens"))
        self.assertTrue(rack._source(self.rows, True, "lens"))

    def test_no_icon_model_does_not_guess(self):
        self.reader_api.equipment_recognizer.return_value = None
        with self.assertRaisesRegex(RuntimeError, "model"), rack.monitor(self.live), \
                self.session.bind("ArkEquip", self.callback):
            self.assertIsNone(self.call("ArkEquip", "before"))
        self.callback.analyze.assert_not_called()

    def test_final_guard_cancels_stale_permission(self):
        self.live.guard.check.side_effect = [None, RuntimeError("stopped"), RuntimeError("stopped")]
        with self.assertRaisesRegex(RuntimeError, "stopped"), rack.monitor(self.live), \
                self.session.bind("ArkEquip", self.callback):
            self.assertIsNone(self.call("ArkEquip", "before"))

    def test_release_paths_not_gated_by_changed_image(self):
        self.hits.clear()
        with rack.monitor(self.live):
            with self.session.bind("ArkEquip", self.callback):
                for kind in ("handHighlight", "expandedHandHighlight"):
                    self.assertEqual(self.call("ArkEquip", kind), "native")
            with self.assertRaisesRegex(RuntimeError, "unconfirmedLift"), self.session.bind("ArkEquipmentRead", self.callback):
                self.assertEqual(self.call("ArkEquipmentRead", "name"), "native")
                self.assertEqual(self.call("ArkEquipmentRead", "empty"), "native")
        self.live.guard.check.assert_called_once()

    def hand_config(self):
        views = {"drag": [[100+i*100, 609] for i in range(10)],
                 "shopExpanded": [[180+i*80, 482] for i in range(10)]}
        self.reader.slots["hand"] = {"centersByView": views}
        piece = NS(uid=2, id="operator", kind="chess")
        self.live.track = NS(hand=[None]*9+[piece])
        self.live._equipment = NS(target=dict(area="hand", idx=9, piece=piece), piece=piece,
                                  rnd=9, slot=0, name="lens")
        return {**overrides(), "Equip.Hover": {"target": views["drag"][9]},
                "Equip.HoverExpandedHand": {"target": views["shopExpanded"][9]}}

    def test_verify_recipient_before_lift_not_by_drag_color(self):
        config = self.hand_config()
        good = dict(screenSlot=9, status="occupied", source="bench", id="operator",
                    candidateIds=["operator"], confidence=.98)
        with rack.monitor(self.live), patch.object(receipt, "badge", return_value=209), \
                patch.object(receipt, "marker", return_value=True), \
                patch("desktop_bench.source_slot") as read:
            for bad in (None, dict(status="empty"), dict(screenSlot=7), dict(id="other"),
                        dict(candidateIds=["operator", "other"]), dict(confidence=.79)):
                read.return_value = None if bad is None else {**good, **bad}
                with self.assertRaisesRegex(RuntimeError, "recipient"), self.session.bind("ArkEquip", self.callback):
                    rack.options(self.session, "Equip.Hand", config)
                    self.assertIsNone(self.call("ArkEquip", "before"))
            read.return_value = good
            with self.assertRaisesRegex(RuntimeError, "recipient"), self.session.bind("ArkEquip", self.callback):
                rack.options(self.session, "Equip.Hand", config)
                piece = self.live.track.hand[9]
                self.live.track.hand[9] = None
                self.assertIsNone(self.call("ArkEquip", "before"))
                self.live.track.hand[9] = piece
            self.callback.analyze.assert_not_called()
            with self.session.bind("ArkEquip", self.callback):
                rack.options(self.session, "Equip.Hand", config)
                self.assertEqual(self.call("ArkEquip", "before"), "native")
                read.assert_called_with(self.reader, self.frame.image, 9, view="shopExpanded")

    def test_cursor_like_icon_cannot_press_without_marker(self):
        with patch.object(receipt, "badge", return_value=117), patch.object(receipt, "marker", return_value=False), \
                rack.monitor(self.live), \
                self.assertRaisesRegex(RuntimeError, "badge"), self.session.bind("ArkEquip", self.callback):
            rack.options(self.session, "Equip.Board", overrides())
            self.assertIsNone(self.call("ArkEquip", "before"))
        self.callback.analyze.assert_not_called()

    def test_pc_bare_scan_does_not_skip_visible_badge(self):
        self.live.guard.pc = True
        self.callback.analyze.return_value = NS(detail={"empty": [0]})
        with rack.monitor(self.live), patch.object(receipt, "badge", return_value=247) as mark, \
                patch.object(receipt, "marker", return_value=False) as stroke:
            for kind in ("bare", "bareSlot"):
                with self.assertRaisesRegex(RuntimeError, "badge"), self.session.bind("ArkEquipmentRead", self.callback):
                    self.assertIsNone(self.call("ArkEquipmentRead", kind))
            mark.return_value = 160
            with self.session.bind("ArkEquipmentRead", self.callback):
                self.assertEqual(self.call("ArkEquipmentRead", "bare").detail["empty"], [0])
            self.live.guard.pc = False
            stroke.return_value = True
            with self.assertRaisesRegex(RuntimeError, "badge"), self.session.bind("ArkEquipmentRead", self.callback):
                self.assertIsNone(self.call("ArkEquipmentRead", "bare"))

    def test_inconsistent_hand_positions_cannot_start_task(self):
        config = self.hand_config()
        with rack.monitor(self.live), self.session.bind("ArkEquip", self.callback):
            for target in (None, [740, 482], [900, 482.0], [0, 0]):
                config["Equip.HoverExpandedHand"]["target"] = target
                with self.assertRaises(RuntimeError):
                    rack.options(self.session, "Equip.Hand", config)

    def test_only_bound_rack_tasks_receive_local_abort(self):
        class Blocked(dict):
            def finished(self, *names):
                return False
        runner = NS(_run=lambda port, name, cfg: Blocked(cfg) if "Desktop.RackBlocked" in cfg else cfg)
        stop._install(runner, self.live.guard)
        def run(name, arg):
            return runner._run(self.live.tasker, name, arg)
        config = overrides()
        with rack.monitor(self.live):
            self.assertIs(run("Shop.Refresh", config), config)
            with self.assertRaises(RuntimeError):
                run("Equip.Destroy", config)
            with self.session.bind("ArkEquip", self.callback):
                for name in ("Equip.Board", "Equip.Destroy"):
                    task = run(name, config)
                    self.assertEqual(task["Desktop.RackBlocked"]["action"], "DoNothing")
                    self.assertEqual(task["Scene.RackAccess"]["next"], ["[Anchor]Scene.Command", "Desktop.RackBlocked"])
                    self.assertNotIn("Equip.Drop", task)
                    with self.assertRaises(RuntimeError):
                        run(name, overrides(sx=602))
            with self.session.bind("ArkEquipmentRead", self.callback):
                req = run("EquipmentRead.ScanSlot", overrides("EquipmentRead"))
                self.assertNotIn("EquipmentRead.Release", req)
                self.assertEqual(self.call("ArkEquipmentRead", "before"), "native")
        self.assertEqual(config, overrides())
        self.assertIs(run("Equip.Board", config), config)


class ReadBack(unittest.TestCase):
    def setUp(self):
        self.probe = NS(expected_round=11, item_slot=3, item_name="coin", expected_gain=1, gain_range=None)
        empty = [dict(slot=i, occupied=False, confidence=.9999, p_empty=.9999,
                      candidates=[], icon_id=None) for i in range(5)]
        full = list(empty)
        full[3] = dict(slot=3, occupied=True, confidence=.99, p_empty=.001,
                       candidates=[{"name": "coin"}], icon_id="coin")
        self.before = dict(rows=full, badge=214, marker=True, hud=(11, 7))
        self.after = dict(rows=empty, badge=23, marker=False, hud=(11, 8))
        self.e = NS(slot=3, rnd=11, name="coin", item=1, piece=NS(uid=2), execution=NS(reward=None), replace=None,
                    receipt=dict(itemSlot=3, name="coin", before=dict(round=11, funds=7),
                                 after=None, attachmentVerified=False))
        self.live = NS(req={"mode": "joint"}, state=NS(round=11), _equipment=self.e,
                       row={}, guard=Mock())
        self.checked = NS(before=self.before, index=3, probe=self.probe, live=self.live, reading=False,
                          denied=None, in_time=Mock(return_value=True))
        self.session = NS(desktop_rack_task=("ArkEquip", self.checked), desktop_rack_owner=self.live,
                          _recognizers={"ArkEquip": NS(active=self.checked)})
        self.inputs = []

    def test_real_gain_bounds_and_contradictions(self):
        for delta, gain, bounds, valid in (
            (1, 1, None, True), (0, 1, None, False), (2, 1, None, False),
            (0, None, None, True), (-1, None, None, False), (3, None, (1, 3), True),
            (4, None, (1, 3), False), (1, None, (2, None), False), (4, None, (2, None), True),
            (2, None, (True, None), False), (2, 2, (1, 1), False), (1, True, None, False)):
            self.assertEqual(receipt._funds(7, 7+delta, gain, bounds), valid)
        self.assertFalse(receipt._funds(True, 2, 1, None))
        self.assertFalse(receipt._funds(1, float("nan"), None, None))

    def test_marker_can_veto_high_confidence_false_empty(self):
        for marker in (145, 210, 289, 300, True, -1, float("nan")):
            self.assertEqual(receipt.compare(self.before, dict(self.after, badge=marker), 3, self.probe), "badge")
        self.assertEqual(receipt.compare(self.before, self.before, 3, self.probe), "source")
        self.assertEqual(receipt.compare(self.before, dict(self.after, marker=True), 3, self.probe), "badge")
        self.assertIsNone(receipt.compare(self.before, self.after, 3, self.probe))
        self.assertEqual(receipt.compare(self.before, dict(self.after, hud=(12, 8)), 3, self.probe), "round")
        self.after["rows"][4] = dict(self.before["rows"][3], slot=4)
        self.assertEqual(receipt.compare(self.before, self.after, 3, self.probe), "neighbour")

    def run_job(self, snapshots, terminal="Equip.Submitted", entry="Equip.Board"):
        def recognize(live, probe, reading, frame, *, snapshot, after):
            self.assertTrue(after)
            self.assertFalse(reading)
            if isinstance(frame, str):
                return frame
            snapshot.update(frame)
        def observe(tasker, node, override):
            self.inputs.append(node)
            self.assertEqual(node, receipt.INSPECT)
            self.assertEqual(override[node]["action"], "DoNothing")
            self.assertEqual(override[node]["next"], [])
            receipt.observe(self.checked, snapshots.pop(0))
            return NS(finished=lambda key: key == node)
        with patch.object(rack, "_reason", side_effect=recognize), patch.object(receipt.time, "sleep"):
            receipt.verify(self.session, observe, None, entry, NS(finished=lambda key: key == terminal))

    def test_one_passive_retry_then_record_measured_hud(self):
        self.run_job([self.before, self.after])
        self.assertEqual(len(self.inputs), 2)
        receipt.finish(self.live)
        self.assertEqual(self.e.receipt["after"], dict(round=11, funds=8))
        self.assertEqual(self.e.receipt["rackReceipt"]["reads"], 2)
        self.assertIs(self.e.receipt["attachmentVerified"], False)
        with self.assertRaises(RuntimeError):
            receipt.finish(self.live)

    def test_frozen_after_release_blocks_ledger(self):
        with self.assertRaisesRegex(RuntimeError, "source"):
            self.run_job([self.before, self.before])
        self.assertEqual(len(self.inputs), 2)
        self.assertNotIn("rackReceipt", self.live.row)
        self.assertFalse(self.checked.inspecting)
        with self.assertRaises(RuntimeError):
            receipt.finish(self.live)

    def test_late_renewed_or_spectator_view_cannot_continue(self):
        self.checked.in_time.side_effect = [True, False]
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            self.run_job([self.after])
        self.assertNotIn("rackReceipt", self.live.row)
        self.assertEqual(len(self.inputs), 1)
        self.checked.denied = None
        self.checked.in_time.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "spectator"):
            self.run_job(["spectator", self.after])
        self.assertEqual(len(self.inputs), 2)

    def test_cancel_and_choice_cannot_invent_receipt(self):
        self.run_job([], "Board.CancelDrag")
        self.e.replace = NS(uid=20)
        self.run_job([])
        receipt.finish(self.live)
        self.e.replace, self.e.execution.reward = None, "chess"
        self.run_job([])
        receipt.finish(self.live)
        self.assertEqual(self.inputs, [])
        self.assertNotIn("rackReceipt", self.live.row)

    def test_destroy_cannot_reuse_previous_choice(self):
        self.e.execution.reward = "chess"
        self.probe.expected_gain = None
        self.run_job([dict(self.after, hud=(11, 7))], entry="Equip.Destroy")
        self.assertIn("rackReceipt", self.live.row)
        self.assertFalse(hasattr(self.e, "desktop_rack_receipt"))

    def test_real_gesture_needs_consistent_source_record_for_new_audit(self):
        from desktop_joint_audit import _gameplay
        self.run_job([self.after])
        receipt.finish(self.live)
        row = dict(self.live.row, t=1800000010, decision="prep", round=11,
                   command=dict(name="equip", itemUid=1, targetUid=2),
                   result=dict(self.e.receipt, item=1, target=2, consumed=True))
        rows = [dict(t=1800000000, decision="prep start"), row]
        gestures = [(1800000009, "equip")]
        self.assertEqual(_gameplay(rows, gestures, strict_rack=True)[11], 1)
        for change in (dict(slot=2), dict(round=10), dict(badgeAfter=200), dict(fundsAfter=9), dict(reads=True)):
            row["rackReceipt"] = {**self.e.receipt["rackReceipt"], **change}
            self.assertFalse(_gameplay(rows, gestures, strict_rack=True))
        del row["rackReceipt"]
        self.assertFalse(_gameplay(rows, gestures, strict_rack=True))
        self.assertTrue(_gameplay(rows, gestures))


if __name__ == "__main__":
    unittest.main()
