"""Pure paired-reserve tests. No live runtime, recordings or device."""
from copy import deepcopy
from pathlib import Path
import os
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
APP=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT)).resolve()
sys.path.insert(0,str(APP/"tools"))
from desktop_shop_recovery import ShopRecovery
from desktop_core_guard import protect_core


def card(uid,cid="normal"):
    return dict(uid=uid,id=cid,kind="chess",items=[])


class Ledger:
    def refresh_holdings(self,s,board,**kwargs):
        self.calls+=1
        self.actual=self.after
        self.state.holdings_round=self.state.round
        self.mutate()
        return self.result


class Fixture(ShopRecovery,Ledger):
    def __init__(self):
        self.calls=0
        self.state=NS(round=11,holdings_round=10,stage_id="stage",band_id="band",mode_id="mode_multi_abyss",
                      game=1,actions=5,dirty_areas=[])
        self.view=dict(match=dict(round=11,stageId="stage"),self=dict(bandId="band"))
        self.req=dict(mode="joint")
        self.a=NS(multi=True)
        self.style=dict(core=["A"],id="siracusa",status="rules")
        self.gd=NS(mode_id=self.state.mode_id,raw=dict(chess={
            cid:dict(name="A",baseId="normal",goldenId="elite",isGolden=cid=="elite")
            for cid in ("normal","elite")}))
        self.actual=dict(hand=[None]*10,board=[card(2,"other")],temp=[None]*5)
        self.actual["hand"][4:6]=[card(15),card(16)]
        self.after=deepcopy(self.actual)
        self.after["hand"][4:6]=[None,None]
        self.after["hand"][1:3]=[card(17),card(18)]
        self.track=NS(to_screen=lambda **kw:{"self":deepcopy(self.actual)})
        self.core_conflicts={15:"A",16:"A"}
        self._reserve_origins={u:(self.track,1,self.state.mode_id,"band","A") for u in (15,16)}
        self.facts={"holdingsApplied":True}
        self.result=dict(reads=dict(hand="round roster",board="round roster"),boardSource="screen")
        self.mutate=lambda:None

    def run_once(self):
        output=self.refresh_holdings(self.view,{},read_plan=(self.state.holdings_round,{},0))
        assert self.calls==1
        return output.get("coreCarry")


