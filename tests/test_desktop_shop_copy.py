"""Synthetic transaction boundaries, without the private engine, OCR or device input."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / "tools"))
import desktop_shop as shop
import desktop_shop_recovery as recovery
from ladder_recovery import _NoPurchaseInput, _SelectedOnly

MODE = "mode_multi_funny"
CARD = dict(kind="chess", id="copy", price=3, sold=False)
POSITIONS = [dict(engineIndex=i, screenIndex=i+1, kind="chess", nameROI=[i,1],
                  priceROI=[i,2], soldROI=[i,3]) for i in range(3)]


class Native:
    def _buy(self, action, state, *, slot=None):
        return self.shop.run_task(self.tasker, "Shop.Buy")


class Session(recovery.ShopRecovery, Native):
    def __init__(self, funds):
        self.state = NS(game=1, round=12, shop_level=2, stage_id="map", band_id="band", mode_id=MODE, actions=7)
        self.guard = NS(check=lambda: None)
        self.prep_deadline = lambda: perf_counter()+45
        self.start_prep_timer = lambda *args: None
        self.gd = NS(mode={"rounds":{"12":{"prepTime":80}}})
        self.observed = dict(config=dict(modeId=MODE), match=dict(round=12,stageId="map"),
                             self=dict(funds=funds,shop=dict(level=2,rewardPhase=False,
                                       slots=[dict(CARD) for _ in POSITIONS])))
        self.model_state = deepcopy(self.observed)
        self._unconfirmed_card = (1,12,2,0,"copy",3)
        self._shop_copies = recovery._copies(self,self.observed,self.model_state,deepcopy(self.observed))
        self.reader = NS(mode_id_hint=MODE,read_mode=lambda f:MODE,shop_positions=lambda *a:POSITIONS,
                         read_shop_slot=lambda frame, pos, **kw:frame.origin,offer_names={"折光":[("copy",{})]})
        self.order = NS(reader=self.reader, slot=1, expected_id="copy", expected_price=3,
                        expected_round=12, reward_kind=None)
        self.tasker = NS(screen_recognizers=NS(desktop_wait_owner=self,
                          _recognizers={"ArkShopBuy":NS(active=self.order)}))
        self.shop = NS(BuyRecognition=Native,RewardRecognition=Native,run_task=self.task,
                       shop_status=lambda f:(12,2,f.funds),shop_reward_phase=lambda f:False,
                       shop_confirm_box=lambda f,p:f.stray)
        shop._install(self.shop)

    def check(self, popup, defect):
        def rows(name, *, roi, **kw):
            if name == "Screen.Mode":
                return [NS(text="标准模拟",score=.99)]
            value = "折光" if roi[1] == 1 else "3"
            if defect == ("price" if roi[0] == 0 else "target_price") and roi[1] == 2:
                value = "2"
            return [NS(text=value,score=.94 if defect=="weak" and roi[0]==0 else .99)]
        funds = self.model_state["self"]["funds"]
        frame = NS(funds=5 if defect=="balance" else funds, origin=dict(CARD), stray=defect=="stray",
                   text=lambda *a, **kw:"32", hit=lambda key:False, rows=rows)
        if defect=="sold":
            frame.origin["sold"]=True
        if defect=="moved":
            frame.origin["id"]="another"
        if defect=="unbound":
            self.tasker.screen_recognizers.desktop_wait_owner=None
        if defect=="actions":
            self.state.actions+=1
        return shop._joint_target(self.shop,self.order,frame,12,2,frame.funds,POSITIONS[1],popup=popup)

    def task(self, tasker, entry, override):
        if self.first=="timeout" or not self.check(False,self.first):
            raise _NoPurchaseInput()
        if not self.check(True,self.second):
            raise _SelectedOnly(dict(slot=1),False,blocked=self.order._shop_blocked)
        return "submitted"

    def attempt(self, first=None, second=None):
        self.first,self.second=first,second
        with patch.dict(sys.modules,{"harness.core.actions":NS(ACT={"BUY":10}),
                                     "harness.core.modes":NS(MODE_BY_LABEL={"标准模拟":MODE})}):
            return self._buy(11,self.model_state,slot=1)


class CopyTests(unittest.TestCase):
    def test_current_decision_after_refund(self):
        for funds in (6,8,10):
            app = Session(funds)
            self.assertEqual(app.attempt(),"submitted")
            self.assertEqual(set(app._shop_copies),{2})
            self.assertFalse(hasattr(app.reader,"_shop_copy"))
            self.assertTrue(app.order._copy_closed)
            self.assertFalse(getattr(app.order,"_shop_blocked",False))

    def test_preflight_and_popup_are_distinct(self):
        for reason in ("sold","moved","weak","price","target_price","balance","unbound","stray","actions"):
            for popup in (False,True):
                with self.subTest(reason=reason,popup=popup):
                    app = Session(8)
                    with self.assertRaises(_SelectedOnly if popup else _NoPurchaseInput) as caught:
                        app.attempt(None,reason) if popup else app.attempt(reason)
                    if popup:
                        self.assertTrue(caught.exception.blocked)
                    self.assertTrue(app.order._shop_blocked)
                    self.assertEqual(set(app._shop_copies),{2})
                    self.assertFalse(hasattr(app.reader,"_shop_copy"))
                    self.assertFalse(hasattr(app.order,"_shop_copy"))

    def test_no_read_timeout_preserves_copy(self):
        app = Session(8)
        with self.assertRaises(_NoPurchaseInput):
            app.attempt("timeout")
        self.assertEqual(set(app._shop_copies),{1,2})
        self.assertFalse(getattr(app.order,"_shop_blocked",False))
        self.assertFalse(hasattr(app.reader,"_shop_copy"))

    def test_stale_observation_is_not_current_balance(self):
        app = Session(8)
        app.observed["self"]["funds"] = 7
        with self.assertRaises(_NoPurchaseInput):
            app.attempt()
        self.assertEqual(set(app._shop_copies),{2})


if __name__ == "__main__":
    unittest.main()
