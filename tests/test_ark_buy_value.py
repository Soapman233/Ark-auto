"""Synthetic evidence and paired training semantics. No device, simulator or runtime."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_buy_fit as fit
import ark_buy_dev as dev
import ark_buy_risk as risk
from ark_buy_fit import policy, pairs
from ark_buy_point import choose, mark


def example():
    n = len(policy.NAMES)
    def head(gain):
        w = [[0.,0.,gain,0.,0.,0.,0.,0.]]+[[0.]*len(policy.TARGETS) for _ in range(n-1)]
        return dict(weights=w,folds=[[r[:] for r in w] for _ in range(5)],gains=5)
    model = dict(version=policy.VERSION,offline=True,deployed=False,rule=policy.RULE,
                 features=list(policy.NAMES),targets=list(policy.TARGETS),
                 heads=dict(buy=head(.021),end=head(-.04)))
    obs = dict(x=[1.]+[0.]*(n-1),pending=False,slot=2,code=32,gold=5,price=4,room=1)
    evidence = {a:policy.Evidence(1.,1.,True) for a in ("refresh","buy")}
    opts = dict(own=True,remaining=26,reserve=6,settled=True,sale_free=True,
                shelf=(2,32,4,5,1),evidence=evidence)
    return model,obs,opts


class TestBuy(unittest.TestCase):
    def test_highest_ranked_legal_core(self):
        book = {42:"X",99:"Y"}
        types,codes = [0,3,2,1,1,1],[0,0,42,99,42,8]
        self.assertEqual(choose(types,codes,[1,6,5,3,3,4],book),(1,3,0))
        self.assertIsNone(choose(types,codes,[1,2,6,3,3,4],book))
        self.assertIsNone(choose(types,codes,[1,6,5,3,3,4],{}))
        with self.assertRaises(ValueError):
            choose(types,codes,[1,6,5,float("nan"),3,4],book)

    def test_pair_names_require_actual_slot_and_target(self):
        row = dict(seed=19,step=5,round=12,count=5,expected=1,alternative=4,end=0,slot=2)
        self.assertEqual(pairs.receipt(row,"buy")["changed"],dict(kind="buy",idx=2))
        self.assertEqual(mark(row,"end")["alternative"],0)
        with self.assertRaises(ValueError):
            mark(dict(row,alternative=1),"buy")
        with self.assertRaises(ValueError):
            mark(row,"sell")

    def test_absent_board_is_unobserved(self):
        base = dict(win=True,hid=True,hcl=False,field=False,lastSale=None,cores=None,sales=1,steps=4)
        new = dict(base,hcl=True,field=True,lastSale=True,cores=2,sales=2,steps=3)
        self.assertEqual(fit.labels(base,new),[0,0,1,1,None,None,1,-1])
        with self.assertRaises(ValueError):
            fit.labels(base,dict(new,hcl=1))

    def test_cost_consumes_a_small_model_advantage(self):
        m,o,params = example()
        self.assertEqual(policy.advise(m,o,**params)["decision"],"review")
        self.assertEqual(policy.advise(m,o,**dict(params,remaining=7.1))["reason"],"execution-cost")
        params["evidence"]["buy"] = policy.Evidence(.96,1.,True)
        self.assertEqual(policy.advise(m,o,**params)["reason"],"execution-cost")
        params["evidence"]["buy"] = policy.Evidence(.94,1.,True)
        self.assertEqual(policy.advise(m,o,**params)["reason"],"uncertain-observation")

    def test_conflict_or_unknown_never_authorizes_switch(self):
        m,o,p = example()
        for key,val in (("own",1),("reserve",0),("remaining",6),("settled",None),("sale_free",False),
                        ("shelf",(2,32,4,5,True)),("shelf",(1,32,4,5,1)),("evidence",{})):
            self.assertNotEqual(policy.advise(m,o,**dict(p,**{key:val}))["decision"],"review")
        for ev in (policy.Evidence(1.,1.,False),policy.Evidence(1.,1.,True,conflict=True),
                   policy.Evidence(1.,None,True),policy.Evidence(1.,20.,True)):
            p["evidence"]["refresh"] = ev
            self.assertEqual(policy.advise(m,o,**p)["decision"],"recheck")

    def test_lack_of_support_and_last_copy_risk(self):
        m,o,p = example()
        head=m["heads"]["buy"]
        head["gains"]=2
        self.assertEqual(policy.predict(m,o,"buy")["veto"],"insufficient-recoveries")
        head["gains"]=4
        head["weights"][0][4]=.06
        self.assertEqual(policy.predict(m,o,"buy")["veto"],"last-copy-risk")
        self.assertEqual(policy.advise(m,o,**p)["decision"],"hold")
        m["deployed"]=True
        with self.assertRaises(ValueError):
            policy.choose(m,o)

    def test_holdout_disagreement(self):
        m,o,_ = example()
        m["heads"]["buy"]["folds"][0][0][2] = -.1
        self.assertEqual(policy.predict(m,o,"buy")["veto"],"uncertain-benefit")
        self.assertEqual(policy.choose(m,o)["arm"],"refresh")

    def test_diagnostic_uses_full_development_denominator(self):
        control = dict(win=True,hid=True,hcl=False)
        other = dict(win=True,hid=True,hcl=True)
        stale = dict(control,steps=9,lastSale=None,field=None)
        selected = dict(other,steps=8,lastSale=True,field=True)
        cases = [dict(seed=1,selected="buy",results=dict(refresh=stale,buy=selected))]
        totals = dev.score(cases,{1:control,2:other},"learned")
        self.assertEqual((totals["n"],totals["eligible"],totals["changed"]),(2,1,1))
        self.assertEqual(totals["hcl"]["candidate"],2)
        self.assertEqual(totals["win"]["candidate"],2)
        with self.assertRaises(ValueError):
            dev.score(cases,{1:other,2:other},"learned")

    def test_advisory_grid_verifies_candidate_and_control(self):
        m,o,_ = example()
        variants = risk.cases(o)
        for name in risk.BLOCKS:
            self.assertNotEqual(policy.advise(m,o,**variants[name])["decision"],"review")
        self.assertEqual(policy.advise(m,o,**variants["clear"])["decision"],"review")


if __name__=="__main__":
    unittest.main()
