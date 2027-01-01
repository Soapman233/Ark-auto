"""Deterministic rules for offline repeated sale comparisons. No runtime required."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import alpha040_branch as branch
import ark_hold_trial as trial
import ark_hold_validate as validation
import ark_hold_value as value
from ark_hold_cases import follow
from ark_hold_audit import policy, receipts


class Holds(unittest.TestCase):
    def test_exact_order_and_no_unauthorized_intervention(self):
        chosen, best = [3,1,5,2], [2,1,3,2]
        declared = ((0,2,3),(2,3,5))
        branch.repeat_selection(chosen, best, declared)
        for wrong in [(), declared[:1], declared[::-1], declared*2, ((False,2,3),declared[1])]:
            with self.assertRaises(ValueError):
                branch.repeat_selection(chosen,best,wrong)
        with self.assertRaises(ValueError):
            branch.selection(chosen,best,True,dict(step=0,expected=2,alternative=3))
        with self.assertRaises(ValueError):
            branch.selection(chosen,best,False,None)

    def test_disjoint_greedy_schedule(self):
        cfg = dict(start=121910000,size=16,trainBlocks=list(range(10)),validBlocks=list(range(10,15)),
                   cohorts=list(value.COHORTS)*3)
        seeds = [dict(seed=121910000+i, tag="nonSale") for i in range(74)]
        trained = trial.schedule(cfg,seeds)
        valid = validation.schedule(cfg)
        self.assertEqual([r["seed"] for r in valid], list(range(121910160,121910240)))
        self.assertTrue(set(r["seed"] for r in trained).isdisjoint(r["seed"] for r in valid))
        for bad in [seeds[:-1], seeds[:73]+seeds[:1], seeds[:73]+[dict(seed=121910160,tag="nonSale")]]:
            with self.assertRaises(ValueError):
                trial.schedule(cfg,bad)
        with self.assertRaises(ValueError):
            validation.schedule(dict(cfg,validBlocks=list(range(9,14))))

    def test_protection_is_limited_to_first_family(self):
        def check(tag, **changes):
            args=dict(eligible=True, first=True, target=True, released=False, offers=0, overflow=False,
                      room=1, life=5, rnd=9, partner=False)
            args.update(changes)
            return policy(tag, **args)
        self.assertEqual(check("observe"),"observe")
        self.assertEqual(check("once"),"protect")
        self.assertEqual(check("once",first=False),"spent")
        self.assertEqual(check("hold",first=False,room=0),"protect")
        self.assertEqual(check("pivot",first=False),"protect")
        self.assertEqual(check("pivot",rnd=10,partner=True),"protect")
        for tag in trial.ARMS:
            self.assertEqual(check(tag,eligible=False),"outside")
            self.assertEqual(check(tag,target=False,first=False),"other")
        for k,v,r in [("rnd",10,"noPartner"),("room",0,"full"),("released",True,"released"),
                      ("offers",1,"pending"),("overflow",True,"overflow"),("life",4,"lowLife")]:
            self.assertEqual(check("pivot", **{k:v}), r)

    def test_refresh_then_full_hand_sale_eight_decisions_later(self):
        first = dict(step=192,uid=191)
        act = json.dumps(dict(kind="refresh"))
        hits = [dict(step=192,uid=191,first=True,reason="protect",chosen=act),
                dict(step=200,uid=191,first=False,reason="full")]
        before = dict(round=12,act=act,room=2,sold=19,cards=[[191,247,2]])
        sale = dict(before,act=json.dumps(dict(kind="sell",uid=191)),room=0)
        other = dict(sale,act=json.dumps(dict(kind="sell",uid=190)))
        after = dict(sale,ok=True,sold=20,cards=[])
        pairs = {192:(before,dict(before,ok=True)),196:(other,dict(other,ok=True)),200:(sale,after)}
        record = follow(first,hits,pairs)
        self.assertEqual(record["first"],"refresh")
        self.assertEqual(record["nextSale"],dict(round=12,step=200,distance=8,reason="full",room=0))
        after.update(cards=before["cards"])
        with self.assertRaises(ValueError):
            follow(first,hits,pairs)

    def test_receipts_cannot_cross_step_or_round(self):
        seed = 321
        def entry(point, step=0, rnd=1):
            return dict(seed=seed,round=rnd,point=point,step=step,ok=True,cards=[[5,4,1]],
                        act="end" if point in ("before","after") else None)
        rows = [entry(p) for p in ("before","after","layout","cleanup","end")]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            def load(records):
                (folder/"engine.log").write_text("".join("ARK_SEAT "+json.dumps(r)+"\n" for r in records))
                return receipts(folder,seed)
            self.assertEqual(len(load(rows)[1]),1)
            for bad in [rows[:-1],rows[1:],rows[:1]+[entry("after",1)]+rows[2:],
                        rows[:1]+[entry("after",rnd=2)]+rows[2:],rows[:2]+rows,
                        [dict(rows[0],cards=[[5,4,1],[5,4,2]])]+rows[1:]]:
                with self.assertRaises(ValueError):
                    load(bad)


class HoldValue(unittest.TestCase):
    def setUp(self):
        self.state = dict(core=2,rnd=9,life=16,zone=1,deployed=True,partner=True,elite=False,
                          pending=False,overflow=False,equipped=True,possibleMerge=False,room=2,
                          gold=3.,quote=2,opportunity=1,alternative=4,gap=.5)
        n = len(value.vector(self.state))
        w = [[.1]*len(value.OUTPUTS)]+[[0.]*len(value.OUTPUTS) for _ in range(n-1)]
        self.net = dict(version=1,training=value.TRAIN,rule=value.RULE,objectives=value.OUTPUTS,
                        coef=w,folds=[w]*5)

    def test_no_future_or_seed_features(self):
        x = value.vector(self.state)
        self.assertEqual(x,value.vector(dict(self.state,seed=8,cohort="yan",later=42,win=True)))
        for bad in [dict(life=0),dict(gap=float("nan")),dict(zone=2),dict(quote=-1),
                    dict(core=True),dict(alternative=2),dict(gold=-.5),dict(overflow=None)]:
            with self.assertRaises(ValueError):
                value.vector(dict(self.state, **bad))

    def test_uncertain_gain_and_merge_do_not_modify_the_simulation(self):
        self.assertEqual(value.choose(self.net,self.state)["arm"], "pivot")
        self.assertEqual(value.choose(self.net,dict(self.state,possibleMerge=True))["reason"],"merge")
        for bad in [dict(pending=True),dict(room=0),dict(life=4),dict(overflow=True)]:
            self.assertEqual(value.choose(self.net,dict(self.state,**bad))["reason"], "outside")
        negative = [[-v for v in row] for row in self.net["coef"]]
        noisy = dict(self.net, folds=self.net["folds"][:3]+[negative]*2)
        self.assertEqual(value.choose(noisy,self.state)["reason"], "unstable")
        self.assertEqual(value.choose(dict(self.net,coef=negative),self.state)["reason"], "nonpositive")


if __name__=="__main__":
    unittest.main()
