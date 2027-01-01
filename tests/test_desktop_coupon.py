"""Exercise the two submissions, physical rack verification and the offline log audit."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(APP/"tools"), str(ROOT/"tests")]
import desktop_coupon as coupon
import desktop_equipment_reward as reward
import desktop_reward
import test_desktop_equipment_reward as fixtures


class Track:
    def __init__(self, ident):
        self.gd = NS(item=lambda i: dict(itemType="EQUIP", isGolden=False))
        self.temp = [None]*4 + [NS(uid=10, id=ident, kind="item")]
        self.carrier = NS(uid=11, id="carrier", kind="chess", items=[])

    def to_screen(self, **kwargs):
        return {"self":dict(temp=[dict(vars(p)) if p else None for p in self.temp], hand=[], board=[])}

    def _loc_by_uid(self, uid):
        if uid == 11:
            return dict(piece=self.carrier, area="hand", idx=7)
        if uid == 10 and self.temp[4] and self.temp[4].uid == 10:
            return dict(piece=self.temp[4], area="temp", idx=4)

    def destroy(self, uid):
        if not self._loc_by_uid(uid):
            return False
        self.temp[4] = None
        return True

    def _handslot(self, kind):
        return max((i for i,p in enumerate(self.temp) if not p), default=-1)

    def _acquire_item(self, ident):
        i = self._handslot("item")
        self.temp[i] = NS(uid=20+i, id=ident, kind="item")
        return self.temp[i]


class CouponTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.RewardTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.make()

    def make(self, ident=coupon.ELITE):
        f = self.fx
        f.make(reward.BEACON)
        a = self.live = f.live
        a._desktop_equip_offer = None
        a.track = Track(ident)
        a.clock = object()
        a.gd.item = a.track.gd.item
        a.reader.reward_kind_hint = "item"
        a.reader.shop_positions = lambda *_: [dict(engineIndex=i,screenIndex=(i+1)%6) for i in range(6)]
        a._equipment.execution.effect = reward.COUPON
        a._equipment.piece = a.track.carrier
        a._equipment.replace = None
        a.state.pending_equipment_reward.update(effect=reward.COUPON,kind="item")
        a.facts.update(rewardKind="item",rewardEffect=reward.COUPON,paidShop=False)
        a.screen_state = deepcopy
        a.mark_holdings_dirty = lambda *areas:setattr(a.state,"dirty_areas",list(areas))
        a.state.__dict__.update(game=1,round=9,prep_round=9,clock_round=9,holdings_round=9,
                                shop_level=4,mode_id=f.key[1],dirty_rack_slot=None,reconnecting=False)
        a.backend = NS(reward_view=self.adapt)
        self.rows = []
        a.log = lambda row:self.rows.append(deepcopy(row))
        reward.remember(a,f.identity)
        self.page = [dict(kind="item",id=str(i),price=0,sold=False) for i in range(6)]
        if ident == coupon.NORMAL:
            self.page[:3] = [None]*3
        self.shop = a.observed["self"]["shop"]
        self.shop.update(slots=self.page,level=4,rewardOffer=None)

    def adapt(self, state, choices):
        offers = [None]*6
        for i, card in choices:
            offers[i] = card
        state["self"]["shop"].update(slots=[],rewardOffer=dict(slots=offers))
        return "reward",None,{i:i for i,_ in choices}

    def propose(self, index):
        a = self.live
        def choose(view, phase, only):
            a.command = dict(name="reward",slot=index)
            return 41+index,dict(command=a.command,commandId=f"select-{index}",round=9,
                                 actionId=41+index,state=deepcopy(view))
        a.decide = choose
        coupon.active(a).decide(a)
        self.fx.pick.return_value = dict(slot=index,screenSlot=(index+1)%6,round=9,shopLevel=4,
                                         fundsBefore=2,price=0,kind="item",id=str(index),submitted=True)

    def submit(self):
        reward.submit(self.live,"equipment reward",False,self.fx.identity)

    def first(self):
        self.propose(4)
        self.submit()
        self.page[4] = dict(sold=True, id=None, kind=None, price=None)
        self.shop.pop("rewardOffer")

    def second(self):
        self.first()
        self.propose(5)
        self.submit()
        self.paid()

    def paid(self):
        self.shop.update(rewardPhase=False,rewardPending=False,rewardOffer=None,
                         slots=[dict(sold=False,price=1)])
        self.assertFalse(desktop_reward.recheck_joint(self.live,self.fx.key,self.live.observed,35,None))

    def scan(self, ids, mutate=None):
        a = self.live
        cells = [dict(screenSlot=i,status="occupied" if v else "empty",id=v,
                      candidateIds=[v] if v else []) for i,v in enumerate(ids)]
        scan = dict(temp=cells,round=9,stageId="stage",funds=2)
        if mutate:
            mutate(scan)
        def commit(track, scan, **kw):
            track.temp = [NS(id=v,kind="item",uid=i+40) if v else None for i,v in enumerate(ids)]
            return {"applied":True}
        native = NS(reconcile_holdings=commit)
        def refresh():
            native.reconcile_holdings(a.track,scan,deploy_cap=None)
            a.state.dirty_areas.clear()
            return dict(reads={"temp":"grant"})
        with patch.dict(sys.modules,{"harness.screen":NS(holdings=native)}):
            result = coupon.reconcile(a,a.observed,refresh)
        self.assertIs(native.reconcile_holdings,commit)
        self.rows.append(dict(decision="holdings refresh",round=9,result=result))

    def test_two_picks_one_consumption_and_reordered_rack(self):
        self.second()
        self.assertEqual(self.fx.pick.call_count,2)
        self.assertIsNone(self.live.state.pending_equipment_reward)
        self.assertEqual(self.live.track.temp,[None]*5)
        self.assertFalse(coupon.audit(self.rows))
        self.scan(["4",None,"5",None,None])
        self.assertTrue(coupon.audit(self.rows))
        self.assertIsNone(self.live._coupon_scan)

    def test_normal_requires_three_and_one_scan(self):
        self.make(coupon.NORMAL)
        self.propose(3)
        self.submit()
        self.paid()
        self.scan([None]*4+["3"])
        self.assertTrue(coupon.audit(self.rows))

    def test_same_page_or_changed_neighbor_never_authorizes_second(self):
        self.first()
        self.assertIsNotNone(self.live.state.pending_equipment_reward)
        self.assertEqual(self.live.track.temp[4].id,coupon.ELITE)
        self.page[4] = dict(id="4",kind="item",price=0,sold=False)
        self.assertTrue(coupon.observe(self.live,self.live.observed,self.fx.key,28,None))
        self.assertRaises(RuntimeError,coupon.observe,self.live,self.live.observed,self.fx.key,27,28)
        self.page[4] = dict(sold=True)
        self.page[0]["id"] = "other"
        self.assertRaises(RuntimeError,self.propose,5)
        self.assertEqual(self.fx.pick.call_count,1)

    def test_elite_read_as_three_rejected_without_input(self):
        self.page[:3] = [None]*3
        self.assertRaises(RuntimeError,self.propose,4)
        self.fx.pick.assert_not_called()

    def test_release_blocks_replacement_full_rack_and_deadline(self):
        a = self.live
        a._desktop_equip_offer = a.state.pending_equipment_reward = None
        probe = NS(item_slot=4)
        self.assertTrue(coupon.permitted(a,probe))
        a._equipment.replace = 9
        self.assertFalse(coupon.permitted(a,probe))
        a._equipment.replace = None
        a.track.temp[:4] = [object()]*4
        self.assertFalse(coupon.permitted(a,probe))
        a.track.temp[:4] = [None]*4
        a.state._deadline = perf_counter()+10
        self.assertFalse(coupon.permitted(a,probe))

    def test_second_pick_checks_model_and_receipt(self):
        for kind in ("changed","reused","late","wrong"):
            self.make()
            self.first()
            self.propose(5)
            if kind=="changed":
                self.live.row["state"]["self"]["shop"]["rewardOffer"]["slots"][1]["id"]="other"
            if kind=="reused":
                self.live.row["commandId"]="select-4"
            if kind=="late":
                self.live.state._deadline=perf_counter()+6
            if kind=="wrong":
                self.fx.pick.return_value["id"]="4"
            if kind == "late":
                self.assertRaisesRegex(RuntimeError, "促销券选取余时不足，本次未提交", self.submit)
            else:
                self.assertRaises(RuntimeError,self.submit)
            self.assertEqual(self.fx.pick.call_count,2 if kind=="wrong" else 1)
            self.assertEqual(self.live.track.temp[4].id,coupon.ELITE)
            self.assertEqual(len(self.rows),1)

    def test_direct_read_required_before_ledger_reconciliation(self):
        self.second()
        for change in (lambda s:s.update(round=8),lambda s:s.update(funds=1),
                       lambda s:s.update(rackSlots=[4]),lambda s:s["temp"][0].update(candidateIds=["4","other"]),
                       lambda s:s["temp"][1].update(source="inferred")):
            self.assertRaises(RuntimeError,self.scan,["4","5",None,None,None],change)
            self.assertEqual(self.live.track.temp,[None]*5)
        self.assertRaises(RuntimeError,self.scan,[None]*4+["4"])
        self.assertIsNotNone(self.live._coupon_scan)

    def test_audit_rejects_missing_duplicate_or_unbound_pick(self):
        self.second()
        self.scan([None]*3+["5","4"])
        for index in range(3):
            self.assertFalse(coupon.audit(self.rows[:index]+self.rows[index+1:]))
            self.assertFalse(coupon.audit(self.rows[:index]+self.rows[index:]+self.rows[index:]))
        altered = deepcopy(self.rows)
        altered[2]["result"]["couponReceipt"]["rack"][3]="wrong"
        self.assertFalse(coupon.audit(altered))


if __name__ == "__main__":
    unittest.main()
