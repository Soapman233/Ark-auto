"""Offline sale alternatives cannot use the settlement or a future purchase."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import ark_sale_point as point
import ark_sale_policy as policy
from ark_sale_audit import bind

FAMILIES = [(1,2),(3,4),(5,6),(7,8)]


def sample():
    def unit(code, zone):
        return (1,code) + (0,)*9 + (zone,)
    ti = [(0,0,0,10,1)+(0,)*7, unit(1,2),unit(20,2),unit(21,1),unit(22,2),unit(3,2)]
    tf = [[0.]*32 for _ in ti]
    tf[0][1:4] = [.1,.25,5/6]
    tf[0][9:11] = [0.,.8]
    for f in tf[1:]:
        f[1],f[2],f[8] = .5,.5,1/6
    return ti, tf, [2,2,2,2,2,0], [(j,-1) for j in [1,2,3,4,5,0]], [1,20,21,22,3,0], [9.,4.,8.,2.,7.,1.], [0]*6, "a"*64


class Sales(unittest.TestCase):
    def test_uid_uses_zone_local_order_for_two_identical_cards(self):
        data = sample()
        data[0][4] = data[0][2]
        data[4][3],data[5][3] = 20,7.
        data[0][1],data[0][3] = data[0][3],data[0][1]
        data[3][0],data[3][2] = (3,-1),(1,-1)
        row = dict(cards=[[2,20,2],[1,1,2],[3,20,2],[4,3,2],[5,21,1]],
                   offers=0,overflow=False,gold=2,room=0)
        q = point.select(35,data,FAMILIES)
        self.assertEqual(bind(q,row,data),dict(original=1,other=3))
        row["cards"][2][0] = 2
        with self.assertRaises(ValueError):
            bind(q,row,data)

    def test_missing_support_or_any_unknown_sale_evidence_is_review_only(self):
        x = point.select(35,sample(),FAMILIES)["x"]
        p = dict(delta=.7,penalty=.03,votes=4,total=4,minSupport=5)
        view = policy.scenario(award=False)
        choose = lambda v: policy.choice({"other":p},x,v)
        self.assertEqual(choose(view)["arm"],"other")
        for key in ("stopped","uncertainUid","unresolvedSale"):
            self.assertEqual(choose(dict(view,**{key:True}))["arm"],"original")
        cost = choose(view)["needMs"]["other"]
        self.assertEqual(choose(policy.scenario(award=True))["needMs"]["other"]-cost,14100)
        for v in (dict(view,remainingMs=cost),dict(view,canReady=False),dict(view,synthetic=False),
                  dict(view,scores={}),dict(view,scores=dict(view["scores"],price=.949)),
                  dict(view,scores=dict(view["scores"],timer=float("nan")))):
            self.assertEqual(choose(v)["reason"],"review")
        for m in (dict(p,minSupport=2),dict(p,votes=2),dict(p,penalty=.75)):
            self.assertEqual(policy.choice({"other":m},x,view)["arm"],"original")

    def test_excluded_team_has_no_observation_or_label_access(self):
        x = point.select(35,sample(),FAMILIES)["x"]
        data = [dict(seed=i,cohort=g,x=x,effects={a:dict(hidden=1,main=0,entry=0,extraLast=0,
                resold=0,retained=1) for a in policy.ARMS}) for i,g in enumerate(policy.TEAMS)]
        del data[0]["x"],data[0]["effects"]
        self.assertEqual(len(policy.subset(data,[data[0]["cohort"]])),4)
        with self.assertRaises(KeyError):
            policy.subset(data,[])
        with self.assertRaises(ValueError):
            policy.subset(data+[data[0]],[data[0]["cohort"]])
    def test_only_legal_same_price_ordinary_substitute_in_the_same_area(self):
        q = point.select(35,sample(),FAMILIES)
        self.assertEqual((q["expected"],q["other"]["index"],q["end"]),(0,1,5))
        x = dict(zip(point.FEATURES,q["x"],strict=True))
        self.assertEqual((x["coreFamilies"],x["gold"],x["room"],x["altGap"]),(2,2,0,5.))
        for field in (0,5,8,10,17,18):
            v = sample()
            v[1][2][field] = 1.
            self.assertEqual(point.select(35,v,FAMILIES)["other"]["code"],22)
            v[1][4][field] = 1.
            self.assertIsNone(point.select(35,v,FAMILIES))

    def test_skip_duplicates_upgrades_hidden_inventory_and_rewards(self):
        for code,zone in [(1,1),(2,2),(21,3)]:
            v = sample()
            v[0].append((1,code)+(0,)*9+(zone,))
            v[1].append([0.]*32)
            self.assertIsNone(point.select(35,v,FAMILIES))
        for field in (0,5,10,17,18):
            v = sample()
            v[1][1][field] = 1.
            self.assertIsNone(point.select(35,v,FAMILIES))
        for field in (17,26):
            v = sample()
            v[1][0][field] = .5
            self.assertIsNone(point.select(35,v,FAMILIES))

    def test_unknown_identity_and_nonfinite_scores_fail(self):
        v = sample()
        v[3][0] = (5,-1)
        with self.assertRaises(ValueError):
            point.select(35,v,FAMILIES)
        v = sample()
        v[5][1] = float("nan")
        with self.assertRaises(ValueError):
            point.select(35,v,FAMILIES)


if __name__ == "__main__":
    unittest.main()
