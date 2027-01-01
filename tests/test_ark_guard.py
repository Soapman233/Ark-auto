"""Synthetic checks only. No external resources, compiler, NumPy or hardware."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import ark_guard_dev as dev
import ark_guard_rounds as ledger
import ark_guard_review as review
import ark_guard_integrity as integrity
import ark_guard_end as ending
from ark_guard_dev import data,fit,value
from ark_guard_data import check,point


def observation():
    c = dict(kind="buy",code=55,index=3,tier=4,slot=2,price=3,medic=False,
             normal=0,merge=False,elite=False)
    return dict(seed=1,cohort="A",round=8,life=12,gold=6,healers=0,level=4,
                free=1,room=1,units=8,capacity=8,core=False,offers=4,
                held=[dict(base=235,code=235,zone=1)],choices=[c])


def learned(arm="deploy"):
    heads = {}
    for k in value.ARMS[1:]:
        w = [[0.0]*len(value.TARGETS) for _ in value.FEATURES]
        if k==arm:
            w[0][0] = .08
        heads[k] = dict(w=w,saves=4,folds=[deepcopy(w) for _ in range(5)])
    return dict(offline=True,version=value.VERSION,rule=value.RULE,heads=heads,
                features=list(value.FEATURES),targets=list(value.TARGETS))


def outcome(**kw):
    r = dict(win=True,hid=True,hcl=False,nextSeat=True,r14=True,cores14=2,lateSales=[],
             totalSteps=14,heldSales=0)
    r.update(kw)
    return r


class GuardTest(unittest.TestCase):
    def test_single_copy_followed_across_zones(self):
        families = [(235,236),(247,248)]
        self.assertEqual(point.singles([(236,2)],families),[dict(base=235,code=236,zone=2)])
        for units in ([(235,1),(236,3)],[(235,1),(235,2)],[(247,3)]):
            self.assertEqual(point.singles(units,families),[])

    def test_purchase_priority_and_duplicates(self):
        card, = observation()["choices"]
        high = dict(card,index=2,slot=3,tier=5)
        self.assertEqual(point.target([card,high],[0,0,.5,.8]),high)
        self.assertEqual(point.target([card,dict(high,tier=4)],[0,0,.5,.8]),card)
        for bad in (dict(normal=1),dict(merge=True),dict(elite=True),dict(code=249)):
            self.assertIsNone(point.target([dict(high,**bad)],[0,0,.5,.8]))

    def test_field_beats_bench_but_never_benches_equipment_medic_or_core(self):
        c, = observation()["choices"]
        ti = [(),(1,55),(1,24)]
        tf = [[0]*32 for _ in ti]
        tf[2][1] = .5
        evidence = (ti,tf,[6,7],[(1,-1),(2,-1)],[55,24],[.1,.9],None,None)
        ti[1] += (0,)*9+(2,)
        ti[2] += (0,)*9+(1,)
        self.assertEqual(check.move(evidence,c,{}),0)
        evidence[2][0] = 2
        self.assertEqual(check.move(evidence,c,{}),1)
        self.assertIsNone(check.move(evidence,c,{24}))
        for k in (0,4,5,10,17,18):
            tf[2][k] = 1.
            self.assertIsNone(check.move(evidence,c,{}))
            tf[2][k] = 0.
        tf[2][1] = 4/6
        self.assertIsNone(check.move(evidence,c,{}))

    def test_correct_uid_after_deployment(self):
        before = dict(act=json.dumps(dict(kind="field",uid=1)),gold=1,sold=3,cards=[[1,5,2]])
        after = dict(ok=True,gold=1,sold=3,cards=[[1,5,1]])
        check.verify_move(before,after,"field",5,1)
        for kw in (dict(ok=False),dict(gold=2),dict(sold=4),dict(cards=[[2,5,1]])):
            with self.assertRaises(ValueError):
                check.verify_move(before,dict(after,**kw),"field",5,1)

    def test_confirm_cleanup_acquisition(self):
        pre = {1:(3,1),2:(3,3),3:(5,2),4:(7,2)}
        after = {4:(7,2),7:(4,1)}
        states = dict(pre=pre,layout=pre,cleanup=after,end=after)
        a = dict(seed=9,step=4,round=8,overflow=True,sold=0,gold=0,room=0,offers=0)
        b = dict(a,overflow=False,sold=1,gold=1,room=1,offers=2)
        reps = dict(layout=a,cleanup=b,end=b)
        book = {4:(3,4)}
        self.assertEqual(ledger.cleanup_added(states,reps,book,5,{5}),{7:4})
        for st,events,seq,grants in ((states,reps,4,{5}),(states,reps,5,set()),
                (dict(states,end={}),reps,5,{5}),(states,dict(reps,end=a),5,{5}),
                (dict(states,layout={1:(3,1),2:(9,3),3:(5,2),4:(7,2)}),reps,5,{5})):
            with self.assertRaises(ValueError):
                ledger.cleanup_added(st,events,book,seq,grants)

    def test_other_cores_do_not_hide_a_loss(self):
        book = {235:(235,236),236:(235,236),247:(247,248)}
        a = dict(cards=[[1,235,2],[2,247,1]])
        b = dict(cards=[[2,247,1]])
        self.assertEqual(integrity.lost(a,b,book),[235])
        b["cards"].append([3,236,1])
        self.assertEqual(integrity.lost(a,b,book),[])

    def test_beacon_is_not_a_safe_substitute_for_a_sale(self):
        units = [(0,0),(1,235)+(0,)*9+(2,),(4,91)]
        obs = (units,None,[8],[(1,2)],None,None,[91],None)
        book = {235:(235,236)}
        self.assertTrue(integrity.blocked_item(obs,0,book))
        units.append((1,236)+(0,)*9+(1,))
        self.assertFalse(integrity.blocked_item(obs,0,book))
        obs[3][0] = (2,1)
        with self.assertRaises(ValueError):
            integrity.blocked_item(obs,0,book)

    def test_pre_end_warning_includes_field_units(self):
        book = {5:(5,6),6:(5,6)}
        row = dict(point="before",ok=True,act=json.dumps(dict(kind="end")),room=0,
                   overflow=True,cards=[[2,6,1],[4,8,3]])
        self.assertEqual(ending.classify(row,book),[dict(uid=2,code=6,base=5,zone=1)])
        self.assertEqual(ending.classify(dict(row,room=1),book),[])
        self.assertEqual(ending.classify(dict(row,cards=row["cards"]+[[7,5,2]]),book),[])
        with self.assertRaises(ValueError):
            ending.classify(dict(row,overflow=False),book)
        with self.assertRaises(ValueError):
            ending.classify(dict(row,point="after"),book)

    def test_no_post_action_or_seed_input(self):
        q = observation()
        self.assertEqual(value.features(q),value.features(dict(q,seed=42,cohort="B",hcl=True,
                         boardAfter=4,steps=7,logits=[.9],sales=3)))
        for bad in (dict(room=0),dict(held=[]),dict(gold=1),dict(held=q["held"]*2)):
            with self.assertRaises(ValueError):
                value.features(dict(q,**bad))

    def test_sales_are_different_from_survival(self):
        a = outcome()
        b = outcome(hcl=True,r14=False,cores14=None,heldSales=1,lateSales=[{}])
        self.assertEqual(fit.effects(a,b),[1,0,0,0,0,-1,1,1,-2,0])

    def test_value_without_support_and_high_risk(self):
        q = observation()
        self.assertEqual(value.choose(learned(),q)["plan"],"deploy")
        for key in ("lostCore","extraSale"):
            m = learned()
            m["heads"]["deploy"]["w"][0][value.TARGETS.index(key)] = .08
            self.assertEqual(value.choose(m,q)["plan"],"refresh")
        m = learned()
        m["heads"]["deploy"]["saves"] = 1
        self.assertEqual(value.choose(m,q)["plan"],"refresh")
        m = learned()
        for w in m["heads"]["deploy"]["folds"][:2]:
            w[0][0] = 0.
        self.assertEqual(value.choose(m,q)["plan"],"refresh")

    def test_ownership_conflict_and_budget(self):
        pred = value.choose(learned(),observation())
        opts = dict(own=True,same=True,settled=True,pendingSale=False,seconds=15,
                    reserve=6,age=.2,evidence=value.Evidence(.99,2,True))
        self.assertEqual(value.review(pred,**opts),"review")
        for bad in (dict(seconds=None),dict(own=False),dict(pendingSale=None),dict(same=False),
                    dict(age=1),dict(seconds=8),dict(evidence=value.Evidence(.99,2,True,conflict=True)),
                    dict(evidence=value.Evidence(.94,1,True))):
            self.assertNotEqual(value.review(pred,**dict(opts,**bad)),"review")

    def test_openings_counted_once(self):
        original = outcome()
        r = dict(q=observation(),outcomes={"refresh":original,"safe-refresh":original,
                 "deploy":outcome(hcl=True)},protection={"safe-refresh":{"changed":False}})
        base = {1:original,2:outcome(hcl=True)}
        self.assertEqual(dev.compare(base,[r],{1:"deploy"})["hcl"]["candidate"],2)
        self.assertEqual(dev.compare(base,[r],{1:"safe-refresh"})["applied"],0)
        with self.assertRaises(ValueError):
            dev.compare(base,[r,r],{1:"deploy"})

    def test_live_evidence_rejects_contradictions_and_inferred_prices(self):
        metadata = dict(command="q",game=0,device="pc",mode="mode_multi_abyss",
                        stage="x",rnd=8,gold=6,level=4,expected=[("chess","name",3)])
        slot = dict(slot=0,kind="chess",id="name",price=3,sold=False,source="Shop.Face",
                    score=.98,priceSource="Screen.ShopCardPrice",priceScore=.99)
        sample = dict(version=1,source="Screen.ReadPreparation",game=0,device="pc",commandId="q",
                      round=8,stageId="x",modeId="mode_multi_abyss",funds=6,level=4,slots=[slot],
                      seconds=30,readAgeMs=150.,roundScore=.99,fundsScore=.97,secondsScore=.96)
        row = dict(decision="prep",round=8,commandId="q",prepEvidence=sample)
        opts = dict(own=True,settled=True,pendingSale=False,same=True,reserve=6,duration=2,identity=True)
        pick = value.choose(learned(),observation())
        self.assertEqual(review.inspect(pick,row,metadata,**opts),"review")
        for changed in (dict(identityConflict="positionKind"),dict(priceSource="Reader.fixed_shop_price"),
                        dict(priceScore=None),dict(score=.94),dict(id="wrong")):
            sample["slots"] = [dict(slot,**changed)]
            self.assertEqual(review.inspect(pick,row,metadata,**opts),"recheck")
        sample["slots"] = [slot]
        self.assertEqual(review.inspect(pick,row,metadata,**dict(opts,pendingSale=True)),"hold")

    def test_every_arm_refuses_faults(self):
        for arm in value.ARMS[1:]:
            pick = value.choose(learned(arm),observation())
            cases = review.scenarios(pick)
            self.assertEqual(value.review(pick,**cases["clear"]),"review")
            for fault in review.FAULTS:
                self.assertNotEqual(value.review(pick,**cases[fault]),"review",fault)


if __name__=="__main__":
    unittest.main()
