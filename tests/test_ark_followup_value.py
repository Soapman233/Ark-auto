"""Synthetic cases only. No launch of the joint simulator."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_followup_value as value
import ark_followup_validate as valid


def context():
    return dict(core=1,rnd=7,zone=2,room=3,gold=1.,life=22,deployed=False,elite=False,
                equipped=False,quote=1,overflow=False,pending=False,partner=True,opportunity=1,
                possibleMerge=False,alternative=6,gap=.8)


def net():
    def weights(delta):
        m = [[0.] * len(value.OUTPUTS) for _ in value.prior.vector(context())]
        m[0] = [delta,0.,0.,delta*2,0.,0.,0.]
        return m
    def head(d):
        return dict(weights=weights(d),folds=[weights(d) for _ in value.COHORTS])
    return dict(version=1,training=value.prior.TRAIN,plan=value.prior.TRIAL,offline=True,deployed=False,
                rule=deepcopy(value.RULE),outputs=list(value.OUTPUTS),rewards=list(value.REWARDS),
                arms=dict(once=head(.05),pivot=head(.1)))


class Selector(unittest.TestCase):
    def test_uses_predecision_only(self):
        s, m = context(),net()
        first = value.choose(m,s)
        self.assertEqual(first["arm"],"pivot")
        s.update(seed=17,outcome=False,followupUpgrade=True,cohort="yan",targets={"id":1})
        self.assertEqual(first,value.choose(m,s))

    def test_no_sale_and_unsafe(self):
        self.assertEqual(value.choose(net(),None)["reason"],"no-sale")
        for flag in (dict(overflow=True),dict(pending=True),dict(life=4),dict(possibleMerge=True)):
            self.assertEqual(value.choose(net(),dict(context(),**flag))["arm"],"observe")
        with self.assertRaises(ValueError):
            value.choose(net(),dict(context(),room=True))
        self.assertEqual(value.choose(net(),dict(context(),room=0))["arm"],"once")

    def test_veto_does_not_reward_a_lost_transfer(self):
        m = net()
        m["arms"]["pivot"]["weights"][0][5] = .20
        self.assertEqual(value.choose(m,context())["arm"],"once")
        m["arms"]["once"]["weights"][0][4] = -.30
        self.assertEqual(value.choose(m,context())["arm"],"observe")

    def test_reject_unknown_cohort_missing_votes_and_harm(self):
        m = net()
        m["arms"]["pivot"]["weights"][0][1] = -.001
        for w in m["arms"]["once"]["folds"][:2]:
            w[0][0] = -.01
        self.assertEqual(value.choose(m,context())["arm"],"observe")
        m["arms"]["pivot"]["folds"].pop()
        with self.assertRaises(ValueError):
            value.choose(m,context())

    def test_nonfinite_and_rule_tamper(self):
        for bad in (float("nan"),True,None):
            m = net()
            m["arms"]["once"]["weights"][0][1] = bad
            with self.assertRaises(ValueError):
                value.choose(m,context())
        m = net()
        m["rule"]["minVotes"] = 1
        with self.assertRaises(ValueError):
            value.choose(m,context())

    def test_label_uses_changes_and_missing_is_not_failure(self):
        def branch(clear):
            return dict(outcome=dict(win=True,hid=True,hcl=clear),
                        targets=dict(uidFieldedEnd=not clear,sameRoundFieldedUpgrades=int(clear),
                                     followupUpgrade=clear))
        r = dict(arms=dict(observe=branch(True),once=branch(False)),reference=dict(code=1))
        a = dict(blocked=1,failedOverrides=0,overflowSwitch=0,blockedPendingEnd=0)
        self.assertEqual(value.target("once",a,r),[-.5,0.,0.,-1.,-1.,1.,1.])
        r["arms"]["once"]["targets"]["followupUpgrade"] = None
        with self.assertRaises(ValueError):
            value.target("once",a,r)
        r["arms"]["observe"]["targets"]["followupUpgrade"] = None
        r["reference"] = None
        self.assertEqual(value.target("once",a,r)[5],0.)
        with self.assertRaises(ValueError):
            value.target("once",dict(a,overflowSwitch=1),r)


class Validation(unittest.TestCase):
    def test_quarantine_layout_only_and_reject_bad_counters(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/"tok.json").write_text('{"N":8,"K":12}',encoding="utf8")
            def check(fallback=1,applied=59,errors=0):
                gen = dict(picks=60,fallback=fallback,applied=applied,errors=0)
                status = dict(out=str(folder),mode="policy",games=4,gen=gen,N=8,K=12,errors=errors)
                (folder/"engine.log").write_text(json.dumps(status),encoding="utf8")
                return valid.layout_fallbacks(folder)
            self.assertEqual(check(),1)
            self.assertEqual(check(fallback=0,applied=60),0)
            for bad in (dict(fallback=True),dict(errors=1),dict(applied=1),dict(fallback=-1)):
                with self.assertRaises(ValueError):
                    check(**bad)

    def test_schedule_rejects_overlap(self):
        cfg = dict(validBlocks=list(range(10,15)),cohorts=list(value.COHORTS)*3,
                   start=121910000,size=16,blocks=15,reserved=[])
        groups = valid.schedule(cfg)
        self.assertEqual(len({x["seed"] for x in groups}),100)
        cfg["reserved"].append([groups[-1]["seed"],1])
        with self.assertRaises(ValueError):
            valid.schedule(cfg)

    def test_ignore_only_solver_ms(self):
        self.assertEqual(valid.game_states([dict(real={})]),[dict(real={})])
        a = [dict(real=dict(lc=[dict(ms=21,uid=7)],sw=[dict(ms=40)],ms=9))]
        b = deepcopy(a)
        b[0]["real"]["lc"][0]["ms"] = 1
        b[0]["real"]["sw"][0]["ms"] = 8
        self.assertEqual(valid.game_states(a),valid.game_states(b))
        self.assertEqual(a[0]["real"]["lc"][0]["ms"],21)
        b[0]["real"]["ms"] = 8
        self.assertNotEqual(valid.game_states(a),valid.game_states(b))
        b[0]["real"]["ms"] = 9
        b[0]["real"]["lc"][0]["uid"] = 8
        self.assertNotEqual(valid.game_states(a),valid.game_states(b))

    def test_paired_outcomes(self):
        def row(a,b):
            def out(w):
                return dict(win=True,hid=True,hcl=w)
            return dict(choice=dict(reason="once"),outcome=dict(observe=out(a),learned=out(b)))
        scores = valid.score([row(False,True)]*3+[row(True,True)])["scores"]
        self.assertEqual(scores["hcl"],dict(observe=1,learned=4,gained=3,lost=0,pairedTwoSided=.25))
        self.assertEqual(scores["win"]["pairedTwoSided"],1.)


if __name__=="__main__":
    unittest.main()
