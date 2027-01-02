"""Review-only move scoring on synthetic boards without fitting a model."""
from copy import deepcopy
from dataclasses import replace
from math import isfinite, log
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
from test_ark_personal import board, move
import ark_move_policy as policy


def constant(gain=4., loss=1.):
    # Odds relative to retaining the original result, with no feature weights.
    width = len(policy.INPUTS)
    return dict(means=[0.]*width,scale=[1.]*width,gains=4,losses=3,
                coef=[[log(odds)]+[0.]*width for odds in (gain,loss)])


def model(gain=4., loss=1.):
    return dict(inputs=list(policy.INPUTS),version=policy.VERSION,penalty=policy.L2,
                offline=True,deployed=False,full=constant(gain,loss),
                folds={group:constant(gain,loss) for group in policy.GROUPS})


def frame():
    return policy.Frame(stage="act3autochess_m06",side="bossRight",device="pc",
                        own=True,same=True,confirmed=True,unresolved_sale=False,
                        sale_required=False,conflict=False,scores=dict.fromkeys(policy.SCORES,1.),
                        initial_ms=63000,elapsed_ms=2000,hud_ms=54000,age_ms=500)


class MoveValue(unittest.TestCase):
    def setUp(self):
        self.base = board()
        self.target = move(self.base)
        self.boards = [self.base,self.target]
        self.model = model()

    def test_features_and_constant_logits_are_independent_of_array_order(self):
        features = policy.features(self.base,self.target)
        self.assertEqual(len(features),len(policy.INPUTS))
        self.assertTrue(all(map(isfinite,features)))
        self.assertEqual(features,policy.features(self.base[::-1],self.target[::-1]))
        values = dict(zip(policy.INPUTS,features,strict=True))
        self.assertEqual((values["summoner"],values["turn"],values["dr"],values["dc"]),(0,0,0,.125))
        self.assertAlmostEqual(values["tier"],4/6)
        pred = policy.predict(self.model,self.base,self.target)
        self.assertAlmostEqual(pred["gain"],4/6)
        self.assertAlmostEqual(pred["loss"],1/6)
        self.assertAlmostEqual(pred["delta"],.5)
        self.assertEqual((pred["votes"],pred["support"]),(5,4))

    def test_positive_score_only_recommends_review_without_mutating_input(self):
        obs = frame()
        orig = deepcopy((self.model,self.boards,obs))
        reply = policy.rank(self.model,self.boards,obs)
        self.assertEqual((reply["index"],reply["reason"]),(1,"review"))
        self.assertEqual((self.model,self.boards,obs),orig)
        self.assertAlmostEqual(reply["ranking"][0]["utility"],.5-reply["cost"])
        self.assertEqual(policy.rank(self.model,[self.base],obs)["reason"],"retain")

    def test_full_model_and_each_team_exclusion_affect_veto(self):
        net = self.model
        net["folds"]["yan"] = constant(1.,4.)
        self.assertEqual(policy.rank(net,self.boards,frame())["index"],1)
        net["folds"]["sargon"] = constant(1.,4.)
        for source in ("full","standard"):
            scarce = model()
            (scarce["full"] if source=="full" else scarce["folds"][source])["gains"] = 2
            self.assertEqual(policy.rank(scarce,self.boards,frame())["ranking"][0]["veto"],"support")
        for scorer,why in ((net,"unstable"),(model(1.,2.),"unstable"),
                           (dict(model(),full=constant(1.,1.)),"cost")):
            with self.subTest(reason=why):
                result = policy.rank(scorer,self.boards,frame())
                self.assertEqual((result["index"],result["reason"]),(0,"retain"))
                self.assertEqual(result["ranking"][0]["veto"],why)

    def test_weak_positive_value_can_be_outweighed_by_clock_or_reading_risk(self):
        net = model(1.06)
        obs = frame()
        self.assertEqual(policy.rank(net,self.boards,obs)["index"],1)
        for change in (dict(hud_ms=31000),dict(scores=dict(obs.scores,identity=.95))):
            result = policy.rank(net,self.boards,replace(obs,**change))
            self.assertEqual(result["index"],0)
            row = result["ranking"][0]
            self.assertGreater(row["delta"],0.)
            self.assertLess(row["utility"],0.)
            self.assertEqual(row["veto"],"cost")

    def test_invalid_model_or_layout_never_falls_through_to_an_earlier_valid_move(self):
        net = self.model
        for change in (dict(version="other"),dict(offline=1),dict(deployed=True),dict(folds={}),
                       dict(inputs=list(reversed(policy.INPUTS))),dict(penalty=0.),dict(penalty=True)):
            self.assertEqual(policy.rank(dict(net,**change),self.boards,frame())["reason"],"invalid")
        for key,value in (("gains",True),("scale",[-1.]*len(policy.INPUTS)),
                          ("means",[]),("coef",[[0.],[float("inf")]])):
            bad = dict(net,full=dict(net["full"],**{key:value}))
            self.assertEqual(policy.rank(bad,self.boards,frame())["reason"],"invalid")
        wrong = move(self.base)
        wrong[1][0] = 10
        for boards in (None,[],[[]],self.boards+[move(self.base,"11,7")],self.boards+[wrong]):
            self.assertEqual(policy.rank(net,boards,frame()),dict(index=0,reason="invalid",ranking=[]))


