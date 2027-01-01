"""Offline checks for consuming equipment. Fixtures never open a game or a controller."""
from contextlib import contextmanager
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
sys.path.insert(0, str(APP / "tools"))
import desktop_beacon as beacon
import desktop_equipment_reward as reward
import desktop_reward
import desktop_shop_orders


def card(uid, cid, kind="chess"):
    return dict(uid=uid, id=cid, kind=kind, items=[])


class BeaconTests(unittest.TestCase):
    def setUp(self):
        hand = [card(1,"a"), card(2,"b"), card(3,"c"), card(4,"d"), card(5,"e")] + [None]*5
        hand[3]["items"].append("worn")
        own = dict(hand=hand, board=[card(6,"z")], temp=[None]*4+[card(7,beacon.ITEM,"item")],
                   canReady=True, deployCount=1)
        self.view = dict(self=own, config=dict(modeId="mode_multi_abyss"), match=dict(round=9,stageId="m"))
        chess = {cid: dict(name=cid, baseId=cid, goldenId=cid+"+", isGolden=False, isDiy=False,
                           chessType="PRESET") for cid in "abcdez"}
        chess["c"].update(isDiy=True, chessType="DIY")
        chess["e"].update(isGolden=True, baseId="unpromoted", goldenId="e")
        self.live = NS(req=dict(mode="joint"), sc=object(), model_state=self.view,
                       state=NS(game=1,mode_id="mode_multi_abyss",round=9,stage_id="m",prep_round=9,
                                holdings_round=9,dirty_areas=[],reconnecting=False,pending_equipment_reward=None),
                       style=dict(id="court",core=["a"],status="rules"),
                       gd=NS(raw=dict(chess=chess),boss_round=14,hidden_round=15),
                       track=NS(to_screen=lambda **kw:dict(self=deepcopy(own)),deployed_chess_count=lambda:1))

    def test_shield_field_core_elite_equipped_and_diy_only(self):
        self.assertEqual(beacon.targets(self.live,self.view), [2])
        self.assertEqual(beacon.protected_sales(self.live,self.view), [1])
        self.view["self"]["board"][0] = card(6,"a")
        self.assertEqual(beacon.protected_sales(self.live,self.view), [])
        self.live.core_conflicts = {6:"a"}
        self.assertEqual(beacon.targets(self.live,self.view), [])
        self.assertEqual(beacon.protected_sales(self.live,self.view), [1])

    def test_only_bound_sidecar_and_current_turn(self):
        with desktop_shop_orders.decision(self.live):
            self.assertEqual(desktop_shop_orders.beacon_policy(self.live.sc,self.view), ([2],[1]))
            self.assertEqual(desktop_shop_orders.beacon_policy(object(),self.view), ([],[]))
            for key,value in (("round",10),("holdings_round",8),("stage_id","else"),("dirty_areas",["temp"])):
                with patch.object(self.live.state,key,value):
                    self.assertEqual(beacon.targets(self.live,self.view), [])
        self.assertEqual(desktop_shop_orders.beacon_policy(self.live.sc,self.view), ([],[]))
        self.view["self"]["hand"][1]["uid"] = 6
        self.assertEqual(beacon.targets(self.live,self.view), [])

    def test_guard_rechecks_target_before_drag(self):
        live = self.live
        live.track._loc_by_uid = lambda uid: dict(area="temp",idx=4,piece=NS(id=beacon.ITEM,kind="item"))
        live._equipment = NS(item=7,slot=4,piece=NS(uid=2),target=dict(area="hand",idx=1),
                             execution=NS(effect=reward.BEACON))
        probe = NS(item_name="信标")
        self.assertTrue(beacon.permitted(live,probe,1))
        self.assertFalse(beacon.permitted(live,probe,None))
        live.style["core"].append("b")
        self.assertFalse(beacon.permitted(live,probe,1))
        live._equipment = None
        self.assertTrue(beacon.permitted(live,NS(item_name="盟约之币"),None))


