"""Release control must compare one legal action and leave all later actions to the original policy."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/"tools")]
from test_ark_level import observation
from test_ark_fund import seller
import ark_prefix_collect as batch
import ark_prefix_experiment as experiment
import ark_prefix_policy as policy
from ark_prefix_policy import point


class Prefix(unittest.TestCase):
    def setUp(self):
        self.data = observation()
        seller(self.data,11,score=.5)
        seller(self.data,13,score=.9,pair=True)
        self.q = q = point.level.select(10,self.data,{7})
        self.task = dict(q=q,offer=point.select(q,self.data,{7}))
        self.pre = policy.prior.features(self.task,self.data,{7},{7:0})
        self.data[1][0][1] = 1/20
        self.data[1][0][3] = 5/6
        self.data[5][3] = 4.
        self.v = policy.observe(q,self.data,1,{},self.pre)
        self.good = dict(minSupport=4,delta=.5,cost=.1,total=4,votes=3)

    def test_reuse_only_identical_greedy_suffix(self):
        self.assertEqual(batch.routes(3,[]),[0,0,0,0,0])
        self.assertEqual(batch.routes(3,[1,3]),[0,1,1,4,4])
        self.assertEqual(batch.routes(2,[2]),[0,0,3,3])
        self.assertEqual(batch.routes(1,[1,2]),[0,1,2])
        for changes in ([0],[4],[1,1],[2,1],[True]):
            with self.assertRaises(ValueError):
                batch.routes(2,changes)

    def test_same_hand_and_risk(self):
        self.assertEqual((self.v["expected"],self.v["alternate"]),(3,2))
        x = self.v["x"]
        view = policy.prior.scenario()
        pick = policy.choose(self.pre,x,self.good,view)
        self.assertEqual(pick["arm"],"fund")
        for change in (dict(left=pick["needMs"]),dict(stopped=True),
                       dict(scores=dict(view["scores"],seller=.94))):
            self.assertFalse(policy.choose(self.pre,x,self.good,dict(view,**change))["feasible"])
        for key,val in (("hand",0),("otherTarget",1),("ordinary",0),("samePrice",0)):
            altered = list(x)
            altered[policy.FEATURES.index(key)] = val
            self.assertEqual(policy.choose(self.pre,altered,self.good,view)["reason"],"seller")
        self.data[5][3] = .3
        v = policy.observe(self.q,self.data,1,{},self.pre)
        self.assertFalse(policy.choose(self.pre,v["x"],self.good,view)["feasible"])

    def test_no_fresh_cash_or_unknown_choice(self):
        self.data[1][0][1] = 0
        with self.assertRaises(ValueError):
            policy.observe(self.q,self.data,1,{},self.pre)
        with self.assertRaises(ValueError):
            policy.state(self.v["x"]+[0])
        x = list(self.v["x"])
        x[0] = float("nan")
        with self.assertRaises(ValueError):
            policy.state(x)

    def test_effect_is_relative_to_prior_prefix(self):
        o = dict(win=True,hid=True,hcl=True,last=1,resold=False)
        a = dict(o,hcl=False,last=0)
        steps = experiment.labels(dict(seq=[self.v]),{"0":o,"1":a})
        self.assertEqual((steps[0]["labels"]["hidden"],steps[0]["labels"]["core"]),(-1,1))
        with self.assertRaises(ValueError):
            experiment.labels(dict(seq=[self.v]),{"0":o,"1":o})
        self.assertEqual(experiment.labels(dict(seq=[dict(self.v,expected=2)]),{"0":o,"1":o}),[])

    def test_no_new_sale_after_handoff(self):
        obs = dict(pre=self.pre,seq=[self.v])
        rows = [dict(cohort=k,seed=i,steps=[dict(x=self.v["x"],labels=dict.fromkeys(policy.HEADS,1))])
                for i,k in enumerate(policy.GROUPS)]
        net = policy.train(rows,policy.GROUPS[0])
        self.assertEqual(net["full"]["count"],4)
        self.assertEqual(policy.predict(net,self.v["x"])["minSupport"],0)
        f = experiment.forecast(net,obs,"merge","level")
        self.assertEqual(f["choices"]["pc"],"merge")
        self.assertFalse(f["details"]["pc"])
        self.assertEqual(f["choices"]["combined"],"0")
        g = experiment.forecast(net,obs,"level","level")
        self.assertEqual(g["choices"]["raw"],"1")
        self.assertEqual(g["choices"]["pc"],"0")
        for mode in ("late","weak","unsettled"):
            self.assertEqual(g["choices"][mode],"0")
        bad = deepcopy(net)
        bad["deployed"] = True
        with self.assertRaises(ValueError):
            policy.predict(bad,self.v["x"])
        with self.assertRaises(ValueError):
            policy.train(rows+rows[:1])


if __name__=="__main__":
    unittest.main()