class FixedGrantTests(unittest.TestCase):
    def jessica(self,rnd=13,slot=4):
        live=Fixture()
        live.state.mode_id=live.gd.mode_id="mode_multi_funny"
        live.state.band_id=live.view["self"]["bandId"]="band_jesica"
        live.state.round=live.view["match"]["round"]=rnd
        live.state.holdings_round=rnd-1
        live.style["id"]="leithanien"
        live._reserve_origins={u:(live.track,1,live.state.mode_id,live.state.band_id,"A") for u in (15,16)}
        live.result["reads"]["temp"]="scheduled fixed equipment"
        live.result["rackSlots"]=[slot]
        if slot==3:
            live.actual["temp"][4]=dict(uid=9,kind="item",id="old",items=[])
            live.after["temp"][4]=deepcopy(live.actual["temp"][4])
        live.after["temp"][slot]=dict(uid=19,kind="item",id="chess_item_4_01_e_a",items=[])
        return live

    def setUp(self):
        # This suite runs without the bundled harness. Model only its schedule lookup.
        def scheduled(track,band,rnd):
            if band=="band_jesica" and rnd in (4,7,10,13):
                rack=track.to_screen(include_overflow=True)["self"]["temp"]
                for i in reversed(range(5)):
                    if rack[i] is None:
                        return i,"chess_item_4_01_e_a"
        modules=patch.dict(sys.modules,{"harness.runtime.prep_holdings":NS(scheduled_rack_slot=scheduled)})
        modules.start()
        self.addCleanup(modules.stop)

    def test_fixed_grant_preserves_pair_and_unrelated_sale(self):
        for rnd,slot in ((4,4),(7,3),(10,4),(13,3)):
            with self.subTest(round=rnd,slot=slot):
                live=self.jessica(rnd,slot)
                live.actual["hand"][7]=live.after["hand"][7]=card(8,"other")
                expected=deepcopy(live.after)
                self.assertEqual(live.run_once(),dict(removed=[15,16],protected=[17,18]))
                self.assertEqual(live.actual,expected)
                self.assertEqual(set(live.core_conflicts),{15,16,17,18})
                live.row=dict(decision="prep",state={"self":live.actual})
                live.model_state=live.row["state"]
                for uid in (17,18):
                    self.assertEqual(live._reserve_origins[uid],live._reserve_origins[15])
                    live.command=dict(name="sell",uid=uid)
                    with self.assertRaisesRegex(ValueError,"冲突"):
                        protect_core(live)
                live.command=dict(name="sell",uid=8)
                self.assertFalse(protect_core(live))
                self.assertEqual(live.command,dict(name="sell",uid=8))

    def test_only_one_verified_fixed_item_is_exempt(self):
        for change in (
                lambda x:x.after["temp"][4].update(id="other"),
                lambda x:x.after["temp"][4].update(kind="chess"),
                lambda x:x.after["temp"][4].update(uid=15),
                lambda x:x.after["temp"][4].update(uid=17),
                lambda x:x.after["temp"][4].update(uid=10),
                lambda x:x.after["temp"][4].update(boughtRound=13),
                lambda x:x.after["temp"].__setitem__(2,dict(uid=20,kind="item",id="other",items=[])),
                lambda x:x.actual["temp"].__setitem__(4,dict(uid=9,kind="item",id="old",items=[])),
                lambda x:x.result.update(rackSlots=[3]),
                lambda x:x.result.update(rackSlots=[3,4]),
                lambda x:x.result.pop("rackSlots"),
                lambda x:x.result["reads"].update(temp="single equipment grant"),
                lambda x:x.result["reads"].pop("temp"),
                lambda x:x.result.update(applied=False),
                lambda x:setattr(x,"mutate",lambda:setattr(x.gd,"mode_id","mode_multi_normal")),
                lambda x:setattr(x,"mutate",lambda:x.view.update(config=dict(modeId="mode_multi_normal"))),
                lambda x:setattr(x,"mutate",lambda:x.view["self"].update(bandId="other")),
                lambda x:x.after["hand"][1].update(boughtRound=13),
                lambda x:setattr(x.state,"holdings_round",13),
                lambda x:setattr(x.state,"holdings_round",11),
                lambda x:setattr(x,"mutate",lambda:setattr(x.state,"actions",6))):
            with self.subTest(change=change.__code__.co_firstlineno):
                live=self.jessica()
                change(live)
                self.assertIsNone(live.run_once())
                self.assertEqual(set(live.core_conflicts),{15,16})
        self.assertIsNone(self.jessica(12).run_once())
        live=self.jessica()
        self.assertNotIn("coreCarry",live.refresh_holdings(live.view,{},read_plan=(11,{},0)))
        live=self.jessica(slot=3)
        live.after["temp"][4]=None
        self.assertIsNone(live.run_once())

    def test_only_standard_jessica_cross_round(self):
        for mode,band in (("mode_multi_normal","band_jesica"),("mode_multi_funny","other")):
            live=self.jessica()
            live.state.mode_id=live.gd.mode_id=mode
            live.state.band_id=live.view["self"]["bandId"]=band
            live._reserve_origins={u:(live.track,1,mode,band,"A") for u in (15,16)}
            self.assertIsNone(live.run_once())
        # A scheduled read with no actual rack change keeps ordinary pair protection.
        live=self.jessica()
        live.after["temp"][4]=None
        self.assertEqual(live.run_once(),dict(removed=[15,16],protected=[17,18]))


class CarryTests(unittest.TestCase):
    def test_ordinary_read_no_temp_no_force(self):
        live=Fixture()
        self.assertEqual(live.run_once(),dict(removed=[15,16],protected=[17,18]))
        live.row=dict(decision="prep")
        for uid in (17,18):
            live.command=dict(name="sell",uid=uid)
            with self.assertRaisesRegex(ValueError,"冲突"):
                protect_core(live)

    def test_no_stale_target_after_merge_or_repurchase(self):
        for replacement in ([card(21,"elite"),None],[card(31),card(32)]):
            live=Fixture()
            live.actual["hand"][4:6]=replacement
            self.assertIsNone(live.run_once())
            self.assertNotIn(17,live.core_conflicts)

    def test_scope_transaction_and_applied(self):
        for target,field,new in (
                ("state","game",2),("state","actions",6),("state","mode_id","other"),
                ("state","stage_id","another"),("state","dirty_areas",["hand"]),
                ("state","holdings_round",10),("state","round",12),
                ("facts","holdingsApplied",False),("result","applied",False),
                ("result","reads",{"hand":"only"}),("result","boardSource","track")):
            with self.subTest(field=field):
                live=Fixture()
                data=getattr(live,target)
                live.mutate=lambda: (data if isinstance(data,dict) else vars(data)).update({field:new})
                self.assertIsNone(live.run_once())

    def test_not_a_matched_pair(self):
        for change in (
                lambda x:x._reserve_origins.pop(16),lambda x:x.core_conflicts.pop(16),
                lambda x:x.req.update(mode="solo"),
                lambda x:x.actual["hand"][4].update(items=["gear"]),
                lambda x:x.after["hand"][1].update(id="elite"),
                lambda x:x.after["hand"][1].update(uid=18),
                lambda x:x.after["hand"][2].update(boughtRound=11),
                lambda x:x.after["board"].append(card(30)),
                lambda x:x.after["hand"].__setitem__(0,card(20)),
                lambda x:x.after["hand"].__setitem__(2,None)):
            live=Fixture()
            change(live)
            self.assertIsNone(live.run_once())

if __name__=="__main__":
    unittest.main()
