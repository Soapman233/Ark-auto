"""Synthetic training contract and receipt tests. No device or local archive required."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/"tools")]
from test_ark_level import observation
import ark_fund_point as point
import ark_fund_policy as policy
from ark_fund_audit import validate_sale


def seller(data,code,score=0,pair=False):
    ti,tf,kinds,ptr,ids,logits,items,_ = data
    ptr.append((len(ti),-1))
    ti.append((1,code)+(0,)*9+(2,))
    f = [0.]*32
    f[1],f[2],f[8] = 2/6,1. if pair else .5,1/6
    tf.append(f)
    kinds.append(2)
    ids.append(code)
    logits.append(score)
    items.append(0)


class Funding(unittest.TestCase):
    def setUp(self):
        self.obs = observation()
        seller(self.obs,11)
        q = point.level.select(10,self.obs,{7})
        self.task = dict(q=q,offer=point.select(q,self.obs,{7}))
        self.x = policy.features(self.task,self.obs,{7},{7:0})
        self.value = dict(minSupport=4,delta=.5,cost=.1,total=4,votes=3)

    def test_exclusions_and_reranking(self):
        for n in (0,4,5,8,10,17,18):
            data = deepcopy(self.obs)
            data[1][-1][n] = 1.
            self.assertEqual(point.options(data,7,{9}),[])
        for code in (7,9,*point.SPECIAL):
            seller(self.obs,code,1.)
        seller(self.obs,13,1.,True)
        self.assertEqual(point.options(self.obs,7,{9}),[2,len(self.obs[2])-1])
        self.obs[1][4][17] = 1.
        self.assertEqual(point.options(self.obs,7,{9}),[len(self.obs[2])-1])

    def test_uid_balance_and_room(self):
        a = dict(gold=1,sold=0,room=1,overflow=False,offers=0,act='{"kind":"sell","uid":6}',
                 cards=[[2,7,1],[3,7,2],[6,11,2]])
        b = dict(a,gold=2,sold=1,room=2,cards=a["cards"][:2],ok=True)
        self.assertEqual(validate_sale(a,b,self.obs,2),6)
        for change in (dict(room=1),dict(sold=0),dict(gold=3),dict(cards=a["cards"]),dict(offers=1)):
            with self.assertRaises(ValueError):
                validate_sale(a,dict(b,**change),self.obs,2)
        with self.assertRaises(ValueError):
            validate_sale(dict(a,act='{"kind":"sell","uid":3}'),b,self.obs,2)

    def test_order_and_features(self):
        q = self.task["q"]
        self.assertEqual(point.step(q,self.obs,0,{7}),(0,1))
        self.obs[1][0][3] = 5/6
        self.obs[1][0][1] = 1/20
        self.assertEqual(point.step(q,self.obs,1,{7}),(2,1))
        self.obs[1][0][1] = 2/20
        self.assertEqual(point.step(q,self.obs,2,{7})[0],1)
        with self.assertRaises(ValueError):
            point.step(q,self.obs,1,{7})
        with self.assertRaises(ValueError):
            policy.features(self.task,self.obs,{7},{7:1})

    def test_complete_budget(self):
        for device in ("pc","adb"):
            view = policy.scenario(device,120000)
            result = policy.choose(self.x,self.value,view)
            self.assertEqual(result["arm"],"fund")
            self.assertGreater(result["needMs"],80000)
            for change in (dict(left=result["needMs"]),dict(sameFrame=False),dict(stopped=True),
                           dict(scores=dict(view["scores"],seller=.94)),dict(reconciled=False)):
                self.assertFalse(policy.choose(self.x,self.value,dict(view,**change))["feasible"])
            for change in (dict(votes=2),dict(minSupport=2),dict(delta=.1)):
                self.assertEqual(policy.choose(self.x,dict(self.value,**change),view)["arm"],"original")

    def test_preflight_vetoes(self):
        for changes,reason in ((dict(competing=1),"pair"),(dict(giftSlots=2,rack=2,spareRack=3),"rack"),
                               (dict(fieldCopies=2),"hand")):
            values = dict(zip(policy.FEATURES,self.x,strict=True))
            values.update(changes)
            result = policy.choose(list(values.values()),self.value,policy.scenario())
            self.assertFalse(result["feasible"])
            self.assertEqual(result["reason"],reason)
        bad = list(self.x)
        bad[-2] = float("nan")
        with self.assertRaises(ValueError):
            policy.state(bad)

    def test_holdout_and_direction(self):
        a = dict(hcl=True,win=True,hid=True,last=1,resold=False)
        b = dict(a,hcl=False,last=0)
        labels = policy.level.effects(dict(level=a,merge=b))
        self.assertEqual((labels["hidden"],labels["core"]),(1,-1))
        rows = [dict(seed=i,cohort=g,x=self.x,labels=labels) for i,g in enumerate(policy.GROUPS)]
        held = policy.GROUPS[0]
        model = policy.train(rows,held)
        self.assertEqual(model["full"]["count"],4)
        self.assertEqual(policy.predict(model,self.x)["minSupport"],0)
        with self.assertRaises(ValueError):
            policy.train(rows+rows[:1])
        model["full"]["exclude"] = []
        with self.assertRaises(ValueError):
            policy.predict(model,self.x)


if __name__=="__main__":
    unittest.main()
