"""No model weights, game resources, or OCR dependencies needed."""
import copy
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_policy as policy
from ark_policy_fit import reward, review


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.state = dict(round=9, gold=0, life=12, room=1)
        self.actions = [8, 2]
        w = [0.] * policy.WIDTH
        w[2*5] = .25
        self.model = dict(version=policy.VERSION, weights=list(policy.REWARDS), coef=w,
                          leaveOneOut=[w[:],w[:],w[:]], games=3, informativeGames={"2-8":3})
        self.equip = policy.Evidence(.98, 2.)
        self.sell = policy.Evidence(.99, 4., True, False)

    def decide(self, **options):
        cfg = dict(own=True, remaining=14., ready_reserve=6., evidence=[self.equip, self.sell])
        cfg.update(options)
        return policy.decide(self.model,self.state,self.actions,.15,**cfg)

    def test_utility_does_not_use_outcomes_seeds_or_card_ids(self):
        x = policy.features(self.state, self.actions, .15)
        self.state.update(hcl=True, seed=15, uid=4, id="different", future=True)
        self.assertEqual(x, policy.features(self.state, self.actions, .15))
        self.assertEqual(self.decide()["index"], 1)
        self.actions.reverse()
        self.assertEqual(self.decide(evidence=[self.sell,self.equip])["index"], 0)

    def test_never_grant_authority_for_low_confidence_or_unverified_sale(self):
        for changes in (dict(confidence=None), dict(confidence=.94), dict(confidence=float("nan")),
                        dict(confidence=1.01), dict(identity_verified=False), dict(sole_core=True),
                        dict(sole_core=None), dict(conflict=True), dict(seconds=None), dict(seconds=8)):
            with self.subTest(changes=changes):
                result = self.decide(evidence=[self.equip, replace(self.sell, **changes)])
                self.assertEqual(result["index"],0)
                self.assertIsNotNone(result["vetoes"][1])
        self.actions.reverse()
        for changes in (dict(sole_core=True), dict(conflict=True), dict(identity_verified=False)):
            result = self.decide(evidence=[replace(self.sell,**changes),self.equip])
            self.assertEqual(result["decision"], "recheck")
            self.assertNotIn("index",result)

    def test_deadline_and_identity_before_prediction(self):
        for changes in (dict(own=1),dict(own=False),dict(remaining=None),dict(remaining=float("inf")),
                        dict(ready_reserve=0),dict(ready_reserve=True),dict(remaining=-1)):
            self.assertEqual(self.decide(**changes)["decision"],"stop")
        self.assertEqual(self.decide(remaining=6.)["decision"],"ready")
        self.assertEqual(self.decide(remaining=8.)["decision"],"ready")
        self.assertEqual(self.decide(remaining=10.)["index"],0)

    def test_single_action_review_never_invents_missing_fields(self):
        self.assertIsNone(policy.action_veto(2, self.sell, slack=8))
        for kind, evidence, slack, reason in [
                (2, None, 5, "missing-observation"),
                (True, self.sell, 5, "unknown-action"),
                (2, self.sell, float("nan"), "clock"),
                (2, self.sell, 4, "deadline"),
                (2, replace(self.sell, confidence=None), 5, "uncertain-observation"),
                (2, replace(self.sell, identity_verified=False), 5, "unsafe-sale"),
                (2, replace(self.sell, sole_core=None), 5, "unsafe-sale"),
                (2, replace(self.sell, seconds=None), 6, "unmeasured-duration")]:
            self.assertEqual(policy.action_veto(kind, evidence, slack=slack), reason)
        self.model.clear()
        result = self.decide(evidence=[None, self.sell])
        self.assertEqual(result["decision"], "recheck")

    def test_rare_or_unstable_return_advantage_does_not_switch(self):
        self.model["informativeGames"]["2-8"] = 2
        self.assertEqual(self.decide()["index"],0)
        self.model["informativeGames"]["2-8"] = 3
        self.model["leaveOneOut"][1][10] = -.001
        self.assertEqual(self.decide()["index"],0)
        self.model["leaveOneOut"][1][10] = 1.0
        self.assertEqual(self.decide()["index"],0)
        self.model["coef"][0] = float("nan")
        self.assertRaises(ValueError,self.decide)

    def test_reject_unsupported_contexts(self):
        for state in (dict(round=5),dict(gold=3),dict(gold=float('nan')),dict(room=-1),dict(life=0)):
            self.assertRaises(ValueError,policy.features,{**self.state,**state},self.actions,0.)
        for kinds in ([8,8],[8,9],[1,3],[False,2],[-1,2]):
            self.assertRaises(ValueError,policy.features,self.state,kinds,0.)

    def test_pair_is_not_a_new_benchmark_win(self):
        row = dict(seed=10,state=self.state,actions=self.actions,gap=.1,
                   before=dict(win=True,hid=True,hcl=False),after=dict(win=True,hid=True,hcl=True))
        self.assertEqual(reward(row["before"]),.5)
        self.assertRaises(ValueError,reward,dict(win=False,hid=False,hcl=True))
        self.assertRaisesRegex(ValueError,"one decision",review,self.model,[row,copy.deepcopy(row)])
        result=review(self.model,[row])
        self.assertFalse(result["independentBenchmark"])
        self.assertEqual(result["gains"],1)


if __name__=="__main__":
    unittest.main()
