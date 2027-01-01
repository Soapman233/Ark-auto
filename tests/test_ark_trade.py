"""No simulator, device, private dataset or native dependency."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_trade_trial as trial
import ark_trade_audit as audit
import ark_trade_value as value
import ark_trade_validate as valid
from ark_policy import Evidence


def case():
    state = dict(seed=7,step=30,expected=1,uid=20,code=41,zone=2,round=7,room=2,gold=1,resale=2,
                 field=dict(uid=20,id=41,index=2),
                 buy=[dict(slot=3,id=17,price=3,normals=2,elite=False,instant=True,
                           needsRoom=False,needsCash=True)])
    context = dict(core=1,rnd=7,zone=2,room=2,gold=1.,life=12,deployed=False,elite=False,equipped=False,
                   quote=2,pending=False,overflow=False,partner=True,opportunity=1,possibleMerge=True,
                   alternative=6,gap=.5)
    return state,context


def result(clear=True):
    return dict(outcome=dict(win=True,hid=True,hcl=clear),layoutFallbacks=0,
                targets=dict(sameRoundFieldedUpgrades=1))


def model():
    x = value.features(*case())["field"][1]
    def weights():
        # Field is the first action-specific feature.
        w = [[0.]*5 for _ in x]
        w[-11] = [.25,0.,0.,.5,0.]
        return w
    return dict(trainingOnly=True,offline=True,version=1,deployed=False,outputs=list(value.OUTPUTS),
                rewards=list(value.REWARDS),rule=dict(value.RULE),coef=weights(),
                folds=[weights() for _ in value.COHORTS],
                support={k:dict(positive=2) for k in ("field","merge","copy","first")})


class Trade(unittest.TestCase):
    def test_reject_wrong_source_duplicate_and_unaffordable(self):
        s,_ = case()
        self.assertEqual(set(trial.actions(s)),{"field","buy3"})
        with self.assertRaises(ValueError):
            trial.actions(dict(s,field=dict(s["field"],uid=21)))
        with self.assertRaises(ValueError):
            trial.actions(dict(s,buy=s["buy"]*2))
        with self.assertRaises(ValueError):
            trial.actions(dict(s,gold=0))
        self.assertEqual(trial.actions(None),{})

    def test_verified_intervention_only(self):
        with TemporaryDirectory() as folder:
            s,_ = case()
            target = trial.actions(s)["buy3"]
            log = [dict(seed=7,round=7,step=30,original=1,applied=1,action='{"kind":"sell","uid":20}'),
                   dict(seed=7,round=7,step=31,original=2,applied=4,action='{"kind":"buy","idx":3}')]
            def run():
                (Path(folder)/"engine.log").write_text("".join("ARK_TRADE "+json.dumps(x)+"\n" for x in log))
                return audit.edits(Path(folder),target,s)[1]
            self.assertEqual(run(),((31,2,4),))
            log[1]["original"] = 4
            self.assertEqual(run(),())
            for k,v in (("step",32),("round",True),("seed",8),("action",'{"kind":"buy","idx":4}')):
                saved,log[1][k] = log[1][k],v
                with self.assertRaises(ValueError):
                    run()
                log[1][k] = saved
            log.pop()
            with self.assertRaises(ValueError):
                run()

    def test_target_needs_actual_application(self):
        s,_ = case()
        cards = [[20,41,2]]
        pairs = {30:(dict(round=7,cards=cards,sold=1),dict(ok=True,sold=2,gold=3,cards=[])),
                 31:(dict(gold=3,offers=0,overflow=False),dict(ok=True))}
        book = {41:("x","sample",False)}
        target = trial.actions(s)["buy3"]
        purchase = dict(slot=4,step=31,spent=3,code=17,round=7)
        audit.receipt(target,s,pairs,purchase,book)
        for k,v in (("slot",3),("code",41),("spent",2),("step",32),("round",8)):
            with self.assertRaises(ValueError):
                audit.receipt(target,s,pairs,dict(purchase,**{k:v}),book)
        with self.assertRaises(ValueError):
            audit.receipt(trial.actions(s)["field"],s,pairs,None,book)
        pairs[30][1].update(cards=[[20,41,1]],sold=1)
        audit.receipt(trial.actions(s)["field"],s,pairs,None,book)

    def test_opening_weights_and_quarantine(self):
        s,c = case()
        row = dict(state=s,context=c,seed=7,cohort="standard",observe=result(),
                   arms={k:dict(result(False),choice=a) for k,a in trial.actions(s).items()})
        data = value.samples(row)
        self.assertEqual([r[-1] for r in data],[.5,.5])
        self.assertEqual([r[-2][0] for r in data],[-.5,-.5])
        row["arms"]["field"]["layoutFallbacks"] = 1
        self.assertEqual(value.samples(row),[])
        del row["arms"]["field"]
        with self.assertRaises(ValueError):
            value.samples(row)

    def test_predecision_features_only(self):
        s,c = case()
        a = value.features(s,c)
        self.assertEqual(a,value.features(dict(s,seed=100,uidAtEnd=True,purchase={},outcome=False),c))
        self.assertEqual(len(a["field"][1]),len(a["buy3"][1]))
        with self.assertRaises(ValueError):
            value.features(s,dict(c,room=0))
        with self.assertRaises(ValueError):
            value.features(dict(s,buy=[dict(s["buy"][0],instant=1)]),c)

    def test_roles_separate_same_price_and_copy_count(self):
        s,c = case()
        s["buy"].append(dict(s["buy"][0],id=31,slot=2))
        x = value.features(s,c)
        self.assertEqual(x["buy2"],x["buy3"])
        stats = {"maxHp":2000,"def":300,"res":0,"atk":310,"blockCnt":2}
        card = dict(profession="TANK",position="MELEE",dmgType="phys",canHitFly=False,stats=stats)
        unknown = value.role_vector(dict(profession=None))
        book = {"17":value.role_vector(card),"31":value.role_vector(dict(card,profession="PIONEER")),
                "41":unknown}
        self.assertEqual(len(unknown),17)
        self.assertNotEqual(unknown,book["17"])
        y = value.features(s,c,book)
        self.assertNotEqual(y["buy2"],y["buy3"])
        self.assertEqual(y["field"][1][-17:],unknown)
        with self.assertRaises(ValueError):
            value.features(s,c,{})
        with self.assertRaises(ValueError):
            value.role_vector(dict(card,stats=dict(stats,atk=float("nan"))))

    def test_raw_winner_needs_support_consensus_and_deployment_budget(self):
        s,c = case()
        self.assertEqual(value.rank(model(),s,c)["guarded"],"field")
        m = model()
        m["support"]["field"]["positive"] = 1
        r = value.rank(m,s,c)
        self.assertEqual((r["raw"],r["merge"],r["guarded"]),("field","buy3","observe"))
        m = model()
        m["coef"][-11][4] = -.2
        self.assertEqual(value.rank(m,s,c)["guarded"],"observe")
        m = model()
        for w in m["folds"][:2]:
            w[-11][0] = -.1
        self.assertEqual(value.rank(m,s,c)["guarded"],"observe")
        m = model()
        m["coef"][0][3] = float("nan")
        with self.assertRaises(ValueError):
            value.rank(m,s,c)

    def test_simulation_score_cannot_clear_last_core(self):
        m = model()
        s,c = case()
        opts = dict(own=True,remaining=20.,reserve=12.,unresolved=False,
                    source=Evidence(.98,3.,True,True),target=Evidence(.98,2.))
        def choose(**kw):
            return value.review(m,s,c,**dict(opts,**kw))["decision"]
        self.assertEqual(choose(),"review-field")
        for change,action in ((dict(own=False),"stop"),(dict(remaining=12),"ready"),
                              (dict(remaining=17),"ready"),(dict(unresolved=None),"stop"),
                              (dict(source=Evidence(.93,1.,True,True)),"recheck"),
                              (dict(source=Evidence(.98,1.,False,True)),"recheck"),
                              (dict(target=None),"recheck")):
            self.assertEqual(choose(**change),action)
        s["field"] = None
        self.assertEqual(choose(),"recheck")
        self.assertEqual(choose(source=Evidence(.99,1.,True,False)),"recheck")

    def test_one_result_per_opening(self):
        row = dict(choices=dict(observe="observe",raw="field",merge="observe",guarded="observe"),
                   observe=result(),arms=dict(field=dict(result(False),changed=True)))
        rows = valid.policy_rows([row])
        self.assertEqual(rows["raw"]["scores"]["hcl"]["lost"],1)
        self.assertEqual(rows["guarded"]["scores"]["hcl"]["lost"],0)
        self.assertEqual(rows["raw"]["counts"]["changed"],1)


if __name__=="__main__":
    unittest.main()
