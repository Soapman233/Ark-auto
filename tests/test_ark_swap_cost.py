"""Synthetic no-team comparisons. No decisions are delivered to a device."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_swap_cost as policy
import ark_swap_cost_fit as fit
from ark_policy import Evidence


class SwapCost(unittest.TestCase):
    def setUp(self):
        inc=dict(uid=11,baseId="a",profession="MEDIC",core=False,fieldCopies=0,elite=False,itemCount=0)
        out=dict(inc,uid=17,baseId="b",fieldCopies=1)
        self.opts=[dict(index=0,incoming=None,outgoing=None,risks=policy.base.roster._risks()),
                   dict(index=1,incoming=inc,outgoing=out,risks=policy.base.roster._risks(inc,out))]
        self.record=dict(team=False,ti=[0,0,0,13,1,0],tf=[0.]*32,ly=[0.]*288,
                         logits=[.8,.4],value=.1,options=[dict(kind="stay"),dict(kind="swap")])
        self.obs=policy.observation(self.record,self.opts)
        keys=list(policy.features(self.obs,1))
        weights=[[0.,0.,.03*float(k=="exchange"),0.,0.,0.] for k in keys]
        self.model=dict(version=policy.VERSION,outputs=policy.TARGETS,features=keys,weights=weights,
                        folds=[weights]*5,offline=True,deployed=False,rule=policy.RULE,recoveries=4)
        self.gates=dict(own=True,remaining=30.,reserve=10.,sale_free=True,rewards_clear=True,
                        verified_uids=(11,17),evidence=Evidence(1.,1.,True))

    def test_global_inputs_never_use_the_team_forward(self):
        self.record["counterfactual"]=dict(value=100.,logits=[-100.,10.])
        self.assertEqual(policy.observation(self.record,self.opts),self.obs)
        self.assertEqual(self.obs["desktop"],0)
        self.assertEqual(len(policy.choose(self.model,self.obs)["estimates"]),1)
        for update in (dict(team=True),dict(logits=[.1,float("inf")]),dict(tf=[])):
            with self.assertRaises(ValueError):
                policy.observation(dict(self.record,**update),self.opts)

    def test_tighter_margin_and_worse_vision_lower_utility_before_deadline(self):
        def decide(**changes):
            return policy.advise(self.model,self.obs,**dict(self.gates,**changes))
        good=decide()
        self.assertEqual(good["decision"],"review")
        for result in (decide(evidence=Evidence(.96,1.,True)),decide(remaining=11.2)):
            self.assertEqual(result["reason"],"stay")
            self.assertGreater(result["cost"],good["cost"])
        self.assertEqual(decide(remaining=11.)["reason"],"deadline")
        self.assertEqual(decide(evidence=Evidence(.94,1.,True))["reason"],"uncertain-observation")
        self.assertEqual(decide(own=False)["decision"],"stop")
        self.assertEqual(decide(verified_uids=(17,11))["reason"],"different-target")
        for changes in (dict(rewards_clear=None),dict(sale_free=False),dict(verified_uids=(True,17)),
                        dict(evidence=Evidence(1.,1.,False)),dict(remaining=10.)):
            self.assertEqual(decide(**changes)["decision"],"hold")

    def test_last_copy_is_never_suggested(self):
        self.opts[1]["risks"]["removesLastCore"]=True
        result=policy.choose(self.model,self.obs)
        self.assertEqual(result["index"],0)
        self.assertEqual(result["estimates"][0]["veto"],"last-core")

    def test_more_followup_steps_are_not_free(self):
        i=self.model["features"].index("exchange")
        self.model["weights"][i][5]=4.
        result=policy.choose(self.model,self.obs)
        self.assertEqual(result["index"],0)
        self.assertEqual(result["estimates"][0]["exchanges"],3)

    def test_no_action_available_and_no_confirmation(self):
        row=dict(r=13,k=0,n=3,a=1)
        self.assertEqual(fit.exchanges([row,dict(row,k=1,a=2),dict(r=13,k=2,n=1)]),2)
        self.assertEqual(fit.exchanges([dict(r=13,k=0,n=1)]),0)
        self.assertEqual(fit.exchanges([dict(row,r=12)]),0)
        for rows in ([dict(r=13,k=0,n=2)],[dict(row,k=1)],[dict(row,a=0),dict(row,k=1)]):
            with self.assertRaises(ValueError):
                fit.exchanges(rows)

    def test_missing_next_round_is_not_a_loss_of_cores(self):
        stay=dict(win=True,hid=True,hcl=True,count=3,damage=.7,exchanges=0)
        end=dict(stay,hid=False,hcl=False,exchanges=2,count=None,damage=None)
        self.assertEqual(fit.labels(stay,end),[0,-1,-1,None,None,2])


if __name__=="__main__":
    unittest.main()
