"""Synthetic recognition trees, no game, resources or device required."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP / "tools"))
import desktop_shop_gate as gate


def node(kind="OCR", **params):
    return {"recognition": {"type": kind, "param": params}}


def leaf(name, hit=False):
    matches = [{"text": "yes", "score": 1.0}] if hit else []
    top = matches[0] if hit else None
    return Obj(name=name, algorithm="OCR", reco_id=1, hit=hit,
               box=(1, 2, 3, 4) if hit else None, filtered_results=matches, best_result=top,
               raw_detail={"best": top, "filtered": matches, "all": matches})


def branch(name, kind, *children):
    raw = [dict(name=c.name, algorithm=c.algorithm, reco_id=c.reco_id,
                box=list(c.box) if c.box else None) for c in children]
    return Obj(name=name, algorithm=kind, reco_id=2, hit=False, box=None,
               raw_detail=raw, best_result=Obj(sub_results=children))


class ShopGateTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {key: node() for key in gate.PREFIX + [gate.C, gate.E]}
        self.cfg[gate.D] = node("And", all_of=[gate.E, gate.C])
        self.result = branch(gate.O, "Or", *map(leaf, gate.PREFIX),
                             branch("And", "And", leaf(gate.C)))
        self.run_reco = Mock(return_value=self.result)
        self.ctx = Obj(get_task_job=lambda: Obj(job_id=9), tasker=Obj(resource=Obj(hash="v")),
                       clone=lambda: Obj(run_recognition=self.run_reco))
        self.results = {gate.E: leaf(gate.E, True), gate.C: leaf(gate.C),
                        gate.D: branch(gate.D, "And", leaf(gate.E, True), leaf(gate.C))}
        self.frame = Obj(context=self.ctx, results=self.results, hit=Mock(return_value=True),
                         image=Obj(shape=(720, 1280, 3), dtype=Obj(name="uint8"),
                                   flags=Obj(c_contiguous=True)),
                         _ladder_vision=Obj(matches=Mock(return_value=True)))
        self.order = Obj(reader=Obj(stage_hint="act3autochess_m01", mode_id_hint="mode_multi_funny"),
                         slot=1, expected_round=3, expected_price=2, expected_id="card", reward_kind=None)

    def check(self, expected):
        trace = []
        with patch.object(gate, "active", return_value=self.cfg):
            blocked = gate.obstruction(self.frame, self.order, trace=trace)
        self.assertEqual(trace, [expected])
        self.assertIs(blocked, expected != "reused")
        if expected in ("stock", "fallback", "unavailable"):
            self.frame.hit.assert_called_once_with(gate.O)
        else:
            self.frame.hit.assert_not_called()

    def test_exact_negative_never_inserts_hit(self):
        self.check("reused")
        self.assertNotIn(gate.O, self.results)
        name, im, override = self.run_reco.call_args.args
        self.assertEqual(name, gate.O)
        self.assertIs(im, self.frame.image)
        rules = override[name]["any_of"]
        self.assertEqual(rules[:-1], gate.PREFIX)
        self.assertEqual(rules[-1]["all_of"], [gate.C, gate.E])

    def test_unpinned_profile_stays_native(self):
        self.ctx.get_node_data = lambda name: dict(node(), enabled=True, inverse=False)
        self.assertIsNone(gate.active(self.ctx))
        self.assertTrue(gate.obstruction(self.frame, self.order))
        self.frame.hit.assert_called_once_with(gate.O)
        self.run_reco.assert_not_called()

    def test_other_maps_rewards_and_malformed_orders(self):
        for field, value in [("stage_hint", None), ("mode_id_hint", "other"),
                             ("reward_kind", "free"), ("expected_round", True),
                             ("expected_id", ""), ("slot", 2.0)]:
            with self.subTest(field=field), patch.object(
                    self.order.reader if field.endswith("_hint") else self.order, field, value):
                self.frame.hit.reset_mock()
                self.check("unavailable" if field in ("expected_round", "slot") else "stock")
        self.run_reco.assert_not_called()

    def test_stale_frame_and_preexisting_hit(self):
        self.frame._ladder_vision.matches.return_value = False
        self.check("stock")
        self.frame.hit.reset_mock()
        self.frame._ladder_vision.matches.return_value = True
        self.results[gate.O] = leaf(gate.O)
        self.check("stock")
        self.run_reco.assert_not_called()

    def test_ambiguous_upgrade_or_disagreement(self):
        for text in ("确认升级", "  确认升级  ", "different"):
            self.results[gate.C].raw_detail["all"] = [dict(text=text, score=.8)]
            if text.strip() == "确认升级":
                self.assertFalse(gate.complete(self.results[gate.C], gate.C, self.cfg))
            self.frame.hit.reset_mock()
            self.check("stock")
        self.run_reco.assert_not_called()

    def test_aliased_context_and_clone_error(self):
        self.ctx.clone = lambda: self.ctx
        self.check("unavailable")
        self.frame.hit.reset_mock()
        self.ctx.clone = Mock(side_effect=RuntimeError())
        self.check("unavailable")

    def test_positive_blocks_immediately(self):
        self.result.hit = True
        self.frame.hit.return_value = False
        self.check("blocked")

    def test_changed_proof_or_stale_resource(self):
        self.frame._ladder_vision.matches.side_effect = [True, False]
        self.check("fallback")
        self.frame.hit.reset_mock()
        self.frame._ladder_vision.matches.side_effect = None

        def mutate(*args):
            self.results[gate.D] = deepcopy(self.results[gate.D])
            return self.result
        self.run_reco.side_effect = mutate
        self.check("fallback")
        self.frame.hit.reset_mock()
        self.run_reco.side_effect = lambda *args: (
            setattr(self.ctx.tasker.resource, "hash", "changed") or self.result)
        self.check("fallback")

    def test_missing_wrong_order_or_truncated_result(self):
        self.run_reco.return_value = None
        self.check("fallback")
        self.run_reco.return_value = self.result
        gate.children(self.result)[0].name = gate.PREFIX[1]
        self.frame.hit.reset_mock()
        self.check("fallback")
        self.result.raw_detail.pop()
        self.frame.hit.reset_mock()
        self.check("fallback")

    def test_second_confirmation_must_agree(self):
        last = gate.children(self.result)[-1]
        gate.children(last)[0].raw_detail["all"] = [dict(text="other", score=.6)]
        self.check("fallback")

    def test_paid_order_still_checks_details_then_existing_gate(self):
        self.frame.hit.return_value = False
        trace = []
        with patch.object(gate, "active", return_value=self.cfg):
            self.assertFalse(gate.blocked(self.frame, self.order, trace))
        self.frame.hit.assert_called_once_with(gate.D)
        self.assertEqual(trace, ["reused"])
        self.run_reco.assert_called_once()


class PcRewardGateTests(unittest.TestCase):
    def setUp(self):
        modules = patch.dict(sys.modules, {
            "harness.screen.native": Obj(Frame=Obj),
            "maa.pipeline": Obj(JOr=Obj, JRecognitionType=Obj(Or="Or")),
        })
        modules.start()
        self.addCleanup(modules.stop)
        self.middle = ["ArkAuto.PcMatchInfo", "Screen.EnemyPanelIcon", "Scene.DirectionPicker",
                       "Screen.BondPanel", "Board.SellText"]
        details = ["Screen.OperatorDetailsVisible", "Scene.EquipmentFull", gate.C]
        self.cfg = {k: node() for k in details + self.middle + [gate.E]}
        self.cfg[gate.D] = node("Or", any_of=details)
        self.details = branch(gate.D, "Or", *map(leaf, details))
        self.result = branch("recognition/Or/probe", "Or", self.details, *map(leaf, self.middle))
        self.run = Mock(return_value=self.result)
        self.ctx = Obj(get_task_job=lambda: Obj(job_id=9), tasker=Obj(resource=Obj(hash="v")),
                       run_recognition_direct=self.run)
        self.memo = Obj(nested={}, matches=Mock(return_value=True))
        self.results = {gate.E: leaf(gate.E, True), gate.C: leaf(gate.C)}
        self.frame = Obj(context=self.ctx, results=self.results, hit=Mock(return_value=False),
                         _ladder_vision=self.memo, image=Obj(shape=(720, 1280, 3),
                         dtype=Obj(name="uint8"), flags=Obj(c_contiguous=True)))
        mode, stage = "mode_multi_abyss", "act3autochess_m01"
        reader = Obj(mode_id_hint=mode, stage_hint=stage, offer_kinds={"id": "item"})
        self.session = Obj()
        self.owner = Obj(tasker=Obj(screen_recognizers=self.session), guard=Obj(pc=True),
                         reader=reader, req=dict(mode="joint", device="pc", modeId=mode),
                         state=Obj(mode_id=mode, stage_id=stage, game=2, round=9))
        self.order = Obj(reader=reader, _shop_owner=self.owner, reward_kind="item",
                         expected_id="id", slot=4, expected_round=9, expected_price=0)
        self.session.desktop_wait_owner = self.owner
        self.session._recognizers = {"ArkShopBuy": Obj(active=self.order)}
        self.active = Mock(return_value=self.cfg)

    def check(self, expected="pc-blocked"):
        trace = []
        with patch.object(gate, "active", self.active):
            blocked = gate.blocked(self.frame, self.order, trace)
        self.assertEqual(trace, [expected])
        self.assertIs(blocked, expected != "pc-reused")
        names = [c.args[0] for c in self.frame.hit.call_args_list]
        self.assertEqual(names, {"details": [gate.D], "stock": [gate.D, gate.O]}.get(expected, []))

    def test_exact_negative_checks_every_branch_without_caching(self):
        self.check("pc-reused")
        kind, params, image = self.run.call_args.args
        self.assertEqual(kind, "Or")
        self.assertEqual(params.any_of, [gate.D, *self.middle])
        self.assertIs(image, self.frame.image)
        self.assertEqual(list(self.results), [gate.E, gate.C])
        self.assertFalse(self.memo.nested)
        self.assertEqual(self.active.call_count, 2)
        self.active.assert_called_with(self.ctx, pc=True)

    def test_unpinned_resource_and_other_layouts_keep_original_checks(self):
        self.active.return_value = None
        self.frame.hit.side_effect = [False, True]
        self.check("stock")
        for field, value in (("mode", "single"), ("device", "adb"), ("modeId", "other")):
            with self.subTest(field=field), patch.dict(self.owner.req, {field: value}):
                self.frame.hit.reset_mock()
                self.frame.hit.side_effect = [True]
                self.check("details")
        self.run.assert_not_called()

    def test_wrong_owner_price_round_or_popup_blocks(self):
        for obj, field, value in ((self.session, "desktop_wait_owner", None),
                                  (self.session._recognizers["ArkShopBuy"], "active", Obj()),
                                  (self.order, "expected_price", 1), (self.order, "expected_round", 8),
                                  (self.order, "_prior_popup", True), (self.order, "_joint_selection", True),
                                  (self.order, "reader", Obj()), (self.owner.state, "mode_id", "other")):
            with self.subTest(field=field), patch.object(obj, field, value, create=True):
                self.check()
        self.run.assert_not_called()

    def test_stale_frame_and_preloaded_results_block(self):
        for table in (self.results, self.memo.nested):
            for name in (gate.D, gate.O):
                with patch.dict(table, {name: leaf(name)}):
                    self.check()
        self.memo.matches.return_value = False
        self.check()
        self.run.assert_not_called()

    def test_changed_session_image_or_profile_blocks_after_read(self):
        for obj, field, value in ((self.owner.tasker, "screen_recognizers", Obj()),
                                  (self.frame, "image", deepcopy(self.frame.image)),
                                  (self.ctx.tasker.resource, "hash", "changed"),
                                  (self.owner.state, "game", 3)):
            with self.subTest(field=field), patch.object(obj, field, getattr(obj, field)):
                self.run.side_effect = lambda *_: setattr(obj, field, value) or self.result
                self.check()
        self.run.side_effect = None
        self.active.side_effect = [self.cfg, None]
        self.check()

    def test_missing_positive_exception_and_conflicting_confirmation_block(self):
        self.run.side_effect = [None, Obj(hit=True), RuntimeError("no result"), self.result]
        gate.children(self.details)[-1].raw_detail["all"] = [dict(text="different", score=.8)]
        for _ in range(4):
            self.check()

    def test_unsupported_result_must_run_original_checks(self):
        self.result.raw_detail.pop()
        self.frame.hit.side_effect = [False, True]
        self.check("stock")

    def test_missing_or_ambiguous_preconditions_block_before_read(self):
        with patch.dict(self.results, {gate.E: leaf(gate.E)}):
            self.check()
        with patch.dict(self.results, clear=True):
            self.check()
        self.results[gate.C].raw_detail["all"] = [dict(text="确认升级", score=.5)]
        self.check()
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
