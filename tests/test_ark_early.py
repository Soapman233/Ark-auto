"""Data-free checks. Never load a model or launch a simulator or client."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_early_dev as dev
import ark_early_review as review
import ark_early_rule as rule
from ark_early_dev import early, fit, labels, point, policy


def opening():
    a = dict(slot=4,price=3,owned=0,index=5,code=7,merge=False,name="A")
    b = dict(a,slot=1,index=2,owned=1,code=9,name="B")
    return dict(seed=8,round=10,count=9,step=66,expected=1,alternative=2,visible=5,end=0,
                room=2,gold=5,level=4,free=0,distinct=1,life=12,pending=False,offers=[a,b])


def model(best="end",gain=2,n=100):
    def one(arm):
        stats = {key:[0,n] for key in policy.TARGETS}
        stats["gain"] = [gain*5 if arm==best else 0,n*5]
        return [{"all":stats} for _ in range(6)]
    return dict(heads={a:one(a) for a in policy.ARMS},version=policy.VERSION,offline=True,rule=policy.RULE)


def terminal(clear=True):
    return dict(win=True,hid=True,hcl=clear,lastSale=False,pressure=False,steps=5,fieldNow=False,
                field=False,sales=0,blocks=0,cores=1)


class EarlyChoices(unittest.TestCase):
    def test_same_round_legal_candidates(self):
        q = opening()
        self.assertEqual(point.shelf(q["offers"]),5)
        self.assertEqual(early.options(q),[0,2,5])
        self.assertEqual(early.options(dict(q,visible=2)),[0,2])
        self.assertEqual(point.label(q,5)["changed"],dict(kind="buy",idx=4))
        self.assertEqual(point.label(q,0)["actions"],[3,0])
        for v in (True,1,3,12):
            with self.assertRaises(ValueError):
                point.label(q,v)
        with self.assertRaises(ValueError):
            point.label(dict(q,round=12),2)
        with self.assertRaises(ValueError):
            point.shelf([q["offers"][0]]*2)

    def test_no_seed_or_outcome_inputs(self):
        q = opening()
        obs = policy.observation(q)
        self.assertEqual(obs,policy.observation(dict(q,seed=300,cohort="x",block=8,
                                                     result="loss",fingerprint="new",step=300)))
        self.assertEqual(obs["code"],9)
        for bad in (dict(obs,room=0),dict(obs,price=8),dict(obs,code=True),dict(obs,round=9)):
            with self.assertRaises(ValueError):
                policy.groups(bad)

    def test_never_double_count_changed_targets(self):
        q = opening()
        r = dict(seed=8,baseline=terminal(False),alternative=terminal())
        rows = [dict(r,index=i) for i in (0,2)]
        result, = early.combine([dict(q,visible=2)],rows)
        self.assertEqual(result["buy"],result["visible"])
        for bad in (rows,rows+[dict(r,index=2)]):
            with self.assertRaises(ValueError):
                early.combine([q],bad)

    def test_gain_loss_and_unreached(self):
        d = fit.contrasts(terminal(False),dict(terminal(),lastSale=None))
        self.assertEqual((d["gain"],d["loss"],d["lastSale"]),(1,0,None))
        self.assertEqual(fit.contrasts(terminal(),terminal(False))["loss"],1)
        with self.assertRaises(ValueError):
            fit.contrasts(terminal(),dict(terminal(),hcl=1))
        frame = dict(steps=2,sales=0,capped=False,aborted=False,fielded=False,cores=0)
        result = labels.frame_counts(11,{11:frame},11)
        self.assertIsNone(result["field"])
        self.assertIsNone(result["cores"])
        with self.assertRaises(ValueError):
            labels.frame_counts(11,{11:frame},14)

    def test_full_training_and_one_roster_exclusions(self):
        obs = policy.observation(opening())
        results = {a:terminal(a=="end") for a in ("refresh",*policy.ARMS)}
        data = [dict(seed=i,team=t,obs=obs,results=results)
                for i,t in enumerate(fit.branch.ref.COHORTS)]
        trained = fit.fit(data)
        self.assertEqual(policy.choose(trained,obs)["arm"],"end")
        self.assertEqual([h["all"]["gain"] for h in trained["heads"]["end"]],[[5,5]]+[[4,4]]*5)
        with self.assertRaises(ValueError):
            fit.fit(data[:4])
        with self.assertRaises(ValueError):
            fit.fit(data+data)

    def test_pressure_and_last_sale_override_gain(self):
        obs = policy.observation(opening())
        for field in ("lastSale","pressure"):
            m = model("buy")
            m["heads"]["buy"][0]["all"][field] = [25,100]
            self.assertEqual(policy.choose(m,obs)["arm"],"refresh")
        self.assertEqual(policy.choose(model(),dict(obs,pending=True))["arm"],"refresh")

    def test_risk_reduces_actual_positive_advice(self):
        obs = policy.observation(opening())
        # At a 1% paired benefit the two execution costs together outweigh the gain.
        m = model(gain=1)
        results = {k:policy.advise(m,obs,**v) for k,v in review.cases(obs).items()}
        self.assertEqual(results["clear"]["decision"],"review")
        self.assertEqual(results["both"]["reason"],"execution-cost")
        self.assertTrue(all(results[k]["decision"]!="review" for k in review.FAULTS))
        self.assertEqual(results["uncertain"]["reason"],"execution-cost")
        high = policy.advise(model(),obs,**review.cases(obs)["uncertain"])
        self.assertGreater(high["cost"],results["clear"]["cost"])

    def test_buy_is_not_permission_to_sell(self):
        obs = policy.observation(opening())
        opts = review.cases(obs)["clear"]
        m = model("retain")
        self.assertEqual(policy.advise(m,obs,**opts)["arm"],"retain")
        self.assertEqual(policy.advise(m,obs,**dict(opts,protected=False))["decision"],"hold")
        ev = policy.Evidence(.99,1.,True,False)
        self.assertIsNone(policy.sale_veto(ev,slack=2,protected_family=False))
        for invalid in (True,None):
            self.assertIsNotNone(policy.sale_veto(ev,slack=2,protected_family=invalid))
            other = policy.Evidence(.99,1.,True,invalid)
            self.assertEqual(policy.sale_veto(other,slack=2,protected_family=False),"unsafe-sale")
        self.assertEqual(policy.sale_veto(ev,slack=1,protected_family=False),"deadline")

    def test_paired_denominator_includes_unchanged_openings(self):
        c = dict(seed=1,selected="end",arms=dict(refresh=terminal(False),end=terminal()))
        controls = {i:{k:terminal(i!=1)[k] for k in ("win","hid","hcl")} for i in range(6)}
        d = dev.score([c],controls,"learned")
        self.assertEqual((d["n"],d["eligible"],d["changed"],d["hcl"]["gains"]),(6,1,1,1))
        with self.assertRaises(ValueError):
            dev.score([c,c],controls,"learned")

    def test_superiority_requires_interval_and_progress(self):
        rows = []
        for i,t in enumerate(fit.branch.ref.COHORTS):
            a = dict(terminal(i!=0),count=1)
            rows.append(dict(seed=i,cohort=t,eligible=True,changed=True,
                             original=a,candidate=dict(a,hcl=True),arm="end"))
        with patch.object(rule.duel,"PER_TEAM",1):
            d = rule.score.summarize(rows)
            self.assertFalse(d["superiority"])
            self.assertLess(d["paired"]["hcl"]["lower95"],0)
            with self.assertRaises(ValueError):
                rule.score.summarize(rows[:-1])
        rows[0]["arm"] = "refresh"
        comparison = rule.rule_rows(rows,{0:rows[0]["original"]})
        self.assertEqual(sum(r["changed"] for r in comparison),1)
        self.assertFalse(comparison[0]["original"]["hcl"])


if __name__=="__main__":
    unittest.main()
