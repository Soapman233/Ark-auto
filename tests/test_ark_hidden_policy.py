"""No Rust data required for these offline policy and gating tests."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_hidden_policy as policy
from ark_hidden_audit import validate
from ark_hidden_train import samples, report
from ark_hidden_swap import options
from ark_policy import Evidence


def scene():
    common={name:1. for name in policy.CONTEXT}
    common.update(deployed=1.,**{"stage.a":1.})
    choices=[dict(index=i,logit=3-i,moved=i,features=dict(moved=i,layerDelta=2*i,gains=2*i,losses=0.))
             for i in range(3)]
    return dict(common=common,seed=100,options=choices,n=3,expected=0,round=15)


def model(row):
    keys=list(policy.inputs(row,1))
    weights=[[1. if k=="layerDelta" else 0.,0.,0.] for k in keys]
    return dict(offline=True,deployed=False,weights=weights,folds=[deepcopy(weights) for _ in range(5)],
                version=policy.VERSION,heads=list(policy.HEADS),keys=keys,winningOpenings=3,cohorts=list("abcde"))


class HiddenPolicy(unittest.TestCase):
    def setUp(self):
        self.row=scene()
        self.net=model(self.row)
        self.guards=dict(remaining=15.,ready_reserve=8.,own=True,sale_free=True,observation=Evidence(.95,6.,True))

    def test_veto_without_prediction(self):
        for kw,reason in ((dict(own=1),"unverified-turn"),(dict(remaining=float("nan")),"clock"),
                          (dict(remaining=8.),"reserve"),(dict(sale_free=None),"sale-risk"),
                          (dict(observation=Evidence(.949,3.,True)),"uncertain-observation"),
                          (dict(observation=Evidence(.99,7.,True)),"deadline"),
                          (dict(observation=Evidence(.99,4.,False)),"unverified-roster"),
                          (dict(observation=Evidence(.99,4.,True,conflict=True)),"conflicting-identity")):
            self.assertEqual(policy.advise(None,None,**{**self.guards,**kw})["reason"],reason)
        self.assertEqual(policy.advise(self.net,self.row,**self.guards),dict(decision="review",index=2))

    def test_no_override_on_small_support_or_dissent(self):
        self.net["winningOpenings"]=2
        r=policy.rank(self.net,self.row)
        self.assertEqual((r["raw"],r["cautious"]),(2,0))
        self.net["winningOpenings"]=3
        self.net["folds"][1]=[[-a,b,c] for a,b,c in self.net["folds"][1]]
        self.assertEqual(policy.rank(self.net,self.row)["cautious"],0)

    def test_damage_only_does_not_win(self):
        for matrix in [self.net["weights"],*self.net["folds"]]:
            for x in matrix:
                x[:]=[0,1,1]
        self.assertEqual(policy.rank(self.net,self.row)["raw"],0)
        self.assertEqual(policy.rank(self.net,self.row)["cautious"],0)

    def test_baseline_may_be_nonzero_and_outcomes_are_excluded(self):
        x=policy.inputs(self.row,1)
        self.row.update(expected=1,seed=108,win=False,hcl=True)
        self.assertEqual(policy.inputs(self.row,0),{k:-v for k,v in x.items()})
        self.assertTrue(all(v==0 for v in policy.inputs(self.row,1).values()))
        self.net["weights"][0][0]=float("inf")
        with self.assertRaises(ValueError):
            policy.rank(self.net,self.row)

    def test_one_opening_of_weight_and_score_every_assignment(self):
        opts=[dict(victory=b,seconds=t,share=s) for b,t,s in [(True,60,1.),(True,30,1.),(False,90,.8)]]
        g=dict(decision=self.row,outcomes=opts,seed=100,cohort="a",win=True,hid=True,hcl=True,fallback=0,skipped=0)
        batch=list(samples([g]))
        self.assertEqual(sum(s[3] for s in batch),1.)
        self.assertEqual(batch[0][2],[0,0,.5])
        self.assertEqual(batch[1][2][0],-1)
        self.assertIsNone(batch[1][2][2])
        h=dict(seed=101,cohort="b",win=False,hid=False,hcl=False,fallback=1,skipped=0)
        totals=report([g,h],self.net)["totals"]
        self.assertEqual((totals["openings"],totals["baseline"],totals["rawLost"],totals["raw"]),(2,1,1,0))

    def test_swap_can_choose_stay_and_never_repeats_best(self):
        self.assertEqual(options([1,2,3],[1,0,10],2),dict(runner=1,strength=0))
        self.assertEqual(options([3,2,1],[0,1,1],0),dict(runner=1,strength=1))
        with self.assertRaises(ValueError):
            options([0,1],[0,1],0)

    def test_bad_labels_are_rejected(self):
        options=[dict(index=i,victory=True,seconds=40.,share=1.,damage=[.25]*4,
                      teamLp=8.,board=[[23,"1,2","UP","chess","a"]]) for i in range(3)]
        sample=dict(options=options,seed=100,chosen=0,pairs=[[0,2],[1]])
        validate(sample,self.row,dict(hcl=True,hid=True))
        for corrupt in (dict(pairs=[[1,2]]),dict(seed=101),dict(chosen=2)):
            with self.assertRaises(ValueError):
                validate({**sample,**corrupt},self.row,dict(hcl=True,hid=True))
        options[1]["board"][0][0]=24
        with self.assertRaises(ValueError):
            validate(sample,self.row,dict(hcl=True,hid=True))


if __name__=="__main__":
    unittest.main()
