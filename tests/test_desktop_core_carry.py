"""Pure paired-reserve tests. No live runtime, recordings or device."""
from copy import deepcopy
from pathlib import Path
import os
import sys
from types import SimpleNamespace as NS
import unittest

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
        output=self.refresh_holdings(self.view,{},read_plan=(10,{},0))
        assert self.calls==1
        return output.get("coreCarry")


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
