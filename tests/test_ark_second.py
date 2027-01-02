"""Data-free regression tests for a conditional choice following a paid buy."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import ark_second_collect as collect
import ark_second_audit as audit
import ark_second_policy as model
import ark_course_experiment as course
from test_ark_equal_risk import proposal
from test_ark_equal_experiment import model as strong, vector


class Second(unittest.TestCase):
    def setUp(self):
        self.q = dict(proposal(), gold=9, seed=1)
        self.p = dict(step=46, round=10, expected=2, count=3, slot=0, gold=6, room=1, code=177,
                      fingerprint="b"*64, choices={"end": 0, "refresh": 1})
        self.task = dict(first=self.q, second=self.p)
        self.obs = dict(overflow=False, unsettled=False, merge=False, core=False, full=True)
        self.v = model.risk.scenario(self.q)

    def test_price_identity_and_only_legal_replacements(self):
        t = (0, 0, 0, 10, 1) + (0,)*7
        g = [0.]*32
        g[1], g[9] = 6/20, 1/10
        inputs = ([t], [g], [0, 3, 1], [], [0, 0, 177], [-7., 3., 6.], [], "b"*64)
        with patch.object(collect.offer, "_catalog", return_value={}), \
             patch.object(collect.offer, "_offer", return_value=self.q["original"].copy()) as card:
            self.assertEqual(collect.decision(self.q, inputs), self.p)
            card.return_value["slot"] = 1
            self.assertIsNone(collect.decision(self.q, inputs))
            card.return_value.update(slot=0, price=2)
            self.assertIsNone(collect.decision(self.q, inputs))
            card.return_value["price"] = 3
            inputs[2][0] = 3
            with self.assertRaises(ValueError):
                collect.decision(self.q, inputs)
            inputs[2][0] = 0
            g[1] = 5/20
            with self.assertRaises(ValueError):
                collect.decision(self.q, inputs)
        self.assertEqual(audit.changes(self.task, "refresh"), ((45, 5, 7), (46, 2, 1)))

    def operations(self, act, cost):
        a = dict(ok=True, gold=6, cards=[[2, 151, 2]], room=1, overflow=False, offers=0, sold=3,
                 round=10, act=json.dumps(act))
        return {45: ({}, a.copy()), 46: (a, dict(a, gold=6-cost))}

    def test_refresh_and_end_must_not_sell_or_debit_wrong_amount(self):
        for key, free, cost in (("end", 0, 0), ("refresh", 1, 0), ("refresh", 0, 1)):
            ops = self.operations(dict(kind=key), cost)
            r = audit.ledger(self.task, key, ops, free)
            self.assertEqual(r["debit"], cost)
            self.assertIsNone(r["uid"])
            for field, value in (("gold", 4), ("cards", []), ("sold", 4), ("room", 0), ("ok", False)):
                corrupt = {**ops, 46: (ops[46][0], dict(ops[46][1], **{field: value}))}
                with self.assertRaises(ValueError):
                    audit.ledger(self.task, key, corrupt, free)

    def test_buyback_requires_new_identity_and_slot(self):
        ops = self.operations(dict(kind="buy", idx=0), 3)
        after = ops[46][1]
        after.update(room=0, cards=[[2, 151, 2], [3, 177, 2]])
        self.assertEqual(audit.ledger(self.task, "changed", ops, 0)["uid"], 3)
        after["cards"][-1][1] = 151
        with self.assertRaises(ValueError):
            audit.ledger(self.task, "changed", ops, 0)

    def test_second_action_time_includes_first_readback_and_one_ready(self):
        pred = {"refresh": dict(supported=True, value=.8)}
        for device, minimum, buyback in (("pc", 96600, 104200), ("adb", 88600, 96200)):
            v = model.risk.scenario(self.q, device=device)
            result = model.compare(self.q, self.obs, pred, v)
            self.assertEqual(result["required"]["refresh"], minimum)
            self.assertEqual(result["required"]["changed"], buyback)
            self.assertEqual(result["choice"], None if device == "pc" else "refresh")
            v.update(initialMs=minimum+1400, elapsedMs=1000, hudMs=minimum+400, ageMs=400)
            self.assertIsNone(model.compare(self.q, self.obs, pred, v)["choice"])
            v["ageMs"] = 399
            self.assertEqual(model.compare(self.q, self.obs, pred, v)["choice"], "refresh")
            v["learnedScanMs"] = 50000
            self.assertIsNone(model.compare(self.q, self.obs, pred, v)["choice"])

    def test_no_action_after_veto_or_unknown_evidence(self):
        pred = {"end": dict(supported=True, value=.8)}
        self.assertEqual(model.compare(self.q, self.obs, pred, self.v)["choice"], "end")
        for key in ("core", "merge", "overflow", "unsettled", "full"):
            view = {**self.obs, key: not self.obs[key]}
            self.assertIsNone(model.compare(self.q, view, pred, self.v)["choice"])
            del view[key]
            self.assertIsNone(model.compare(self.q, view, pred, self.v)["choice"])
        for change in (dict(unresolvedSale=True), dict(stopped=True), dict(pending=True), dict(synthetic=False),
                       dict(scores=dict.fromkeys(model.risk.SCORES, .94999)), dict(own=False)):
            self.assertIsNone(model.compare(self.q, self.obs, pred, dict(self.v, **change))["choice"])
        self.assertIsNone(model.compare(self.q, self.obs, {}, self.v)["choice"])

    def test_first_decision_reserves_cost_even_without_a_future_buyback(self):
        x = vector()
        self.assertTrue(course.refresh_after_purchase(self.obs))
        for key in ("overflow", "unsettled", "merge", "core"):
            self.assertFalse(course.refresh_after_purchase(dict(self.obs, **{key: True})))
            self.assertFalse(course.refresh_after_purchase({k: v for k, v in self.obs.items() if k != key}))
        self.assertEqual(course.budget(self.q, x, "pc")["reason"], "sequenceTime")
        self.assertEqual(course.budget(self.q, x, "adb")["requiredMs"], 88600)
        changes = course.predict(strong(), self.q, x)["changes"]
        self.assertTrue(changes["adb"] and changes["long"])
        self.assertFalse(any(changes[k] for k in ("pc", "weak", "sale", "late")))

    def test_course_keeps_untriggered_games_and_counts_fallback_as_played(self):
        before = dict(win=True, hid=True, hcl=True, cohort="yan")
        base = dict(rows=[dict(before, seed=i) for i in range(3)])
        pair = dict(seed=1, inventoryConflict=False, fallback=["changed"], changed=dict(before, hcl=False))
        pred = {1: dict(changes=dict(raw=True))}
        result = course.measure(base, dict(rows=[pair]), pred, set(), "raw")
        self.assertEqual([result[k] for k in ("openings", "hcl", "loss", "changed", "refresh", "fallback")],
                         [3, 2, 1, 1, 0, 1])
        with self.assertRaises(ValueError):
            course.measure(base, dict(rows=[pair]), {}, set(), "raw")

    def test_held_team_cannot_supply_labels_or_normalization(self):
        teams = list(model.policy.GROUPS)
        rows = [dict(seed=i, cohort=g, x=[1.]*len(model.INPUTS),
                     effects={"end": dict(hidden=1, main=0, last=0)}) for i, g in enumerate(teams)]
        del rows[0]["x"], rows[0]["effects"]
        samples = model.training(rows, [teams[0]], "end")
        self.assertEqual({g for g, _, _ in samples}, set(teams[1:]))
        with self.assertRaises(ValueError):
            model.training([*rows, rows[0]], [teams[0]], "end")
        with self.assertRaises(ValueError):
            model.training(rows[:-1], [teams[0]], "end")


if __name__ == "__main__":
    unittest.main()
