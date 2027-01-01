"""Synthetic tests without a client, device, engine, weight file or NumPy."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_life_review as risk
import ark_life_rank as rank
import ark_life_roster as roster
from ark_life_review import dev, fit, policy
from ark_life_labels import survival


def data():
    base = dict(index=0,kind="end",price=0,slot=None,code=None,tier=0,normal=0,
                elite=False,merge=False,medic=False)
    card = dict(base,index=4,kind="buy",price=3,slot=1,code=123,tier=3)
    return dict(seed=123,cohort="yan",round=9,life=4,gold=12,level=4,room=2,free=1,
                capacity=8,units=8,healers=0,upgrade=10,step=33,count=10,expected=1,
                choices=[base,dict(base,index=2,kind="level",price=10),card,
                         dict(card,index=6,slot=0,code=77,tier=4,price=4,medic=True)])


def model(winner="buy"):
    def head(kind):
        w = [[0.]*len(policy.TARGETS) for _ in policy.FEATURES]
        if kind==winner:
            w[0][0] = .05
        return dict(support=32,saves=4,weights=w,folds=[deepcopy(w) for _ in range(5)])
    return dict(version=policy.VERSION,features=list(policy.FEATURES),targets=list(policy.TARGETS),
                rule=policy.RULE,offline=True,heads={k:head(k) for k in policy.KINDS})


def quote():
    opts = dict(command="c",game=2,device="pc",mode="mode_multi_abyss",stage="test",rnd=10,
                gold=10,level=4,expected=[None,("chess","x",3)])
    sample = dict(version=1,source="Screen.ReadPreparation",commandId="c",game=2,device="pc",
                  modeId=opts["mode"],stageId=opts["stage"],round=10,funds=10,level=4,seconds=51,
                  readAgeMs=132.,roundScore=.98,fundsScore=.99,secondsScore=.96,
                  slots=[dict(slot=0,sold=True,source="Screen.ShopSold",score=.99),
                         dict(slot=1,sold=False,kind="chess",id="x",price=3,
                              source="Shop.Face",score=.97,priceScore=.95)])
    return dict(commandId="c",round=10,decision="prep",prepEvidence=sample),opts


class LifeTests(unittest.TestCase):
    def test_train_only_cross_cohort_ranking(self):
        q = data()
        logits = [0.]*q["count"]
        logits[4] = 1.
        m = model()
        m["folds"] = ["a","b","c","d","yan"]
        head = m["heads"]["buy"]
        for weights in [head["weights"],*head["folds"]]:
            weights[policy.FEATURES.index("tier")][0] = -1.
        head["folds"][-1][policy.FEATURES.index("tier")][0] = 1.
        models = dict(base=m,roster=m)
        picks = rank.rank(q,models,{4:[],6:[]},logits)
        self.assertEqual(picks,dict(originalLogit=4,tier=6,base=6,roster=6))
        a = dict(win=True,hid=True,hcl=False,r14=True,nextSeat=True,
                 coreSales=[],offeredSales=[123],fielded=[77])
        row = dict(q=q,original=a,alternatives=[a,a,a,dict(a,hcl=True)])
        result = rank.compare(row,picks)
        s = rank.summary([result])
        self.assertEqual((s["variable"],s["possible"],s["roster"]["saves"]),(1,1,1))
        self.assertEqual((s["originalLogit"]["sold"],s["base"]["field"]),(1,1))
        with self.assertRaises(ValueError):
            rank.summary([result,result])
        with self.assertRaises(ValueError):
            rank.compare(row,dict(picks,base=2))
        with self.assertRaises(ValueError):
            rank.rank(dict(q,cohort="other"),models,{4:[],6:[]},logits)

    def test_no_future_inputs(self):
        a = data()
        b = dict(a,step=900,seed=300,team="new",cohort="new",outcome=False,fingerprint="changed")
        self.assertEqual(policy.observation(a),policy.observation(b))
        o = policy.observation(a)
        self.assertEqual(len(policy.features(o,o["choices"][0])),len(policy.FEATURES))
        self.assertEqual(dev.fixed(o),dict(refresh=None,end=0,level=2,highest=6,stabilize=6))

    def test_target_binding(self):
        q = data()
        level,buy = q["choices"][1:3]
        self.assertEqual(dev.point.receipt(q,level)["changed"],dict(kind="level"))
        self.assertEqual(dev.point.receipt(q,buy)["changed"],dict(kind="buy",idx=1))
        with self.assertRaises(ValueError):
            dev.point.receipt(q,dict(buy,slot=5))
        q["choices"][2]["slot"] = 0
        with self.assertRaises(ValueError):
            policy.validate(q)

    def test_same_opening_contributes_one_per_head(self):
        a = dict(win=True,hid=True,hcl=False,r14=False,nextSeat=False,steps=6,coreSales=[],
                 offeredSales=[],fielded=[])
        b = dict(a,nextSeat=True,hcl=True,offeredSales=[123])
        r = dict(q=data(),original=a,alternatives=[a,a,b,a])
        rows = fit.records([r])
        self.assertEqual([item["weight"] for item in rows["buy"]],[.5,.5])
        self.assertEqual(rows["buy"][0]["y"],[1,0,0,0,1,0,0,1,0,0])
        with self.assertRaises(ValueError):
            fit.records([r,r])
        with self.assertRaises(ValueError):
            fit.records([dict(r,alternatives=[a])])

    def test_censored_life_is_not_healthy(self):
        lp = [[i+1,4] for i in range(9)]
        self.assertEqual(survival(lp,9),dict(nextSeat=False,r14=False,nextLife=None,r14Life=None))
        lp.append([10,2])
        self.assertEqual(survival(lp,9)["nextLife"],2)
        hidden = lp+[[r,1] for r in range(11,15)]+[[15,0]]
        self.assertTrue(survival(hidden,9)["r14"])
        self.assertEqual(survival(hidden,9)["r14Life"],1)
        with self.assertRaises(ValueError):
            survival(lp[:8],9)

    def test_context_separates_equal_cost_operators(self):
        q = data()
        other = dict(q["choices"][2],slot=0,index=6,code=91)
        q["choices"][3] = other
        card = dict(profession="TANK",baseId="A",position="MELEE",bonds=["x","y"],canHitFly=False,
                    stats=dict(maxHp=3000,atk=400,res=10,blockCnt=3,bat=1.2,**{"def":200}))
        field = [dict(card,profession="MEDIC",baseId="B",bonds=["x"])]
        a = roster.traits(card,field,[],4)
        b = roster.traits(dict(card,bonds=["z"]),field,[],4)
        self.assertEqual(len(a),len(roster.ADDITIONAL))
        self.assertEqual(roster.ambiguity(q,{4:a,6:b}),(1,0))
        self.assertEqual(roster.ambiguity(q,{4:a,6:a}),(1,1))
        self.assertFalse(any(roster.traits(dict(isDiy=True),[],[],4)))

    def test_unknown_custom_card_never_becomes_a_purchase(self):
        o = policy.observation(data())
        for i,c in enumerate(o["choices"]):
            if c["kind"]=="buy":
                c["code"] = 249+i
        self.assertIsNone(policy.choose(model(),o)["index"])

    def test_vetoes(self):
        o = policy.observation(data())
        self.assertEqual(policy.choose(model(),o)["index"],4)
        self.assertEqual(policy.choose(model("end"),o)["scores"][0]["veto"],"critical-budget")
        self.assertEqual(policy.choose(model("end"),dict(o,life=6))["kind"],"end")
        self.assertIsNone(policy.choose(model(),dict(o,room=0))["index"])
        for goal,effect in (("next",-.2),("r14",-.2),("main",-.1),("hidden",-.1),("coreSale",.3)):
            m = model()
            m["heads"]["buy"]["weights"][0][policy.TARGETS.index(goal)] = effect
            self.assertIsNone(policy.choose(m,o)["index"])
        m = model()
        m["heads"]["buy"]["folds"][1][0][0] = 0
        m["heads"]["buy"]["folds"][3][0][0] = 0
        self.assertIsNone(policy.choose(m,o)["index"])

    def test_risk_cases(self):
        o = policy.observation(data())
        cases = risk.tests(o)
        for kind in ("buy","level","end"):
            test = dict(o,life=8)
            values = {k:policy.advise(model(kind),test,**v) for k,v in risk.tests(test).items()}
            self.assertEqual(values["clear"]["decision"],"review")
            self.assertTrue(all(values[k]["decision"]!="review" for k in risk.FAULTS))
            self.assertGreater(values["light"]["cost"],values["clear"]["cost"])
            self.assertEqual(values["tight"]["reason"],"execution-cost")
        self.assertEqual(policy.advise(model(),o,**dict(cases["clear"],evidence={}))["decision"],"recheck")

    def test_bound_native_proof(self):
        row,opts = quote()
        self.assertEqual(risk.frame(row,**opts),dict(confidence=.95,seconds=51,age=.132))
        for field,bad in (("secondsScore",None),("readAgeMs",1000),("seconds",False),
                          ("game",True),("commandId","before"),("source","inferred")):
            wrong = deepcopy(row)
            wrong["prepEvidence"][field] = bad
            self.assertIsNone(risk.frame(wrong,**opts))
        for field,bad in (("id","other"),("priceScore",.9),("sold",None),("slot",0),("score",float("nan"))):
            wrong = deepcopy(row)
            wrong["prepEvidence"]["slots"][1][field] = bad
            self.assertIsNone(risk.frame(wrong,**opts))
        self.assertIsNone(risk.frame(row,**dict(opts,expected=[None])))

    def test_full_denominator(self):
        q = data()
        a = dict(win=True,hid=True,hcl=False,r14=True,nextSeat=True,steps=3,sales=1,
                 coreSales=[],offeredSales=[],cores14=1)
        row = dict(q=q,original=a,alternatives=[a,a,dict(a,hcl=True),a])
        predictions = [dict(seed=q["seed"],picks={"learned":4})]
        base = {k:a for k in (123,222,333)}
        result = dev.score([row],predictions,base,"learned")
        self.assertEqual((result["n"],result["changed"],result["hcl"]["gains"]),(3,1,1))
        with self.assertRaises(ValueError):
            dev.result(row,10)


if __name__=="__main__":
    unittest.main()
