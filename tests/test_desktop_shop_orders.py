"""Receipt, model and input checks without a device or private runtime."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT))/"tools"),str(ROOT/"tests")]
import desktop_shop_orders as orders
import desktop_shop_recovery as recovery
from test_desktop_shop_guard62 import BOARD, Sink, view


class Native(Sink):
    def _buy(self,a,st,*,slot=None):
        self.calls += 1
        return self.response

    def io_buy(self):
        return self._buy(4,self.model_state,slot=self.command["slot"])


class Session(recovery.ShopRecovery,Native):
    def __init__(self,cost=1):
        self.state=NS(game=0,round=7,stage_id="map",mode_id=BOARD["modeId"],band_id=BOARD["bandId"],
                      shop_level=5,actions=3)
        self.sc=object()
        self.calls=0
        self.logs=[]
        self.response={"submitted":True}
        self.observed=view("AAB",cost=cost)
        self.model_state=deepcopy(self.observed)
        self.command=dict(name="buy",slot=0)
        self.row=dict(decision="prep",round=7,commandId="first",command=self.command,state=deepcopy(self.observed))

    def refresh(self, cost=1, defect=""):
        self.command = dict(name="g.refresh")
        self.row.update(command=self.command, commandId="refresh")
        before=dict(funds=8,round=7,level=5)
        if defect=="stale":
            self.observed["unread"]=["self.shop.slots"]
        self._receipt(dict(action="refresh",clicked=defect!="noClick",before=before,after=dict(before,funds=8-cost)))
        self.new=view("AAB" if defect=="same" else "ABB",cost=cost)
        self.new["self"]["funds"]-=cost+int(defect=="money")
        self.new["unread"]=["self.shop.freeRefreshes","self.shop.rewardOffer","self.shop.slots[0].frozen"]
        if defect.startswith("unread"):
            self.new["unread"].append("self.shop.slots"+defect[6:])
        if defect=="misbound":
            self.row["commandId"]="next"
        if defect=="intervening":
            self.state.actions+=1
        if defect=="sold":
            self.new["self"]["shop"]["slots"][1]["sold"]=True
        self.io_read("Other" if defect=="entry" else "Screen.ReadPreparation")


class Orders(unittest.TestCase):
    def setUp(self):
        mock=patch.object(recovery.desktop_shop_window,"dispatch")
        mock.start()
        self.addCleanup(mock.stop)

    def test_changed_command_and_repriced_offer_cannot_rebuy(self):
        for response in (dict(submitted=True),dict(submitted=False,reason="sold")):
            live=Session()
            live.response=response
            live.io_buy()
            live.row.update(commandId="new")
            live.command["name"]="g.buy"
            for v in (live.row["state"],live.model_state,live.observed):
                v["self"]["funds"]=5
                v["self"]["shop"]["slots"][0]["price"]=1
            with self.assertRaisesRegex(RuntimeError,"重复购买"):
                live.io_buy()
            self.assertEqual(live.calls,1)
            self.assertNotIn("result",live.row)

    def test_context_is_scoped_and_other_copies_are_allowed(self):
        live=Session()
        live.io_buy()
        with orders.decision(live):
            self.assertEqual(orders.exclude(live.sc,live.observed),[0])
            self.assertEqual(orders.exclude(object(),live.observed),[])
            with orders.decision(Session()):
                self.assertFalse(orders.exclude(live.sc,live.observed))
            live.command["slot"]=1
            live.io_buy()
            self.assertEqual(orders.exclude(live.sc,live.observed),[0,1])
            live.observed["match"]["stageId"]="other"
            self.assertEqual(orders.exclude(live.sc,live.observed),[])
            live.observed["match"]["stageId"]="map"
        self.assertEqual(orders.exclude(live.sc,live.observed),[])

    def test_new_listing_must_agree_across_all_views(self):
        live=Session()
        live.io_buy()
        for state in (live.observed,live.model_state):
            state["self"]["shop"]["slots"][0]["id"]="X"
        with self.assertRaises(RuntimeError):
            live.io_buy()
        live.row["state"]=deepcopy(live.model_state)
        live.io_buy()
        self.assertEqual(live.calls,2)
        for v in (live.observed,live.model_state,live.row["state"]):
            v["self"]["shop"]["slots"][0]["id"]="A"
        with self.assertRaises(RuntimeError):
            live.io_buy()

    def test_reset_only_after_a_verified_new_rack(self):
        for cost in (0,1):
            for defect in ("","noClick","same","money","unread","unread[0]","unread[2].price",
                           "stale","intervening","misbound","sold","entry"):
                with self.subTest(cost=cost,defect=defect):
                    live=Session(cost)
                    live.io_buy()
                    live.refresh(cost,defect)
                    self.assertEqual(orders.active(live),bool(defect))

    def test_scope_and_no_input(self):
        for field in ("game","round"):
            live=Session()
            live.io_buy()
            setattr(live.state,field,getattr(live.state,field)+1)
            self.assertFalse(orders.active(live))
        live=Session()
        live.state.mode_id="mode_single_20"
        live.io_buy()
        self.assertFalse(orders.active(live))
        live=Session()
        live.response=dict(submitted=False)
        live.io_buy()
        self.assertFalse(orders.active(live))
        live.command["name"]="reward"
        live.response=dict(submitted=True)
        live.io_buy()
        self.assertFalse(orders.active(live))


if __name__=="__main__":
    unittest.main()
