"""No real trajectories, runtimes or new training are needed by these checks."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_level_point as point
import ark_level_policy as policy
import ark_level_trial as trial
from ark_level_audit import delivery


def observation():
    ti = [(0,0,0,8,1)+(0,)*7,(1,7)+(0,)*9+(1,),(1,7)+(0,)*9+(2,),(2,7,0,0,0,4)+(0,)*6]
    tf = [[0.]*32 for t in ti]
    tf[0][1:5] = [.4,.25,4/6,7/15]
    tf[0][9:11] = [.1,.8]
    tf[0][13] = tf[0][27] = 1.
    f = tf[-1]
    f[0],f[2],f[3],f[6],f[7],f[10],f[14] = 1.,.4,1.,.5,1.,1.,1.
    return (ti,tf,[4,1],[(-1,-1),(3,-1)],[0,7],[2.,1.],[0,0],"a"*64)


class Level(unittest.TestCase):
    def setUp(self):
        self.obs = observation()
        self.q = point.select(10,self.obs,{7})
        self.value = dict(base="level",other="merge",minSupport=4,delta=.5,cost=.1,total=4,votes=3)

    def test_shared_budget(self):
        self.assertEqual((self.q["base"],self.q["levelPrice"],self.q["slot"]),("level",7,3))
        self.assertEqual(policy.state(self.q["x"])["shortfall"],1)
        self.obs[5][1] = 3.
        self.assertEqual(point.select(10,self.obs,{7})["base"],"merge")
        self.obs[1][0][1] = 9/20
        self.assertIsNone(point.select(10,self.obs,{7}))

    def test_one_sided_or_unbound(self):
        for row,key,val in ((0,9,0),(0,3,5/6),(-1,10,0),(-1,8,1)):
            tensors = deepcopy(self.obs)
            tensors[1][row][key] = val
            self.assertIsNone(point.select(10,tensors,{7}))
        self.obs[3][0] = (1,-1)
        with self.assertRaises(ValueError):
            point.select(10,self.obs,{7})

    def test_evidence(self):
        a = dict(round=8,gold=8,room=1,sold=0,cards=[[4,7,1],[6,7,2]],offers=0,overflow=False,
                 act='{"kind":"level"}')
        b = dict(a,ok=True,gold=1)
        self.assertEqual(delivery(self.q,{10:(a,b)},"level",8,5)["after"],1)
        with self.assertRaises(ValueError):
            delivery(self.q,{10:(a,b)},"level",8,4)
        a["act"] = '{"kind":"buy","idx":3}'
        c = dict(b,gold=6,cards=[[8,8,1]],offers=2,overflow=True)
        self.assertTrue(delivery(self.q,{10:(a,c)},"merge",8,4)["overflow"])
        for change in (dict(gold=7),dict(cards=[[4,8,1]]),dict(cards=[[7,9,1]])):
            with self.assertRaises(ValueError):
                delivery(self.q,{10:(a,dict(c,**change))},"merge",8,4)

    def test_stress(self):
        x = self.q["x"]
        for device in ("adb","pc"):
            view = policy.scenario(device)
            result = policy.choose(x,self.value,view)
            self.assertEqual(result["arm"],"merge")
            for change in (dict(stopped=True),dict(reconciled=False),dict(left=result["needMs"]),
                           dict(scores=dict(view["scores"],clock=.94))):
                self.assertFalse(policy.choose(x,self.value,dict(view,**change))["feasible"])
        for change in (dict(votes=2),dict(minSupport=2),dict(delta=.1)):
            self.assertEqual(policy.choose(x,dict(self.value,**change),view)["arm"],"level")
        x[12],x[22] = 1,5
        self.assertFalse(policy.choose(x,self.value,view)["feasible"])

    def test_label_direction(self):
        a = dict(hcl=True,win=True,hid=True,last=1,resold=True)
        b = dict(a,hcl=False,last=0,resold=False)
        self.assertEqual(policy.effects(dict(level=a,merge=b)),
                         dict(hidden=1,main=0,entry=0,core=-1,resale=-1))

    def test_separation(self):
        inventory = dict(blockedStartCount=[],blockedUnique=0)
        groups = trial.schedule(inventory)
        self.assertEqual(len({row["seed"] for row in groups}),500)
        with self.assertRaises(ValueError):
            trial.schedule(dict(blockedStartCount=[[groups[0]["seed"],1]],blockedUnique=1))


if __name__=="__main__":
    unittest.main()
