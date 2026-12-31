"""Paid order, successive free rewards, and one atomic inventory reconciliation."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_desktop_shop_debit import Session, START, PREP, MODE, after, match
from test_desktop_shop_elite import complete, GOLD, hit
from test_desktop_shop_gear import equipped, scanned, item
import desktop_shop_debit as debit
import desktop_shop_cascade as cascade

SECOND = "chess_char_5_11_a"
PROMOTED = SECOND[:-2]+"_b"


def begin(*,paid=False,ordinary=False,n=2,holder="lens"):
    if ordinary:
        a=Session()
        a.track.gd=a.gd
        a.gd.item=item
        a.gd.chess=lambda key:{}
    else:
        a=equipped(carry=(("cap",),()) if paid else ((),()))
    for state in (a.model_state,a.row["state"]):
        state["self"]["board"]=[dict(kind="chess",id=SECOND,row=9,col=i,uid=20+i,
                                     items=[holder] if i==0 else []) for i in range(n)]
    with patch("desktop_shop_hand.source_slot",side_effect=match):
        return a.buy()


def claim(a,i,ident=SECOND):
    view=after()
    view["self"]["shop"].update(rewardPhase=True,rewardPending=True,slots=[])
    a.frames.insert(0,view)
    a.io_read(PREP)
    receipt=dict(kind="chess",id=ident,round=7,slot=3,screenSlot=4,shopLevel=5,
                 fundsBefore=5,submitted=True,price=0)
    a.row=dict(commandId="reward"+str(i),command=dict(name="reward",slot=3),round=7,
               decision="recruitment reward",actionId=44,result=dict(receipt=receipt))
    state=a.row["state"]=deepcopy(view)
    offer=dict(id=ident,kind="chess",sold=False,price=0)
    state["self"]["shop"]["rewardOffer"]=dict(slots=[None,None,None,offer])
    debit.record_reward(a,a.row,receipt)
    a.log(a.row)
    return a


def settle(a):
    with patch("desktop_shop_hand.source_slot",side_effect=match):
        a.io_read(PREP)
    return a


def scan(*items,ordinary=False):
    raw=scanned(*items)
    raw.update(boardSource="screen",board=[dict(id=PROMOTED,row=9,col=0,source="field",
                                              confidence=.98,candidateIds=[PROMOTED])])
    raw["hand"][9]=hit(operator="A" if ordinary else GOLD)
    return raw


def valid(logs):
    return debit.audit(logs,MODE,START+10,require_cascade=True)


class RewardMergeTests(unittest.TestCase):
    def test_paid_and_free_returns_share_one_rack(self):
        for paid,ordinary in ((False,False),(True,False),(False,True)):
            a=settle(claim(begin(paid=paid,ordinary=ordinary),1))
            self.assertEqual(a.state.dirty_areas,{"board","hand","temp"})
            items=["lens","cap"] if paid else ["lens"]
            result=complete(a,scan(*items,ordinary=ordinary))
            self.assertEqual(result["purchaseReturns"]["rack"][:len(items)],items)
            self.assertEqual(result["purchaseReturns"]["merges"][0]["holders"],[20])
            self.assertEqual(a.commits,1)
            debit.require_clear(a)
            self.assertTrue(valid(a.logs))

    def test_no_repeat_deduplication_by_slot_or_id(self):
        a=begin(n=1)
        claim(a,1)
        claim(a,2)
        settle(a)
        proof=complete(a,scan("lens"))["purchaseReturns"]
        self.assertEqual(proof["merges"][0]["commandId"],"reward2")
        self.assertTrue(valid(a.logs))
        for i in (1,2):
            rows=deepcopy(a.logs)
            rows.pop(i)
            self.assertFalse(valid(rows))

    def test_reward_missing_item_or_elite_stops_before_commit(self):
        for case in ("empty","wrong","no-elite","base","low","stale","partial","duplicate"):
            a=settle(claim(begin(),1))
            raw=scan("lens")
            if case=="empty":
                raw=scan()
            elif case=="wrong":
                raw=scan("wrong")
            elif case=="no-elite":
                raw["board"]=[]
            elif case=="base":
                raw["board"][0]["id"]=SECOND
            elif case=="low":
                raw["board"][0]["confidence"]=.4
            elif case=="stale":
                raw["boardSource"]="track"
            elif case=="partial":
                raw["rackSlots"]=[4]
            elif case=="duplicate":
                raw["board"].append(deepcopy(raw["board"][0]))
            with self.assertRaises(RuntimeError):
                complete(a,raw)
            self.assertEqual(a.commits,0)
            with self.assertRaises(RuntimeError):
                debit.require_clear(a)
            self.assertFalse(valid(a.logs))

    def test_same_item_upgrade_across_two_merges(self):
        a=begin(paid=True,holder="cap")
        a.gd.item=lambda ident:item("lens" if ident=="cap" else ident)
        settle(claim(a,1))
        complete(a,scan("scope"))
        with patch("desktop_shop_gear._upgrade",return_value="scope"):
            self.assertTrue(valid(a.logs))

    def test_unrelated_reward_keeps_direct_receipt(self):
        a=settle(claim(begin(paid=True),1,"other_a"))
        raw=scanned("cap")
        result=complete(a,raw)
        self.assertNotIn("purchaseReturns",result)
        self.assertEqual(result["purchaseElite"]["rack"][0],"cap")
        self.assertTrue(valid(a.logs))

    def test_guarded_replay_rejects_tampering(self):
        a=settle(claim(claim(begin(),1,"first_a"),2))
        complete(a,scan("lens"))
        self.assertTrue(valid(a.logs))
        for case in ("delete","reorder","alias","order","gear","seen","read","old","partial"):
            rows=deepcopy(a.logs)
            result=rows[-1]["result"]
            proof=result["purchaseReturns"]
            if case=="delete":
                del result["purchaseReturns"]
            elif case=="reorder":
                rows[1],rows[2]=rows[2],rows[1]
            elif case=="alias":
                rows[2]["commandId"]=rows[1]["commandId"]
            elif case=="order":
                proof["merges"][0]["commandId"]="reward1"
            elif case=="gear":
                proof["rack"][0]=None
            elif case=="seen":
                proof["seen"]=[]
            elif case=="read":
                del result["reads"]["temp"]
            elif case=="old":
                rows[0]["state"]["self"]["board"][0]["items"]=[]
            elif case=="partial":
                result["rackSlots"]=[0]
            self.assertFalse(valid(rows),case)

    def test_offer_and_intervening_scan(self):
        a=settle(claim(claim(begin(),1,"first_a"),2))
        complete(a,scan("lens"))
        for variant in ("mode","offer","intervening","stage","band"):
            rows=deepcopy(a.logs)
            state=rows[2]["state"]
            if variant=="mode":
                state["config"]["modeId"]="other"
            elif variant=="offer":
                state["self"]["shop"]["rewardOffer"]["slots"][3]["id"]="other"
            elif variant=="band":
                state["self"]["bandId"]="other"
            elif variant=="stage":
                state["match"]["stageId"]="other"
            else:
                rows.insert(2,dict(t=START+4,round=7,decision="holdings refresh",result={}))
            self.assertFalse(valid(rows),variant)

    def test_other_pick_gift_cannot_explain_a_missing_return(self):
        a=claim(claim(begin(),1),2,"gift_a")
        a.gd.chess=lambda key:dict(garrisonIds=["extra"]) if key=="gift_a" else {}
        a.gd.garrison=lambda key:dict(eventType="SERVER_GAIN",effectType="SERVER_POOL_EQUIP")
        with self.assertRaisesRegex(RuntimeError,cascade.ERROR):
            settle(a)
        self.assertTrue(a.state.dirty_areas)
        with self.assertRaises(RuntimeError):
            debit.require_clear(a)

    def test_compact_reward_list_uses_the_original_screen_slot(self):
        a=settle(claim(begin(),1))
        complete(a,scan("lens"))
        shop=a.logs[1]["state"]["self"]["shop"]
        card=shop["rewardOffer"]["slots"][3]
        shop["slots"]=[None,None,None,card]
        shop["rewardOffer"]["slots"]=[card]
        self.assertTrue(valid(a.logs))
        shop["slots"].reverse()
        self.assertFalse(valid(a.logs))

    def test_duplicate_command_or_clock_change(self):
        a=claim(begin(),1)
        with self.assertRaisesRegex(RuntimeError,cascade.ERROR):
            debit.record_reward(a,a.row,a.row["result"]["receipt"])
        a.clock=NS()
        with self.assertRaisesRegex(RuntimeError,cascade.ERROR):
            debit.record_reward(a,dict(a.row,commandId="new"),a.row["result"]["receipt"])

    def test_other_operator_loses_gear_rolls_back(self):
        a=begin()
        # Add a survivor to both original snapshots before making a fresh purchase.
        b=equipped(carry=((),()))
        for state in (b.model_state,b.row["state"]):
            state["self"]["board"]=deepcopy(a.model_state["self"]["board"])
            state["self"]["board"].append(dict(uid=22,id="other_a",kind="chess",items=["other"]))
        settle(claim(b.buy(),1))
        old=deepcopy(b.track.to_screen())
        with self.assertRaises(RuntimeError):
            complete(b,scan("lens"))
        self.assertEqual(old,b.track.to_screen())
        self.assertTrue(b.state.dirty_areas)


if __name__=="__main__":
    unittest.main()
