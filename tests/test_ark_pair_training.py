"""Lightweight tests for pair targets, campaign isolation and captured risk evidence."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_pair_match as campaign
import ark_pair_score as score
import ark_pair_gate as gate
from ark_pair_train import target
from ark_sale_review import review, SCORES


class OutcomeTrainingTests(unittest.TestCase):
    def test_never_leak_the_ranker_into_other_rounds_actions_or_sales(self):
        row = dict(state=dict(round=9,gold=1,life=10,room=5),gap=0.1,actions=[3,8],
                   plan=dict(round=9,count=5,expected=1,alternative=2))
        w = [0.]*gate.policy.WIDTH
        w[8*5] = .25
        model = dict(version=gate.policy.VERSION,weights=list(gate.policy.REWARDS),
                     games=3,coef=w,leaveOneOut=[w[:],w[:],w[:]],informativeGames={"3-8":3})
        self.assertEqual(gate.guard(row,1,2,model),"supported")
        self.assertEqual(gate.guard(None,1,2,model),"outside")
        for state in (dict(gold=3),dict(round=5),dict(round=14)):
            self.assertEqual(gate.guard(dict(row,state=dict(row["state"],**state)),1,2,model),"outside")
        self.assertEqual(gate.guard(row,1,3,model),"not-paired")
        self.assertEqual(gate.guard(row,1,1,model),"same")
        for kinds in ([2,8],[3,2]):
            self.assertEqual(gate.guard(dict(row,actions=kinds),1,2,model),"sale-needs-review")
        model["informativeGames"]["3-8"] = 2
        self.assertEqual(gate.guard(row,1,2,model),"sparse")
        model["informativeGames"]["3-8"] = 3
        model["leaveOneOut"][0][8*5]=-.25
        self.assertEqual(gate.guard(row,1,2,model),"unstable")

    def test_outcome_direction_ties_and_order(self):
        row = dict(plan=dict(expected=3,alternative=0,count=4),pairedOutcomeOnly=True,onPolicy=False,
                   before=dict(win=True,hid=True,hcl=False),after=dict(win=True,hid=True,hcl=True))
        self.assertEqual(target(row),(0,3,.5))
        self.assertEqual(target(dict(row,before=row["after"],after=row["before"])),(3,0,.5))
        self.assertEqual(target(dict(row,before=row["after"]))[2],0)
        for bad in (dict(onPolicy=True),dict(pairedOutcomeOnly=False),
                    dict(plan=dict(row["plan"],alternative=3)),dict(plan=dict(row["plan"],expected=True)),
                    dict(plan=dict(row["plan"],alternative=4)),dict(after=dict(win=False,hid=True,hcl=True))):
            with self.assertRaises(ValueError):
                target(dict(row,**bad))

    def test_no_training_or_validation_openings_in_match_set(self):
        cfg = dict(start=100,blocks=15,size=16,reserved=[[8000,256],[4000,48]])
        prior = dict(train=[dict(seeds=[4020])],test=dict(seeds=[4500]))
        groups = campaign.schedule(cfg,8000,prior)
        self.assertEqual((len(groups),groups[-1]["start"]+groups[-1]["games"]),(5,8240))
        for bad in (dict(start=7950),dict(reserved=[[8000,239]]),dict(reserved=[[8000,256],[8239,10]])):
            with self.assertRaises(ValueError):
                campaign.schedule(dict(cfg,**bad),8000,prior)
        for s in (8000,8239):
            with self.assertRaises(ValueError):
                campaign.schedule(cfg,8000,dict(prior,test=dict(seeds=[s])))

    def test_validate_whole_precommitted_cohort_sequence(self):
        plan = dict(primary="hcl",reference="full",learner="band_bonus",
                    models=dict(full=score.ref.EXPECTED[score.ref.WEIGHTS.name],base=score.BASE_MODEL,
                                previous="prior",candidate="candidate"),
                    greedy=True,offline=True,verifiedLive=False,deviceInputs=0,deployed=False,
                    rosters=score.ref.COHORTS,blocks=[dict(cohort=c,start=9000+i*48,games=48)
                                                    for i,c in enumerate(score.ref.COHORTS)])
        self.assertEqual(len(score.schedule(plan)),5)
        for change in (dict(blocks=plan["blocks"][:-1]),dict(blocks=plan["blocks"][::-1]),
                       dict(primary="win"),dict(models=dict(plan["models"],full="wrong")),dict(reference="base")):
            with self.assertRaises(ValueError):
                score.schedule(dict(plan,**change))

    def test_first_changed_choice_must_share_original_input(self):
        a = dict(view="identity",action=1,count=3,kind=2,round=10)
        b = dict(a,action=2,kind=8)
        self.assertIsNone(score.first_change([a],[a]))
        self.assertEqual(score.first_change([a,a],[a,b,dict(b,view="next")])["step"],1)
        for bad in ([dict(b,view="other")],[dict(a,count=4)],[a,a]):
            with self.assertRaises(ValueError):
                score.first_change([a],bad)


class CapturedSaleTests(unittest.TestCase):
    def setUp(self):
        self.ev = dict(commandId="order",node="HandSale.Click",slot=0,uid=7,round=6,
                       actionId=20,taskId=10,recognitionId=15,pcPressChecked=True,identityVerified=True,
                       localOnly=False,hudSec=20,requiredMs=14000,leftMs=19500,spentMs=1000,afterSec=12,
                       scores={k:.96 for k in SCORES})
        self.row = dict(decision="prep",commandId="order",command=dict(name="sell",uid=7),
                        state=dict(match=dict(round=6),self=dict(hand=[dict(kind="chess",id="a",uid=7)]+[None]*9)),
                        result=dict(handSlot=0,estimated=True,before=dict(round=6),after=dict(round=6)),
                        reserveSec=15,round=6,timeLeftSec=90,handSaleEvidence=self.ev)

    def test_no_sale_permission_even_if_no_veto(self):
        r = review(self.row,pc=True,sole_core=False)
        self.assertEqual((r["reason"],r["slackMs"]),("no-veto",5500))
        self.assertFalse(r["authorized"] or r["removalVerified"])
        self.assertEqual(review(self.row,pc=False,sole_core=False)["reason"],"unbound-order")
        self.ev.pop("pcPressChecked")
        self.assertEqual(review(self.row,pc=False,sole_core=False)["reason"],"no-veto")

    def test_each_missing_or_low_visual_read_requires_recheck(self):
        for k in SCORES:
            for x in (.9499,None,float("nan"),True,1.01):
                row = deepcopy(self.row)
                row["handSaleEvidence"]["scores"][k] = x
                with self.subTest(k=k,x=x):
                    self.assertEqual(review(row,pc=True,sole_core=False)["reason"],"uncertain-observation")

    def test_unknown_core_stale_receipt_and_slow_clock(self):
        for sole in (None,True,0):
            self.assertEqual(review(self.row,pc=True,sole_core=sole)["reason"],"unsafe-sale")
        for fields,reason in ((dict(commandId="previous"),"unbound-order"),(dict(uid=2),"unbound-order"),
                              (dict(leftMs=14000),"deadline"),(dict(hudSec=10),"deadline"),
                              (dict(localOnly=True),"clock"),(dict(requiredMs=12500),"clock"),
                              (dict(identityVerified=False),"unsafe-sale")):
            r=review(dict(self.row,handSaleEvidence=dict(self.ev,**fields)),pc=True,sole_core=False)
            self.assertEqual(r["reason"],reason)
        self.row["result"]["before"]["round"]+=1
        self.assertEqual(review(self.row,pc=True,sole_core=False)["reason"],"unbound-order")
        del self.row["result"]
        self.assertEqual(review(self.row,pc=True,sole_core=False)["reason"],"missing-evidence")


if __name__ == "__main__":
    unittest.main()
