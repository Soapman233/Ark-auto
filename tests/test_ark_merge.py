"""Transaction-bound post-sale branch checks. No simulator or archived games required."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_merge_point as point
import ark_merge_policy as policy
from ark_merge_audit import bound_sale,delivery


def observation(before):
    ti = [(0,0,0,8,1)+(0,)*7,(1,7)+(0,)*9+(1,),(1,7)+(0,)*9+(2,)]
    if before:
        ti.append((1,3)+(0,)*9+(2,))
    ti.append((2,7,0,0,0,4)+(0,)*6)
    tf = [[0.]*32 for t in ti]
    tf[0][1:4] = [(.05 if before else .1),.25,4/6]
    tf[0][9:11] = [0. if before else .1,.8]
    if before:
        tf[3][8] = 1/6
    f = tf[-1]
    f[0],f[2],f[3],f[6],f[7],f[10],f[14] = 1.,.4,float(not before),.5,1.,1.,1.
    return (ti,tf,[2,0] if before else [3,1],[(3,-1) if before else (-1,-1),(-1,-1) if before else (3,-1)],
            [3,0] if before else [0,7],[2.,1.],[0,0],"a"*64)


class Merges(unittest.TestCase):
    def setUp(self):
        self.a,self.b = observation(True),observation(False)
        self.q = point.select(10,self.a,self.b,{3,4})
        self.assertEqual(self.q["slot"],3)

    def test_unchanged_offer_needs_money_and_space(self):
        s = policy.state(self.q["x"])
        self.assertEqual((s["cashNeeded"],s["roomNeeded"],s["saleCore"],s["onBoard"]),(1,1,1,1))
        for i,k,v in ((0,2,.6),(0,5,1),(1,10,0),(1,8,1)):
            rows = [deepcopy(self.a),deepcopy(self.b)]
            rows[i][1][-1][k] = v
            self.assertIsNone(point.select(10,*rows,{3,4}))
        self.b[1][0][17] = .5
        self.assertIsNone(point.select(10,self.a,self.b,{3,4}))

    def test_wrong_uid_and_ambiguous_slot_are_not_candidates(self):
        row = dict(cards=[[9,7,2],[4,3,2],[1,7,1]],offers=0,overflow=False,act='{"kind":"sell","uid":4}')
        self.assertEqual(bound_sale(row,self.a,0),4)
        with self.assertRaises(ValueError):
            bound_sale(dict(row,act='{"kind":"sell","uid":9}'),self.a,0)
        self.b[0].append(self.b[0][-1])
        self.b[1].append(self.b[1][-1])
        with self.assertRaises(ValueError):
            point.select(10,self.a,self.b,{3,4})

    def test_elite_must_be_new_and_consume_exact_input_ids(self):
        a = dict(act=json.dumps(dict(kind="buy",idx=3)),gold=2,room=1,offers=0,overflow=False,
                 cards=[[1,7,1],[9,7,2],[4,5,2]])
        b = dict(ok=True,gold=0,offers=1,overflow=False,cards=[[10,8,1],[4,5,2]])
        self.assertEqual(delivery(self.q,{10:(a,b)},8)["uid"],10)
        for patch in (dict(ok=False),dict(gold=1),dict(cards=[[1,8,1],[4,5,2]]),
                      dict(cards=[[10,8,1]]),dict(cards=b["cards"]+[[9,7,2]])):
            with self.assertRaises(ValueError):
                delivery(self.q,{10:(a,dict(b,**patch))},8)

    def test_uncertain_sale_price_and_deadline_cannot_authorize_a_merge(self):
        value = dict(minSupport=5,votes=3,total=4,delta=.8,cost=.1)
        view = policy.scenario()
        decide = lambda v:policy.choose(self.q["x"],value,v)
        ok = decide(view)
        self.assertEqual(ok["arm"],"merge")
        for patch in (dict(stopped=True),dict(saleConfirmed=False),dict(offers=True),dict(reconciled=False),dict(rackRisk=True),
                      dict(scores=dict(view["scores"],price=.94)),dict(left=ok["needMs"]),
                      dict(sameFrame=False),dict(synthetic=False),dict(scores={})):
            self.assertFalse(decide(dict(view,**patch))["feasible"])
        for k,v in (("minSupport",2),("votes",2),("delta",.11)):
            self.assertEqual(policy.choose(self.q["x"],dict(value,**{k:v}),view)["arm"],"original")

    def test_guard_rejects_nonfinite_scores_and_held_team_inclusion(self):
        self.b[5][1] = float("nan")
        with self.assertRaises(ValueError):
            point.select(10,self.a,self.b,{3})
        with self.assertRaises(ValueError):
            policy.score(dict(exclude=[]),self.q["x"],["sargon"])

    def test_equipment_return_must_fit_before_a_merge(self):
        unit = (1,7,1,2)+(0,)*7+(1,)
        item = (4,2)+(0,)*9+(3,)
        self.assertFalse(policy.rack_risk([unit]+[item]*3,7,1))
        self.assertTrue(policy.rack_risk([unit]+[item]*4,7,1))
        with self.assertRaises(ValueError):
            policy.rack_risk([unit],7,2)


if __name__=="__main__":
    unittest.main()
