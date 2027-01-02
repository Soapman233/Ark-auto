"""Synthetic prefix, identity and decision boundaries. No engine, game or weights."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/"tools")]
from test_ark_level import observation
from test_ark_fund import seller
import ark_reoffer_policy as policy
import ark_reoffer_audit as audit
import ark_reoffer_experiment as experiment
import ark_reoffer_trial as trial
from ark_reoffer_policy import point


def hand():
    data = observation()
    seller(data,11,score=.1)
    seller(data,21,score=3.)
    data[2].append(0)
    data[3].append((-1,-1))
    data[4].append(0)
    data[5].append(-1.)
    data[6].append(0)
    return data


class Reoffer(unittest.TestCase):
    def setUp(self):
        self.data = hand()
        self.cores = {21:(21,22),22:(21,22)}
        self.q = point.select(7,self.data,self.cores)
        self.x = self.q["x"]
        self.y = [1,9,2,1,0,0,0,3.]
        self.value = dict(minSupport=5,total=4,votes=3,delta=.5,cost=.1)

    def test_one_legal_unlinked_spare(self):
        self.assertEqual((self.q["first"]["expected"],self.q["first"]["alternative"]),(3,2))
        for k in (0,4,5,10,17,18):
            d = deepcopy(self.data)
            d[1][4][k] = 1
            self.assertIsNone(point.select(7,d,self.cores))
        for code in (22,29,7):
            d = deepcopy(self.data)
            d[0][4] = (1,code,*d[0][4][2:])
            d[4][2] = code
            self.assertIsNone(point.select(7,d,self.cores))
        d = deepcopy(self.data)
        d[1][0][26] = .2
        self.assertIsNone(point.select(7,d,self.cores))
        self.assertTrue(audit.collect.blocked(dict(overflow=True,offers=0)))
        self.assertTrue(audit.collect.blocked(dict(overflow=False,offers=1)))
        with self.assertRaises(ValueError):
            audit.collect.blocked(dict(overflow=0,offers=0))

    def test_follow_only_original_uid_and_round(self):
        sale = dict(act='{"kind":"sell","uid":124}',round=8)
        with patch.object(point,"_inputs",return_value=self.data) as read:
            def follow(row,uid):
                return point.follow(None,self.q,{8:(row,row)},uid,self.cores)
            self.assertIsNone(follow(sale,125))
            self.assertIsNone(follow(dict(sale,round=9),124))
            read.assert_not_called()
            end = follow(sale,124)["second"]
            self.assertEqual((end["step"],end["expected"],end["alternative"]),(8,3,4))
            a = dict(round=8,act='{"kind":"end"}',ok=True,overflow=False,offers=0,
                     cards=[[124,21,2]],room=9,gold=3,sold=4)
            audit.check_end({8:(a,a)},end,124)
            with self.assertRaises(ValueError):
                audit.check_end({8:(a,dict(a,gold=4))},end,124)
            with self.assertRaises(ValueError):
                audit.check_end({8:(a,a),9:(a,a)},end,124)

    def test_new_uid_or_same_family_is_not_retention(self):
        a = dict(round=8,act='{"kind":"sell","uid":124}',ok=True)
        b = dict(cards=[[127,22,1]],gold=3,room=1)
        out = audit.observed(self.q,124,{7:(a,a)},{8:dict(end=b)},self.cores)
        self.assertEqual((out["sold"],out["current"]["uid"],out["final"]["family"]),(8,False,True))
        b["cards"][0][0] = 124
        with self.assertRaises(ValueError):
            audit.observed(self.q,124,{7:(a,a)},{8:dict(end=b)},self.cores)
        b["cards"][0][1] = 21
        with self.assertRaises(ValueError):
            audit.observed(self.q,124,{7:(a,a)},{8:dict(end=b)},self.cores)

    def test_no_second_state_before_decision(self):
        nets = dict.fromkeys(policy.STAGES)
        view = policy.scenario()
        with patch.object(policy,"predict",return_value=self.value):
            d = policy.decide(nets,self.x,lambda:self.fail("future read"),dict(view,stopped=True))
            self.assertEqual(d["arm"],"original")
            for k in ("reconciled","sameUid","sameFrame","lastCopy"):
                d = policy.decide(nets,self.x,lambda:(self.y,dict(view,**{k:False})),view)
                self.assertEqual(d["arm"],"swap")
            self.assertEqual(policy.decide(nets,self.x,lambda:(self.y,view),view)["arm"],"end")

    def test_budget_and_score_are_required_twice(self):
        for stage,x in (("swap",self.x),("end",self.x+self.y)):
            for device in ("pc","adb"):
                view = policy.scenario(device)
                pick = policy.choose(stage,x,self.value,view)
                self.assertTrue(pick["change"])
                for bad in (dict(left=pick["needMs"]),dict(stopped=1),dict(offers=True),
                            dict(scores=dict(view["scores"],seller=.94)),dict(sameUid=False)):
                    self.assertFalse(policy.choose(stage,x,self.value,dict(view,**bad))["feasible"])
                for bad in (dict(minSupport=2),dict(votes=2),dict(delta=.1)):
                    self.assertFalse(policy.choose(stage,x,dict(self.value,**bad),view)["change"])
        with self.assertRaises(ValueError):
            policy.state("swap",self.x+self.y)

    def test_fit_excludes_full_cohort(self):
        rows = [dict(cohort=g,seed=i,x=self.x,labels=dict.fromkeys(policy.HEADS,1))
                for i,g in enumerate(policy.GROUPS)]
        group = policy.GROUPS[0]
        model = policy.train(rows,"swap",group)
        self.assertEqual(model["full"]["count"],4)
        self.assertNotIn(group,model["votes"])
        self.assertEqual(policy.predict(model,"swap",self.x)["minSupport"],0)
        with self.assertRaises(ValueError):
            policy.train(rows+rows[:1],"swap")
        with self.assertRaises(ValueError):
            policy.predict(dict(model,deployed=True),"swap",self.x)
        with self.assertRaises(ValueError):
            policy.predict(model,"end",self.x+self.y)

    def test_collateral_and_final_uid_are_separate(self):
        base = dict(hcl=True,hid=True,win=True,cores14=2,current=dict(uid=False))
        extra = dict(base,hcl=False,cores14=1,current=dict(uid=True),final=dict(uid=False))
        effects = policy.effects(base,extra)
        self.assertEqual((effects["hidden"],effects["core"],effects["resale"]),(-1,-1,1))
        group = dict(seed=1,cohort="standard")
        task = dict(group,x=self.x)
        record = dict(group,original=base,swap=extra,end=base,veto=False,
                      later=dict(y=self.y),fallback=dict(original=0,swap=0,end=0))
        plan = dict(**audit.FLAGS,tasks=[task],scripts={})
        data = dict(**audit.FLAGS,plan=audit.PIN,rows=[record],scripts={})
        rows = experiment.samples(plan,data)
        self.assertEqual(rows["swap"][0]["x"],self.x)
        self.assertEqual(rows["end"][0]["x"],self.x+self.y)
        self.assertEqual(rows["end"][0]["labels"]["hidden"],1)
        record["fallback"]["end"] = 1
        self.assertEqual(experiment.samples(plan,data),dict(swap=[],end=[]))

    def test_rejected_openings_stay_in_denominator(self):
        a = dict(win=True,hid=True,hcl=True)
        b = dict(a,hcl=False)
        controls = [dict(a,seed=1),dict(b,seed=2),dict(a,seed=3)]
        orig = dict(b,current=dict(uid=False,onBoard=False),final=dict(uid=False,family=True),
                    sold=7,remaining=5,cores14=2)
        swap = dict(orig,hcl=True,sold=8,current=dict(uid=True,onBoard=True),remaining=3)
        paths = [dict(seed=1,veto=True,original=a),dict(seed=2,veto=False,original=orig,swap=swap)]
        choices = {1:dict(pc="original"),2:dict(pc="swap")}
        r = experiment.summarize(controls,paths,choices,["pc"])["pc"]
        self.assertEqual((r["total"],r["compared"],r["hcl"],r["change"],r["gains"]),(3,1,3,1,1))
        self.assertEqual((r["held"],r["laterSale"],r["final"],r["family"]),(1,1,0,1))
        choices[1]["pc"] = "swap"
        with self.assertRaises(ValueError):
            experiment.summarize(controls,paths,choices,["pc"])

    def test_development_only_runs_possible_changes(self):
        nets = dict.fromkeys(policy.STAGES)
        with patch.object(policy,"predict",return_value=self.value):
            initial = trial.select(nets,self.q)
            self.assertTrue(trial.changed(dict(initial=initial)))
            second = trial.select(nets,self.q,dict(y=self.y))
            self.assertEqual((initial["pc"],second["pc"],second["rawFirst"]),("swap","end","swap"))
            for key in ("late","unsettled","weak","wrongUid"):
                self.assertEqual((initial[key],second[key]),("original","original"))
        with patch.object(policy,"predict",return_value=dict(self.value,delta=-.1)):
            self.assertFalse(trial.changed(dict(initial=trial.select(nets,self.q))))


if __name__=="__main__":
    unittest.main()
