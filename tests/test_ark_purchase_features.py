"""Synthetic cards only. No local engine installation or training data needed."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ark_branch_audit import _view
import ark_standard_purchase as standard
from ark_purchase_features import FIELDS, UNKNOWN, feature


def piece(card, uid):
    return dict(id=card, uid=uid, kind="chess")


def record(name, base, tags, *, golden=False, diy=False, need=3):
    return dict(name=name, baseId=base, bonds=tags, upgradeNum=need, goldenId=None if golden else base+"+",
                isGolden=golden, isDiy=diy, visible=not golden and not diy, isHidden=False)


class PurchaseTests(unittest.TestCase):
    def setUp(self):
        self.styles = dict(test=dict(status="rules", main="north", core=["A","C"], flex=["B"]))
        mode = "mode_multi_abyss"
        self.raw = dict(
            config=dict(version=dict(id="act3autochess@V3_1_1"), modes={mode:dict(inactiveBondIds=[])},
                        economy=dict(mergeCount=3, mergeCountOverrides={})),
            chess={"a":record("A","a",["north","craft"]), "a+":record("A","a",["north","craft"],golden=True),
                   "b":record("B","b",["west"]), "c":record("C","c",["north"]),
                   "diy":record("custom","diy",[],diy=True)},
            bonds={"north":dict(isCore=True,activeCount=3),"west":dict(isCore=True,activeCount=3),
                   "craft":dict(isCore=False,activeCount=2)})
        shop = dict(rewardPhase=False, rewardOffer=None, refreshPrice=1, upgradePrice=4,
                    slots=[dict(id=k, kind="chess", price=2, sold=False) for k in ("a","b")])
        self.me = dict(funds=5, deployCap=2, deployCount=1, board=[piece("c",1)], temp=[None]*5,
                       hand=[piece("b",2)]+[None]*9, shop=shop,
                       bonds=[dict(bondId="north",active=False,count=2),
                              dict(bondId="craft",active=True,count=2),dict(bondId="west",active=False,count=1)])
        self.state = dict(config=dict(modeId=mode), match=dict(round=3, disabledBonds=["craft"]), self=self.me)
        self.e = dict(round=3, name="A", proposal="buy", action=dict(kind="buy",idx=0),
                      original=dict(kind="buy",idx=1),fixture=dict(state=self.state))

    def calc(self,e=None):
        return feature("test",self.e if e is None else e,styles=self.styles,catalog={"raw":self.raw})

    def standard_case(self):
        self.raw["config"]["modes"]["mode_multi_funny"]=dict(inactiveBondIds=[])
        self.raw["bonds"]["lethaniaShip"]=dict(isCore=True,activeCount=3)
        self.styles["leithanien"]=dict(self.styles["test"],main="lethaniaShip",
                                      commander="band_jesica",support=["craft"])
        self.me.update(bandId="band_jesica",lp=18,playerId="ai_0")
        self.state["config"]=dict(standard.CONFIG)
        self.state["match"].update(round=14,stageId="act3autochess_m01")
        self.e.update(round=14,boss=True)
        self.e["fixture"]=dict(state=_view(self.state),left=38.1,priorLp=18)
        return self.e

    def standard_features(self, event, style="leithanien"):
        return standard.inspect(style,event,styles=self.styles,catalog=self.raw)

    def test_standard_paid_proposals_only_measure_profile_and_round(self):
        event=self.standard_case()
        out=self.standard_features(event)
        self.assertTrue(out["squadProfileAndRound"])
        self.assertFalse(out["liveEligibilityVerified"])
        self.assertEqual(out["budgetAboveMinimum"],0)
        self.assertEqual(out["differences"]["delta_pair"],-1.)
        self.assertFalse(self.standard_features(event,"test")["squadProfileAndRound"])
        event["fixture"]["state"]["match"]["round"]=9
        event.update(round=9,boss=False)
        self.assertFalse(self.standard_features(event)["squadProfileAndRound"])

    def test_standard_rejects_wrong_band_map_turn_or_post_action_information(self):
        event=self.standard_case()
        for keys,value in [
            (["receipt"],{}),(["fixture","state","self","score"],0),(["action","selected"],True),
            (["fixture","state","self","bandId"],"band_bonus"),(["fixture","state","self","playerId"],"ai_1"),
            (["fixture","state","config","hiddenRound"],15),(["fixture","state","match","stageId"],"unknown"),
            (["fixture","state","match","disabledBonds"],["lethaniaShip"]),
            (["fixture","left"],38.09),(["fixture","left"],float("inf")),
            (["fixture","priorLp"],None),(["boss"],1),(["boss"],False),(["round"],15)]:
            sample=deepcopy(event)
            target=sample
            for key in keys[:-1]:
                target=target[key]
            target[keys[-1]]=value
            with self.subTest(keys=keys,value=value),self.assertRaises(ValueError):
                self.standard_features(sample)

    def test_standard_batch_preserves_no_trigger_and_excludes_reused_or_missing_rows(self):
        event=self.standard_case()
        reg=dict(developmentOnly=True,train=False,deploy=False,scored=False,mode="mode_multi_funny",
                 band="band_jesica",version="act3autochess@V3_1_1",hiddenRound=None,width=10,split="dev",
                 runnable=[dict(style="test",start=10,split="dev"),dict(style="leithanien",start=20,split="dev")])
        rows=[dict(style="test",seed=19,pre=None),dict(style="leithanien",seed=20,pre=event)]
        def run(data,registration=reg):
            return standard.coverage(registration,data,styles=self.styles,catalog=self.raw)
        out=run(rows)
        self.assertEqual([out[k] for k in ("openings","firstPaid","noTrigger","squadProfileAndRound")],[2,1,1,1])
        self.assertFalse(out["scored"])
        for wrong in (rows[::-1],rows[:1],rows+rows,[rows[0]]*2,[dict(rows[0],seed=20),rows[1]],
                      [dict(rows[0],result=1),rows[1]]):
            with self.assertRaises(ValueError):
                run(wrong)
        for invalid in (dict(reg,train=True),dict(reg,scored=True),dict(reg,width=11)):
            with self.assertRaises(ValueError):
                run(rows,invalid)

    def test_same_price_preserves_cost_but_reverses_pair_and_core(self):
        x = self.calc()
        y = self.calc(dict(self.e,name="B",action=self.e["original"],original=self.e["action"]))
        self.assertEqual(tuple(x),FIELDS)
        self.assertTrue(all(type(v) is float for v in x.values()))
        self.assertEqual((x["delta_pair"],x["delta_copy"],x["delta_new_core"]),(-1,-1,1))
        self.assertEqual((x["delta_flex"],x["delta_main"],x["delta_fielded"]),(-1,1,0))
        for key in FIELDS:
            if key.startswith("delta_"):
                self.assertEqual(x[key],-y[key])
        self.assertEqual((x["board_free"],x["hand_free"],x["core_fielded"],x["core_held"]),(1,9,.5,.5))
        self.me["deployCap"]=1
        self.assertEqual(self.calc()["delta_new_core_full"],1.)

    def test_hand_board_temp_and_elite_are_distinct(self):
        self.e["original"] = dict(kind="refresh")
        self.me["board"] = [piece("a",1)]
        self.me["hand"][1] = piece("a+",3)
        self.me["hand"][2] = piece("c",4)
        x = self.calc()
        self.assertEqual((x["delta_pair"],x["delta_merge"],x["delta_new_core"],x["delta_fielded"]),(1,0,0,1))
        self.assertEqual((x["core_held"],x["core_fielded"]),(1.,.5))
        self.me["temp"][0] = piece("a",5)
        self.assertEqual((self.calc()["delta_pair"],self.calc()["delta_merge"]),(0,1))

    def test_two_copy_override_and_non_card_context(self):
        self.e["original"] = dict(kind="level")
        self.me["temp"][0] = piece("a",3)
        self.raw["chess"]["a"]["upgradeNum"] = 2
        self.assertEqual((self.calc()["delta_pair"],self.calc()["delta_merge"]),(0,1))
        self.raw["chess"]["a"]["upgradeNum"] = None
        self.raw["config"]["economy"]["mergeCountOverrides"]["a"] = 2
        self.assertEqual(self.calc()["delta_merge"],1)
        self.e["original"] = dict(kind="end")
        self.assertEqual(self.calc()["old_buy"],0)

    def test_missing_evidence_and_disabled_bonds(self):
        self.assertEqual((self.calc()["delta_active"],self.calc()["delta_almost"]),(1,1))
        self.me["bonds"].pop(1)
        # Drawn secondary may still count. An absent row is not a certified negative.
        self.assertEqual((self.calc()["delta_active"],self.calc()["delta_almost"]),(UNKNOWN,1))
        self.raw["config"]["modes"]["mode_multi_abyss"]["inactiveBondIds"] = ["craft"]
        self.assertEqual(self.calc()["delta_active"],0.)
        self.me["hand"][1]=piece("diy",3)
        self.assertEqual((self.calc()["core_held"],self.calc()["core_fielded"]),(UNKNOWN,.5))

    def test_receipt_projection_and_future_mutation(self):
        before=deepcopy(self.e)
        x=self.calc()
        self.assertEqual(self.e,before)
        reduced=dict(self.e,fixture=dict(state=_view(self.state)))
        self.assertEqual(self.calc(reduced),x)
        for k in ("decision","selected","adopted","receipt","win","seed","rounds","target","x"):
            self.e[k]=object()
            self.e["fixture"][k]=object()
        self.assertEqual(self.calc(),x)

    def test_invalid_purchase_is_rejected(self):
        for change in ("negative","out","bool","stale","wrong_name","sold","unaffordable","diy","token",
                       "dup","phase","cap","missing","forbidden","different_turn","free","no_hand","hidden"):
            with self.subTest(change=change):
                e=deepcopy(self.e)
                s=e["fixture"]["state"]
                me=s["self"]
                sl=me["shop"]["slots"][0]
                if change=="negative": e["action"]["idx"]=-1
                if change=="out": e["action"]["idx"]=2
                if change=="bool": e["action"]["idx"]=False
                if change=="stale": e["original"]["idx"]=0
                if change=="wrong_name": e["name"]="B"
                if change=="sold": sl["sold"]=True
                if change=="unaffordable": sl["price"]=6
                if change=="diy": sl["id"]="diy"
                if change=="token": sl["kind"]="token"
                if change=="dup": me["temp"][0]=piece("b",2)
                if change=="phase": me["shop"]["rewardPhase"]=True
                if change=="cap": me["deployCap"]=0
                if change=="missing": me["board"]=[]
                if change=="forbidden": s["match"]["disabledBonds"]=["north"]
                if change=="different_turn": e["round"]=4
                if change=="free": sl["price"]=0
                if change=="no_hand": me.pop("hand")
                if change=="hidden": sl["id"]="a+"
                with self.assertRaises(ValueError):
                    self.calc(e)


if __name__=="__main__":
    unittest.main()