class RewardTests(unittest.TestCase):
    def setUp(self):
        @contextmanager
        def mutation(*args):
            self.live.save()
            yield
        self.pick = Mock()
        modules = {"harness.core.actions":NS(ACT={"REWARD":41}),
                   "harness.core.execution":NS(device_action=mutation),
                   "harness.screen.shop":NS(pick_reward=self.pick),
                   "harness.screen.read":NS(shop_reward_choices=lambda slots,**kw:
                        [(i,v) for i,v in enumerate(slots) if v and v["kind"] == kw["kind"]])}
        mock = patch.dict(sys.modules,modules)
        mock.start()
        self.addCleanup(mock.stop)
        self.key = (1,"mode_multi_normal",9,100)
        self.identity = lambda live:self.key
        self.make(reward.BEACON)

    def make(self,effect):
        self.pick.reset_mock()
        kind = reward.KINDS[effect]
        offer = dict(kind=kind,id="free",price=0,sold=False)
        shop = dict(level=3,rewardPhase=True,rewardPending=True,slots=[None,offer],
                    rewardOffer=dict(slots=[offer]))
        view = dict(config=dict(modeId=self.key[1]),match=dict(round=9,stageId="stage"),
                    self=dict(shop=shop,funds=2))
        pending = dict(item=10,target=11,kind=kind,effect=effect,rackSlot=4)
        item = next(key for key, val in reward.ITEMS.items() if val == effect)
        actor = NS(id="carrier",uid=11,kind="chess")
        self.sources = {10:dict(area="temp",idx=4,piece=NS(kind="item",id=item)),
                        11:dict(area="hand",idx=7,piece=actor)}
        track = NS(_loc_by_uid=self.sources.get,destroy=Mock(return_value=True),destroy_chess=Mock())
        state = NS(stage_id="stage",pending_equipment_reward=pending,pending_action=None,dirty_areas=[],
                   _deadline=perf_counter()+54,check_prep_time=Mock())
        command = dict(name="reward",slot=1)
        model = deepcopy(view)
        model["self"]["shop"].update(slots=[], rewardOffer=dict(slots=[None,deepcopy(offer)]))
        row = dict(actionId=42,commandId="command",round=9,command=command,state=deepcopy(model))
        self.live = NS(state=state,observed=view,model_state=model,track=track,action=42,row=row,command=command,tasker=None,
                       facts=dict(equipmentReward=True,rewardKind=kind,rewardEffect=effect,paidShop=True),
                       _equipment=NS(execution=NS(effect=effect),piece=actor,item=10,rnd=9,slot=4,
                                     receipt=dict(before=dict(round=9,funds=2),itemSlot=4,name="tool")),
                       name=lambda x:"tool", reader=NS(shop_positions=lambda *_:[dict(screenIndex=3,engineIndex=1)]),
                       gd=NS(mode={}),guard=NS(check=Mock()),prep_deadline=lambda:state._deadline,
                       reward_slot=1,offer=offer,save=Mock(),log=Mock(),note_track_gifts=Mock(),
                       mark_holdings_dirty=Mock(),record_gain=Mock(return_value=True),
                       chess_gain_areas=lambda _:("hand",),io_reward_decide=Mock())
        self.pick.return_value = dict(slot=1,screenSlot=3,round=9,shopLevel=3,fundsBefore=2,price=0,
                                      id="free",kind=kind,submitted=True)
        reward.remember(self.live,self.identity)
        self.decision = "pager reward" if effect == reward.PAGER else "equipment reward"
        self.consume = effect == reward.BEACON

    def submit(self):
        return reward.submit(self.live,self.decision,self.consume,self.identity)

    def untouched(self):
        self.live.track.destroy.assert_not_called()
        self.live.track.destroy_chess.assert_not_called()
        self.live.log.assert_not_called()
        self.assertIsNotNone(self.live.state.pending_equipment_reward)

    def test_valid_exchange_and_same_page_cannot_claim_twice(self):
        # Equipment coupons require three or six offers and a subsequent five-slot scan.
        for effect in (reward.PAGER, reward.BEACON):
            self.make(effect)
            self.assertIs(self.submit(),self.pick.return_value)
            log = self.live.log.call_args.args[0]
            self.assertTrue(reward.recorded(log))
            altered = deepcopy(log)
            altered["result"]["receipt"]["screenSlot"] += 1
            self.assertFalse(reward.recorded(altered))
            altered = deepcopy(log)
            altered["state"]["self"]["shop"]["rewardOffer"]["slots"][1]["id"] = "changed"
            self.assertFalse(reward.recorded(altered))
            self.live.track.destroy.assert_called_once_with(10)
            self.assertEqual(self.live.track.destroy_chess.call_count,int(effect==reward.BEACON))
            self.assertEqual(self.live.record_gain.call_count,int(effect==reward.PAGER))
            self.assertIsNone(self.live.state.pending_equipment_reward)
            self.assertRaises(RuntimeError,self.submit)
            self.assertRaises(RuntimeError,desktop_reward.claim_page,self.live,self.key,"again",3,{1:"free"},1)
            self.assertEqual(self.pick.call_count,1)
            self.assertFalse(desktop_reward.claim_page(self.live,self.key,"new",3,{1:"other"},1)["verified"])

    def test_wrong_native_receipt_cannot_change_ledger_or_retry(self):
        for key,bad in dict(slot=True,screenSlot=2,id="other",round=10,kind="item",submitted=1,
                            fundsBefore=1,price=False,shopLevel=4).items():
            with self.subTest(key=key):
                self.make(reward.BEACON)
                self.pick.return_value[key]=bad
                self.assertRaises(RuntimeError,self.submit)
                self.assertRaises(RuntimeError,self.submit)
                self.untouched()
                self.assertEqual(self.pick.call_count,1)

    def test_changed_balance_target_or_pending_blocks_input(self):
        for mutation in ("pending","slot","target","price","funds","stage","timeout","during-save","model"):
            with self.subTest(mutation=mutation):
                self.make(reward.BEACON)
                a=self.live
                if mutation=="pending": a.state.pending_equipment_reward=dict(a.state.pending_equipment_reward)
                if mutation=="slot": self.sources[10]["idx"]=3
                if mutation=="target": self.sources[11]["piece"].id="other"
                if mutation=="model": a.model_state["self"]["shop"]["rewardOffer"]["slots"][1]["id"]="other"
                if mutation=="price": a.offer["price"]=2
                if mutation=="funds": a.observed["self"]["funds"]=3
                if mutation=="stage": a.state.stage_id="changed"
                if mutation=="timeout": a.state._deadline=perf_counter()+2
                if mutation=="during-save": a.save.side_effect=lambda:setattr(a,"reward_slot",0)
                self.assertRaises(RuntimeError,self.submit)
                self.pick.assert_not_called()
                self.untouched()

    def test_paid_frame_never_proves_consumption(self):
        with patch.object(reward,"read_offer",side_effect=RuntimeError("paid")) as read:
            self.assertRaisesRegex(RuntimeError,"paid",reward.recover,self.live,True,self.identity)
            read.assert_called_once()
        self.live.io_reward_decide.assert_not_called()
        self.pick.assert_not_called()
        self.untouched()


if __name__ == "__main__":
    unittest.main()
