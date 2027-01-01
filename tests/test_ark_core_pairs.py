"""Small deterministic tests. No engine, GPU, accounts, or device inputs."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_policy as policy
from ark_core_pairs import alternatives
from ark_core_value import features, targets
from ark_court_supply import aggregate, STAGES
from ark_desktop_shadow import shadow


class CorePairs(unittest.TestCase):
    def test_force_one_action_without_another_sale(self):
        self.assertEqual(alternatives([2,2,3,6,0],[9,8,7,7,1],0), {"nonSale":2,"end":4})
        self.assertEqual(alternatives([2,0,8],[9,8,3],0), {"nonSale":1})
        self.assertEqual(alternatives([2,2,15],[9,8,3],0), {})
        with self.assertRaises(ValueError):
            alternatives([2,0,0], [3,2,1], 0)

    def test_visible_core_can_come_from_non_shop_sources(self):
        row = {stage:[] for stage in STAGES}
        row.update(maxTogether=0, owned=["a"], sold=["a"], soldLastVisible=["a"])
        report = aggregate([row], list("abcd"))
        self.assertEqual(report["stages"]["soldLastVisible"]["games"], 1)
        for key in ("bought", "affordable", "buyable"):
            with self.assertRaises(ValueError):
                aggregate([dict(row, **{key:["a"]})], list("abcd"))

    def test_targets_are_never_features_and_later_sales_are_separate(self):
        state = dict(round=6, gold=5, life=10, room=2, zone=1, elite=True, core="a")
        row = dict(state=state, pairedOutcomeOnly=True, onPolicy=False, laterSaleOfSameName=[9],
                   before=dict(win=True, hid=True, hcl=True), after=dict(win=True, hid=True, hcl=False))
        self.assertEqual(targets(row), [-.5, 0., 1.])
        self.assertEqual(targets(dict(row, laterSaleOfSameName=[6,9])), [-.5, 1., 1.])
        for early in (dict(laterSaleOfSameName=[5]), dict(onPolicy=True)):
            with self.assertRaises(ValueError):
                targets(dict(row, **early))
        x = features(state, [2, 0], 4., list("abcd"))
        self.assertEqual(x, features(dict(state, **row), [2, 0], 4., list("abcd")))
        with self.assertRaises(ValueError):
            features(state, [2, 2], 4., list("abcd"))

    def setUp(self):
        weights = [0.0]*policy.WIDTH
        weights[8*5] = .1
        self.model = dict(version=policy.VERSION, weights=list(policy.REWARDS), games=3,
                          coef=weights, leaveOneOut=[weights]*3, informativeGames={"2-8":3})
        self.state = dict(config=dict(modeId="mode_multi_abyss"), match=dict(round=8),
                          self=dict(bandId="band_bonus", funds=1, hand=[None]*10, lp=8))
        self.pair = dict(version=1, count=5,
                         first=dict(index=1, logit=4.0, action=dict(kind="sell", uid=5)),
                         second=dict(index=0, logit=3.0, action=dict(kind="sell", uid=4)),
                         rival=dict(index=2, logit=2.0, action=dict(kind="equip", item=7, target=6)))
        self.ev = policy.Evidence(.98, .8, True, False)

    def apply(self, **changes):
        params = dict(state=self.state, pair=self.pair, count=5, selected=self.pair["first"]["action"],
                      own=True, remaining=4, ready_reserve=2, evidence=[self.ev, self.ev])
        params.update(changes)
        row = shadow(self.model, **params)
        self.assertFalse(row["authorized"])
        self.assertEqual(row["deviceInputs"], 0)
        return row["risk"]

    def test_different_rival_and_risk_override(self):
        self.assertEqual(self.apply()["index"], 1)
        self.assertEqual(self.apply(evidence=[self.ev, None])["index"], 0)
        self.assertEqual(self.apply(own=None)["reason"], "unverified-turn")
        self.assertEqual(self.apply(remaining=2)["decision"], "ready")
        self.assertEqual(self.apply(remaining=2.5)["reason"], "deadline")
        self.assertEqual(self.apply(evidence=[policy.Evidence(.92,1,True,False), self.ev])["reason"],
                         "uncertain-observation")
        self.assertEqual(self.apply(evidence=[policy.Evidence(1,1,True,True), self.ev])["reason"],
                         "unsafe-sale")

    def test_no_estimate_for_unbound_or_inapplicable_pairs(self):
        cases = [dict(pair=None), dict(count=4), dict(selected={"kind":"end"}),
                 dict(pair=dict(self.pair, rival=None)),
                 dict(state=dict(self.state, config={"modeId":"mode_multi_funny"}))]
        for patch in (dict(index=1), dict(index=0), dict(index=5), dict(logit=3.5),
                      dict(logit=float("nan")), dict(action=dict(kind="sell"))):
            pair = deepcopy(self.pair)
            pair["rival"].update(patch)
            cases.append(dict(pair=pair))
        for change in cases:
            self.assertEqual(self.apply(**change)["decision"], "stop")
