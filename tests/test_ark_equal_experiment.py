"""Data-free tests for paired R10 fitting, holdouts and offline accounting."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"tools"),str(HERE)]
import ark_equal_experiment as exp
import ark_equal_policy as learn
from ark_equal_collect import label, check_launch
from test_ark_equal_risk import proposal


def vector():
    x = [0.]*len(learn.INPUTS)
    x[learn.INPUTS.index("deployed")] = 7.
    return x


def model(held="yan"):
    n = len(vector())
    def node(groups):
        net = dict(scale=[0.]*n,means=[0.]*n,coef=[[4.]+[0.]*n,[0.]*(n+1)],
                   games=50,gains=5,losses=4)
        return dict(net=net,games=50,gains=5,losses=4,exclude=sorted(groups),aux=[[0.]*(n+1) for _ in range(3)])
    return dict(**learn.FLAGS,version=learn.VERSION,inputs=list(learn.INPUTS),rule=learn.RULE,
                held=held,full=node([held]),votes={g:node([held,g]) for g in learn.GROUPS if g!=held})


def rows():
    return [dict(seed=i,cohort=g,x=vector(),effects=dict(hidden=1,main=0,last=0,sold=0))
            for i,g in enumerate(learn.GROUPS)]


class EqualChoiceTests(unittest.TestCase):
    def test_excluded_group_labels_and_vectors_are_never_used(self):
        batch = rows()
        del batch[-1]["effects"],batch[-1]["x"]
        subset = learn.subset(batch,["yan"])
        self.assertEqual(len(subset),4)
        self.assertTrue(all(g!="yan" for g,_,_ in subset))
        with self.assertRaises(KeyError):
            learn.subset(batch,["sargon"])

    def test_duplicate_or_missing_group_is_fatal(self):
        batch = rows()
        for bad in (batch+batch[:1],batch[:-1],batch+[dict(batch[0],seed=55,cohort="unknown")]):
            with self.assertRaises(ValueError):
                learn.subset(bad)

    def test_fold_contaminated_with_its_test_team_is_rejected(self):
        m = model()
        m["votes"]["standard"]["exclude"] = ["standard"]
        with self.assertRaises(ValueError):
            learn.predict(m,vector())

    def test_relative_gain_does_not_bypass_both_guards(self):
        q,m = proposal(),model()
        data = exp.compare(m,q,vector())
        self.assertTrue(data["changes"]["protected"])
        self.assertFalse(data["changes"]["unresolved"])
        self.assertFalse(data["changes"]["deadline"])
        self.assertFalse(data["changes"]["original"])
        self.assertTrue(data["changes"]["raw"])
        q["room"] = 1
        data = exp.compare(m,q,vector())
        self.assertFalse(data["changes"]["protected"])
        self.assertTrue(data["changes"]["raw"])
        self.assertFalse(data["changes"]["supported"])

    def test_risk_of_final_core_and_loss_of_support(self):
        m = model()
        for node in m["votes"].values():
            node["aux"][1][0] = 12.
        info = exp.compare(m,proposal(),vector())
        self.assertEqual(info["checks"]["protected"]["reason"],"votes")
        vote = m["votes"]["standard"]
        vote["gains"]=vote["net"]["gains"]=2
        self.assertEqual(exp.compare(m,proposal(),vector())["checks"]["protected"]["reason"],"support")

    def test_raw_preference_alone_is_not_actionable(self):
        pred = dict(votes=3,total=4,support=4,delta=.05,penalty=.03)
        self.assertFalse(learn.select(pred,dict(status="eligible",cost=.04))["change"])
        self.assertFalse(learn.select(None,dict(status="rejected"))["change"])
        self.assertTrue(learn.select(pred,dict(status="eligible",cost=0.))["change"])
        with self.assertRaises(ValueError):
            learn.select(pred,dict(status="eligible",cost=float("nan")))

    def test_assessment_uses_no_sixth_item(self):
        tokens = [[4]+[0]*10+[3]]*5
        self.assertFalse(exp.audit.overflow_count(tokens))
        tokens.append(tokens[0])
        with patch.object(exp.collect.offer,"_inputs",return_value=(tokens,)), \
             patch.object(exp.features,"features",side_effect=AssertionError):
            self.assertIsNone(exp.inputs(None,dict(step=3)))

    def test_fallback_still_binds_the_single_same_price_pivot(self):
        q = dict(seed=42,**proposal())
        change = label(q)
        correct = dict(change["plan"],seed=42,band="band_bonus",original=json.dumps(change["original"]),
                       appliedChoice=json.dumps(change["changed"]))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path/"tok.json").write_text('{"N":4,"K":9}')
            stat = dict(out=str(path),mode="policy",games=4,N=4,K=9,errors=0,
                        gen=dict(fallback=1,picks=10,applied=8,changed=9,errors=0))
            def log(rows):
                (path/"engine.log").write_text("".join("ARK_BRANCH "+json.dumps(row)+"\n" for row in rows)
                                               +json.dumps(stat)+"\n")
            log([correct])
            self.assertEqual(check_launch(path,change),1)
            for invalid in ([],[correct,correct],[dict(correct,appliedChoice=correct["original"])]):
                log(invalid)
                with self.assertRaises(ValueError):
                    check_launch(path,change)

    def test_untouched_and_quarantined_openings_remain_in_denominator(self):
        forecasts = {1:dict(changes=dict(protected=True))}
        base = dict(rows=[dict(seed=i,win=True,hid=True,hcl=i!=1) for i in range(3)])
        buy = dict(sold=False,lastCoreSales=[],final=True,fielded=True,kept=True)
        alt = dict(win=True,hid=True,hcl=True,buy=buy,cores14=1,full14=False,steps=13,alive14=True)
        data = dict(rows=[dict(seed=1,effects={},changed=alt),dict(seed=2,fallback=["changed"])])
        value = exp.measures(forecasts,data,base,"protected")
        self.assertEqual((value["openings"],value["eligible"],value["hcl"],value["hclGain"]),(3,1,3,1))
        with self.assertRaises(ValueError):
            exp.measures({},data,base,"protected")

    def test_training_targets_do_not_rewrite_sale_as_a_loss(self):
        a = dict(win=True,hid=True,hcl=True,buy=dict(sold=False,lastCoreSales=[],final=True),cores14=3)
        b = dict(a,buy=dict(a["buy"],sold=True,lastCoreSales=[{}],final=False))
        self.assertEqual(exp.audit.effects(a,b),dict(hidden=0,main=0,entry=0,sold=1,last=1,end=-1,core14=0))


if __name__=="__main__":
    unittest.main()
