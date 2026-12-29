"""Pre-sale estimates only, no controller or game."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest

ROOT=Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(ROOT/"tools"))
import desktop_full_hand as risk
from desktop_resolution import JointClock


def fixture(rnd=13,pc=False):
    mode,stage,band="mode_multi_abyss","test","band_bonus"
    def piece(i):return dict(uid=i,kind="chess",id=f"chess{i}",items=[])
    shop=dict(level=6,rewardPhase=False,slots=[dict(kind="chess",id="paid",sold=False,price=3)])
    own=dict(hand=[piece(i) for i in range(1,11)],board=[piece(i) for i in range(11,19)],
             deployCount=8,deployCap=8,canReady=True,temp=[None]*5,shop=shop,bandId=band)
    view=dict(config=dict(modeId=mode),match=dict(round=rnd,stageId=stage),self=own)
    command=dict(name="sell",uid=7)
    row=dict(round=rnd,state=view,command=command,commandId="test",actionId=20,action="sell6",
             decision="prep",alphaArk=dict(ok=True,action=dict(kind="sell",uid=7)))
    return NS(row=row,command=command,action=20,clock=JointClock(pc=pc),a=NS(multi=True),
              state=NS(game=0,round=rnd,clock_round=rnd,prep_round=rnd,holdings_round=rnd,
                       mode_id=mode,stage_id=stage,band_id=band,shop_level=6,dirty_areas=[],
                       reconnecting=False,shop_level_uncertain=False),
              observed=deepcopy(view),model_state=view,req=dict(device="pc" if pc else "adb",mode="joint"),
              facts=dict(screen="preparation",paidShop=True),_shop_open=True,
              backend=NS(turn=(0,rnd),capabilities=NS(adapter="alpha-ark")),gd=NS(chess=bool),
              track=NS(to_screen=lambda **kw:dict(self=own),deployed_chess_count=lambda:8))


def estimate(live,left):
    rnd=live.state.round
    boss=rnd in (14,15)
    base=live.clock.reserve(live.command,left,rnd=rnd,boss=boss,view=live.model_state)
    pending=live.clock._pending
    mark=risk.quote(live,left,base,boss=boss,deployed=8)
    assert pending==live.clock._pending
    return mark


class FullHandTests(unittest.TestCase):
    def test_edges_and_learned_costs(self):
        for rnd,base,top in ((13,18.2,24.1),(14,32.2,38.1)):
            for left in (base,base+.001,top,top+.001):
                self.assertEqual(bool(estimate(fixture(rnd),left)),base<left<=top)
        for learned in (8,15):
            live=fixture()
            live.clock._last_cost["sell"]=learned
            mark=estimate(live,22.)
            if learned==8:self.assertEqual((mark["baseSec"],mark["reserveSec"]),(20,24.1))
            else:self.assertIsNone(mark)
        self.assertIsNone(estimate(fixture(pc=True),19.777))

    def test_uncertain_and_unrelated_sales(self):
        for defect in ("empty","duplicate","equipped","special","board","overflow","credit","pending",
                       "stale","solo","shop","ambiguous","free","cheap","dirty","identity","cannotReady","slot"):
            with self.subTest(defect=defect):
                w=fixture()
                own=w.model_state["self"]
                if defect=="empty":own["hand"][2]=None
                if defect=="duplicate":own["board"][0]["uid"]=7
                if defect=="equipped":own["hand"][6]["items"]=["item"]
                if defect=="special":own["hand"][6]["id"]="chess_char_3_17_a"
                if defect=="board":own["hand"][6],own["board"][0]=own["board"][0],own["hand"][6]
                if defect=="overflow":own["temp"].append(None)
                if defect=="credit":w.state.pending_action={"action":"sell"}
                if defect=="pending":w.facts["rewardPending"]=True
                if defect=="stale":w.state.holdings_round=12
                if defect=="solo":w.a.multi=False
                if defect=="shop":w._shop_open=False
                if defect=="ambiguous":own["shop"]["rewardPhase"]=None
                if defect=="free":w.observed["self"]["shop"]["rewardOffer"]={"slots":[]}
                if defect=="cheap":own["shop"]["slots"][0]["price"]=0
                if defect=="dirty":w.state.dirty_areas=["hand"]
                if defect=="identity":w.row["alphaArk"]["action"]["uid"]=1
                if defect=="cannotReady":w.observed["self"]["canReady"]=False
                if defect=="slot":w.row["actionId"]=w.action=21
                self.assertIsNone(estimate(w,19.777))

    def test_matching_record_not_a_receipt(self):
        w=fixture()
        mark=estimate(w,19.777)
        row=dict(w.row,fullHandSale=mark,proposedCommand=w.command,proposedActionId=w.action,
                 command=dict(name="ready"),action="ready",actionId=None,decisionSource="clock",
                 reserveSec=24.1,timeLeftSec=19.78)
        self.assertTrue(risk.valid_record(row,"adb"))
        self.assertFalse(risk.valid_record(row,"pc"))
        for edit in (dict(uid=8),dict(handSlot=7),dict(id="other"),dict(leftSec=24.2),dict(baseSec=25)):
            self.assertFalse(risk.valid_record(dict(row,fullHandSale=dict(mark,**edit)),"adb"))


if __name__=="__main__":
    unittest.main()
