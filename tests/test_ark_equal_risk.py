"""Synthetic observations only. No game, training archive or inference engine."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
from ark_equal_risk import SCORES, assess, scenario


def proposal():
    return dict(round=10, step=45, count=20, expected=5, alternative=7, fingerprint="a"*64,
                room=2, level=5, gold=3, life=10, price=3,
                original=dict(index=5, slot=0, code=177, baseId="chess_char_4_18_a",
                              name="A", tier=4, price=3, score=11.0, core=False),
                changed=dict(index=7, slot=2, code=151, baseId="chess_char_4_05_a",
                             name="B", tier=4, price=3, score=-6.5, core=False))


class EqualRiskTests(unittest.TestCase):
    def setUp(self):
        self.q = proposal()
        self.view = scenario(self.q)

    def reject(self, view, reason=None):
        result = assess(self.q, view)
        self.assertEqual(result["status"], "rejected")
        self.assertTrue(result["reason"])
        self.assertIs(type(result["cost"]), float)
        self.assertFalse(result["verifiedLive"])
        self.assertEqual(result["deviceInputs"], 0)
        if reason is not None:
            self.assertEqual(result["reason"], reason)

    def test_two_platforms_charge_one_ready_and_full_readback(self):
        for device, scan in (("pc", 34000), ("adb", 30000)):
            v = scenario(self.q, device=device)
            old = deepcopy((self.q, v))
            result = assess(self.q, v)
            self.assertEqual(old, (self.q, v))
            self.assertEqual(result["status"], "eligible")
            self.assertIs(result["synthetic"], True)
            self.assertFalse(result["verifiedLive"] or result["deployed"] or result["deviceInputs"])
            self.assertEqual(result["remainingMs"], 89900)
            self.assertEqual(result["scanMs"], scan)
            self.assertEqual(result["readyMs"], 12000)
            self.assertEqual(result["buyMs"], 12100)
            self.assertEqual(result["requiredMs"], 12100 + scan + 12000)
            self.assertAlmostEqual(result["cost"], .004 + .05*(12100+scan)/(89900-12000))

    def test_earlier_clock_age_and_strict_boundary(self):
        for device, hud in (("pc", 59000), ("adb", 55000)):
            v = scenario(self.q, device=device)
            v.update(initialMs=hud+2000, elapsedMs=2000, hudMs=hud, ageMs=900)
            self.reject(v, "deadline")
            v["ageMs"] = 899
            self.assertEqual(assess(self.q, v)["status"], "eligible")
            v["elapsedMs"] += 1
            self.reject(v, "deadline")
            v["elapsedMs"] -= 500
            v["ageMs"] = 901
            self.reject(v, "deadline")
        for field, value in (("ageMs", 1000), ("ageMs", -1), ("hudMs", 93000), ("hudMs", 4000),
                             ("hudMs", 90000.0), ("hudMs", 89999), ("elapsedMs", True),
                             ("elapsedMs", 95000), ("initialMs", 216000)):
            self.reject(dict(self.view, **{field:value}), "clock")

    def test_higher_session_costs_never_buy_time_back(self):
        regular = assess(self.q, self.view)
        quick = dict(self.view, learnedBuyMs=500, learnedScanMs=3000)
        self.assertEqual(assess(self.q, quick), regular)
        slow = dict(self.view, learnedBuyMs=18000, learnedScanMs=40000)
        limited = assess(self.q, slow)
        self.assertEqual(limited["requiredMs"], 70000)
        self.assertGreater(limited["cost"], regular["cost"])
        self.reject(dict(slow, learnedScanMs=60000), "deadline")
        self.reject(dict(slow, learnedBuyMs=False), "budget")

    def test_proposal_identity_and_same_screen(self):
        for k, val in (("device", "unknown"), ("seat", False), ("step", 46), ("round", 9),
                       ("own", False), ("same", False), ("confirmed", 1), ("screen", "waiting"),
                       ("modeId", "solo"), ("fingerprint", "b"*64), ("frameId", "another"),
                       ("deployed", 0), ("canReady", False), ("stopped", True), ("conflict", True),
                       ("blocked", True), ("pending", True), ("reward", True), ("dirtyAreas", ["hand"])):
            with self.subTest(k=k):
                self.reject(dict(self.view, **{k:val}))
        for side in ("original", "changed"):
            for k, val in (("frameId", "stale"), ("tier", 5), ("code", 2), ("sold", True),
                           ("kind", "item"), ("slot", False), ("price", 2), ("merge", None),
                           ("merge", True), ("screenSlot", 3), ("candidateIds", ["A", "B"])):
                v = deepcopy(self.view)
                v[side][k] = val
                self.reject(v)
        self.view["original"]["slotMap"]["policy"] = False
        self.reject(self.view, "slot")

    def test_same_operator_slot_or_price_cannot_be_invented_by_scenario(self):
        for k in ("index", "code", "slot", "name", "baseId"):
            self.q = proposal()
            self.q["changed"][k] = self.q["original"][k]
            self.reject(scenario(self.q))
        self.q = proposal()
        self.q["changed"]["price"] = 4
        self.reject(scenario(self.q), "price")
        self.q = proposal()
        v = scenario(self.q)
        v["changed"]["screenSlot"] = v["changed"]["slotMap"]["screen"] = 0
        self.reject(v, "duplicate")
        self.q["original"].update(baseId="chess_char_5_06_a", tier=5, core=False)
        self.reject(scenario(self.q), "identity")
        self.q["original"]["core"] = True
        self.reject(scenario(self.q), "core")

    def test_no_sale_free_slot_and_cash(self):
        for k, val in (("room", 0), ("room", True), ("overflow", True), ("freeSlots", [0, 0]),
                       ("freeSlots", [9, 10]), ("freeSlots", [1]), ("freeSlots", [0, True]),
                       ("gold", 2), ("gold", 4), ("level", 4), ("priorSale", True),
                       ("saleRequired", None), ("unresolvedSale", True)):
            self.reject(dict(self.view, **{k:val}))
        self.q["gold"] = 2
        self.reject(scenario(self.q), "funds")

    def test_raw_logits_cannot_rescue_missing_visual_scores(self):
        base = assess(self.q, self.view)
        self.q["original"]["score"] = 900
        self.q["changed"]["score"] = -100
        self.q.update(seed=12345, hcl=True, win=False)
        self.assertEqual(base, assess(self.q, self.view))
        for name in SCORES:
            for score in (.949, True, None, 1.01, float("inf"), float("nan")):
                self.reject(dict(self.view, scores=dict(self.view["scores"], **{name:score})), "score")
        edge = assess(self.q, dict(self.view, scores=dict.fromkeys(SCORES, .95)))
        self.assertEqual(edge["status"], "eligible")
        self.assertGreater(edge["cost"], base["cost"])
        self.reject(dict(self.view, scores={}), "score")

    def test_missing_fields_and_malformed_types_fail_closed(self):
        for sub in (None, "original", "changed", "scores"):
            for key in (self.view[sub] if sub else self.view):
                v = deepcopy(self.view)
                del (v[sub] if sub else v)[key]
                self.reject(v)
        for k in self.q:
            q = self.q.copy()
            del q[k]
            self.assertEqual(assess(q, self.view)["status"], "rejected")
        for bad in (None, {}, False, [], 1):
            self.reject(bad)
            self.assertEqual(assess(bad, self.view)["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