class MoveWindow(unittest.TestCase):
    def setUp(self):
        self.obs = frame()
        self.net = model()
        self.boards = [board(),move(board())]

    def held(self,reason,**changes):
        with self.subTest(changes=changes):
            result = policy.rank(self.net,self.boards,replace(self.obs,**changes))
            self.assertEqual(result,dict(index=0,reason=reason,ranking=[]))

    def test_require_current_verified_original_and_no_sale(self):
        for key,value in (("own",False),("own",1)):
            self.held("stop",**{key:value})
        for key in ("unresolved_sale","sale_required"):
            for value in (True,None,0):
                self.held("sale",**{key:value})
        for key,value in (("same",False),("confirmed",False),("confirmed",1),("conflict",True),
                          ("device","other"),("side","normal")):
            self.held("recheck",**{key:value})

    def test_only_canonical_supported_maps(self):
        for number in (1,2,3,4,5,6,9,10,11,12):
            obs = replace(self.obs,stage=f"act3autochess_m{number:02d}")
            self.assertEqual(policy.rank(self.net,self.boards,obs)["index"],1)
        for stage in ("act3autochess_m07","act3autochess_m08","act3autochess_m13",
                      "act3autochess_m1","m01","",None,True):
            self.held("recheck",stage=stage)

    def test_require_all_independent_scores_including_identity_and_facing(self):
        self.assertEqual(set(self.obs.scores),{"seat","stage","round","timer","identity","position","facing"})
        self.held("recheck",scores=dict(self.obs.scores,extra=1.))
        for name in self.obs.scores:
            scores = dict(self.obs.scores)
            del scores[name]
            self.held("recheck",scores=scores)
            for bad in (.94999,True,1.01,float("nan")):
                self.held("recheck",scores=dict(scores,**{name:bad}))
        at_limit = replace(self.obs,scores=dict.fromkeys(self.obs.scores,.95))
        self.assertEqual(policy.rank(self.net,self.boards,at_limit)["index"],1)

    def test_deadline_uses_shorter_clock_and_charges_observation_age_once(self):
        for device in ("mumu","pc"):
            for limits in (dict(initial_ms=32500),dict(hud_ms=30500)):
                self.held("deadline",device=device,**limits)
                obs = replace(self.obs,device=device,age_ms=499,**limits)
                reply = policy.rank(self.net,self.boards,obs)
                self.assertEqual((reply["index"],reply["remainingMs"],reply["requiredMs"]),(1,30001,30000))
                self.assertAlmostEqual(reply["cost"],.05*4000/4001)
        self.held("deadline",elapsed_ms=self.obs.initial_ms)
        for field in ("initial_ms","elapsed_ms","hud_ms"):
            for value in (0,True,215001,30001.0):
                self.held("clock",**{field:value})
        for value in (-1,False,1000):
            self.held("clock",age_ms=value)

    def test_pc_right_blind_source_or_target_retains_or_ranks_other_moves(self):
        for cell in ("9,9","9,8","9,7"):
            base = board()
            landing = move(base,cell)
            for boards in ([base,landing],[landing,base]):
                result = policy.rank(self.net,boards,self.obs)
                self.assertEqual((result["index"],result["ranking"][0]["veto"]),(0,"blind"))
                for obs in (replace(self.obs,device="mumu"),replace(self.obs,side="bossLeft"),
                            replace(self.obs,stage="act3autochess_m05")):
                    self.assertEqual(policy.rank(self.net,boards,obs)["index"],1)
            safe = board()
            safe[0][1] = "11,6"
            result = policy.rank(self.net,[base,landing,safe],self.obs)
            self.assertEqual(result["index"],2)
            self.assertEqual([r["veto"] for r in result["ranking"]],["blind",None])


if __name__=="__main__":
    unittest.main()
