"""Offline callbacks, no controller or third-party dependencies required."""
from contextlib import contextmanager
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
import desktop_task_stop as stop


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
                       req=dict(mode="joint"), state=NS(round=9, holdings_round=9, dirty_areas=[]),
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

    def test_only_bound_rack_tasks_receive_local_abort(self):
        runner = NS(_run=lambda port, name, cfg: cfg)
        stop._install(runner, self.live.guard)
        def run(name, arg):
            return runner._run(self.live.tasker, name, arg)
        config = overrides()
        with rack.monitor(self.live):
            self.assertIs(run("Shop.Refresh", config), config)
            with self.assertRaises(RuntimeError):
                run("Equip.Destroy", config)
            with self.session.bind("ArkEquip", self.callback):
                for name in ("Equip.Hand", "Equip.Board", "Equip.Destroy"):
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


if __name__ == "__main__":
    unittest.main()
