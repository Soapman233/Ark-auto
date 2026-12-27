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


if __name__ == "__main__":
    unittest.main()
