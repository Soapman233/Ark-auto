"""No engine, training corpus, device or external dependencies required."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from ark_policy import Evidence
import ark_swap_context as context
import ark_swap_fit as fit
import ark_swap_review as review


def option(enter=None,leave=None):
    return dict(incoming=enter,outgoing=leave,risks=context.roster._risks(enter,leave))


class ContextChoice(unittest.TestCase):
    def setUp(self):
        self.card=dict(baseId="a",core=False,fieldCopies=1,itemCount=1,elite=False,profession="SNIPER")
        enter=dict(self.card,baseId="b",fieldCopies=0,itemCount=0)
        rows=[[0.]*144 for _ in range(3)]
        for i,row in enumerate(rows):
            row[134]=float(i)
            row[136]=float(-i)
        state=dict(rows=rows,expected=1,scores=[1.,2.,0.],count=3,step=20)
        cur=dict(critic=.9,lineupSurvival=3.,mates=.8)
        self.obs=dict(state=state,arms=dict(runner=0,strength=2),context=cur,
                      options=[option(),option(enter,self.card),option(enter,self.card)])
        keys=list(context.inputs(self.obs,2))
        w=[[0.,0.,float(k=="score"),0.] for k in keys]
        self.model=dict(version=context.VERSION,rule=context.RULE,features=keys,outputs=context.TARGETS,
                        offline=True,deployed=False,recovered=3,weights=w,folds=[w]*5)
        self.gates=dict(own=True,remaining=14,reserve=7,sale_free=True,
                        observation=Evidence(.95,6,True),identity_checked=True)

    def test_current_state_never_shadows_action(self):
        x=context.inputs(self.obs,2)
        self.assertLess(x["survival"],0)
        self.assertEqual(x["lineupSurvival"],3)
        self.assertAlmostEqual(x["risk.survival"],.1*x["survival"])
        self.assertEqual(context.choose(self.model,self.obs)["alternative"],2)
        for i in (False,1,3):
            with self.assertRaises(ValueError):
                context.inputs(self.obs,i)
        self.obs["context"]["survival"]=3.
        with self.assertRaises(ValueError):
            context.inputs(self.obs,2)

    def test_substituting_another_core_cannot_hide_last_copy_loss(self):
        self.obs["options"][2]=option(dict(self.card,core=True,baseId="c",fieldCopies=0),dict(self.card,core=True))
        self.assertEqual(self.obs["options"][2]["risks"]["coreDelta"],0)
        pick=context.choose(self.model,self.obs)
        self.assertEqual(pick["alternative"],1)
        self.assertEqual(pick["estimates"][1]["veto"],"last-core")

    def test_all_vetoes_and_model_schema(self):
        e=dict(main=0.,entry=0.,hidden=.5,core=0.,se=0.,votes=5)
        for patch,why in ((dict(main=-.02),"progress"),(dict(entry=-.02),"progress"),
                          (dict(core=-.11),"formation"),(dict(votes=3),"support"),
                          (dict(se=.5),"uncertain"),(dict(hidden=.025),"uncertain")):
            self.assertEqual(context.veto(option(),dict(e,**patch),3),why)
        self.assertEqual(context.veto(option(),e,2),"support")
        self.obs["context"].pop("mates")
        with self.assertRaises(ValueError):
            context.choose(self.model,self.obs)

    def test_review_only_with_positive_identification_and_time(self):
        self.assertEqual(context.advise(self.model,self.obs,**self.gates),dict(decision="review",index=2))
        for patch,why in ((dict(remaining=7),"reserve"),(dict(remaining=13),"deadline"),
                          (dict(sale_free=None),"sale-risk"),(dict(identity_checked=False),"identity"),
                          (dict(observation=Evidence(.949,1,True)),"uncertain-observation"),
                          (dict(observation=Evidence(1,1,False)),"identity"),
                          (dict(observation=Evidence(1,1,True,conflict=True)),"conflicting-identity")):
            self.assertEqual(context.advise(None,None,**dict(self.gates,**patch)),dict(decision="hold",reason=why))
        for patch in (dict(own=None),dict(remaining=float("nan")),dict(reserve=0)):
            self.assertEqual(context.advise(None,None,**dict(self.gates,**patch))["decision"],"stop")


class Outcomes(unittest.TestCase):
    def test_missing_round_does_not_become_zero(self):
        a=dict(win=False,hid=False,hcl=False,count=None)
        b=dict(win=True,hid=True,hcl=True,count=3)
        self.assertEqual(fit.labels(a,b),[1,1,1,None])
        self.assertEqual(fit.labels(b,dict(b,count=2,hcl=False)),[0,0,-1,-1])

    def test_duplicate_instance_invalidates_trace(self):
        unit=dict(u=17,k="chess",id="a")
        st=dict(hand=[None,unit],temp=[],board=[["10,4",dict(unit,u=18)]])
        self.assertEqual(review.trace.holdings(st),{17:"a",18:"a"})
        st["temp"].append(unit)
        with self.assertRaises(ValueError):
            review.trace.holdings(st)

    def test_sign_and_simultaneous_bounds(self):
        a=[True]*470+[False]*10
        b=[True]*480
        plus=review.paired(a,b)
        minus=review.paired(b,a)
        self.assertLess(plus["lower95"],0.)
        self.assertEqual(plus["gains"],minus["losses"])
        self.assertAlmostEqual(plus["upper95"],-minus["lower95"])
        self.assertEqual(plus["exactSignP"],2/1024)
        self.assertEqual(review.paired(a,a)["exactSignP"],1.)

    def test_strict_exclusion_keeps_original_denominator(self):
        a=dict(win=True,hid=True,hcl=True,count=4)
        b=dict(a,count=None,hcl=False)
        rows=[dict(seed=i,cohort="c",eligible=True,changed=True,fallback=[0,i],original=b,candidate=a)
              for i in (0,1)]
        report=review.summary(rows)
        self.assertEqual(report["allOpenings"]["hcl"]["gains"],2)
        self.assertEqual(report["strict"]["openings"],1)
        self.assertEqual(report["allOpenings"]["roster"]["bothSeen"],0)
        self.assertFalse(report["superiority"])


if __name__=="__main__":
    unittest.main()
