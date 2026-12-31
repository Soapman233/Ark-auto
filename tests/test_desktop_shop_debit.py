"""Standalone joint-order proof checks, also run against the extracted desktop build."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / "tools"),str(ROOT/"tests")]
import desktop_shop_debit as debit
from desktop_shop_recovery import ShopRecovery
import desktop_shop_hand as hand
from test_desktop_shop_guard62 import BOARD, START, Sink, view

PREP = "Screen.ReadPreparation"
MODE = BOARD["modeId"]


def after(amount=5, sold=True):
    st = view()
    st["self"]["funds"] = amount
    if sold:
        st["self"]["shop"]["slots"][0] = dict(sold=True,kind=None,id=None,price=None)
        st["unread"] = ["self.shop.slots[0]."+k for k in ("kind","price","id","frozen")]
    return st


def frame(status="empty", operator=None):
    return NS(shape=(720,1280,3), hit=dict(screenSlot=9,status=status,id=operator,source="bench",
                                             candidateIds=[operator] if operator else [],confidence=.96))


def match(reader,image,index,*,view):
    assert view=="shopExpanded"
    return image.hit


class Native(Sink):
    def io_buy(self):
        order = NS(_shop_owner=self,reader=self.reader)
        if not hand.selection(order,self._debit_order.order if self._debit_order else {},self.before):
            raise RuntimeError("pre-buy hand")
        self.inputs += 1
        if self.receipt.get("submitted"):
            self.track.hand[9] = self.gain
        self._receipt(self.receipt)

    def io_read(self, entry):
        self.reads += 1
        self.observed = self.frames.pop(0)
        image = self.images.pop(0) if self.images else frame("occupied","A")
        self.reader.preparation_frame = (self.observed,image)
        if self.on_read:
            self.on_read()
        return self.reads


class Session(ShopRecovery,Native):
    def __init__(self, *, item=False, price=3):
        self.state = NS(game=0,round=7,mode_id=MODE,stage_id="map",band_id=BOARD["bandId"],
                        shop_level=5,actions=2,clock_round=7)
        self.gd = NS(boss_round=14,hidden_round=15)
        self.clock = NS(layout_reserve=lambda *a,**kw: 12)
        self.guard = NS(check=lambda:None)
        self.stop_event = None
        self.deadline = perf_counter()+50
        self.observed = view(price=price)
        self.reader, self.before, self.images = NS(),frame(),[]
        self.state.dirty_areas = set()
        self.gain = NS(id="A",uid=10,kind="chess")
        self.tactic_chess_purchase = lambda cid:None
        self.track = NS(hand=[None]*10,_handslot=lambda kind:9,merge_chess_sources=lambda op:[],
                        to_screen=lambda **kw:self.model_state)
        if item:
            self.observed["self"]["shop"]["slots"][0]["kind"] = "item"
        self.command = dict(name="g.buy",slot=0)
        self.model_state = deepcopy(self.observed)
        self.model_state["self"].update(hand=[None]*10,temp=[None]*5,board=[])
        self.row = dict(commandId="alpha",round=7,state=deepcopy(self.model_state),
                        command=self.command,decision="prep",t=START+1)
        self.receipt = dict(debit.quote(self.observed,0),screenSlot=0 if item else 1,submitted=True)
        self.logs = []
        self.dirty = ()
        self.inputs = self.reads = self.saves = 0
        self.on_read = None
        self.frames = [after()]

    def save(self):
        self.saves += 1

    def prep_deadline(self):
        return self.deadline

    def mark_holdings_dirty(self,*areas):
        self.dirty = areas
        self.state.dirty_areas.update(areas)

    def buy(self):
        with patch("desktop_shop_window.dispatch"):
            self.io_buy()
        return self


class DebitTests(unittest.TestCase):
    def setUp(self):
        matcher = patch("desktop_shop_hand.source_slot",side_effect=match)
        matcher.start()
        self.addCleanup(matcher.stop)

    def test_normal_no_extra_capture_and_zero_screen_slot(self):
        for item in (True,False):
            a = Session(item=item).buy()
            self.assertEqual(a.io_read(PREP),1)
            self.assertEqual((a.inputs,a.saves,len(a.logs)),(1,0,2))
            self.assertIsNone(a._pending_debit)
            self.assertTrue(debit.audit(a.logs,MODE,START+10))
            self.assertFalse(debit.audit(a.logs,MODE,START+2))

    def test_stale_recovery_includes_neighbour_missing(self):
        a = Session().buy()
        s = after()
        s["self"]["shop"]["slots"][1] = None
        s["unread"] += ["self.shop.slots","self.shop.slots[1]"]
        a.frames = [view(),s]
        self.assertEqual(a.io_read(PREP),2)
        self.assertEqual(a.logs[-1]["result"]["reads"],2)
        self.assertTrue(debit.audit(a.logs,MODE,START+10))

    def test_no_new_decision_or_direct_input(self):
        a = Session().buy()
        for fn in (a.io_buy,a.io_refresh,a.io_sell,a.io_move,a.io_decide,a.io_ready,a.begin_end,
                   a.io_equip,a.io_freeze,a.io_level,a.io_destroy):
            with self.subTest(fn=fn.__name__),self.assertRaises(RuntimeError):
                fn()
        self.assertEqual((a.inputs,a.reads),(1,0))

    def test_bad_frames_stay_dirty(self):
        cases = [view(),after(5,False),after(8),after(4),after(True),after(5.0)]
        for key in ("self.shop.slots[0]", "self.shop.slots[0].sold", "self.funds", "self.shop.slots"):
            s = after()
            s["unread"].append(key)
            cases.append(s)
        s = after()
        s["self"]["shop"]["slots"][0]["sold"] = 1
        cases.append(s)
        for s in cases:
            a = Session().buy()
            a.frames = [s,deepcopy(s)]
            with self.assertRaises(RuntimeError):
                a.io_read(PREP)
            self.assertEqual((a.inputs,a.reads,a.saves),(1,2,1))
            self.assertEqual(set(a.dirty),{"board","hand","temp"})
            self.assertFalse(debit.audit(a.logs,MODE,START+10))

    def test_stop_or_identity_change(self):
        for name in ("stop","clock","round","game","stage","sequence","time","focus","command","reuse"):
            a = Session().buy()
            def change():
                if name=="stop": a.stop_event=NS(is_set=lambda:True)
                if name=="clock": a.clock=object()
                if name=="round": a.state.round=8
                if name=="game": a.state.game=1
                if name=="stage": a.observed["match"]["stageId"]="other"
                if name=="sequence": a.state.actions += 1
                if name=="time": a.deadline += 3
                if name=="focus": raise RuntimeError("foreground")
                if name=="command": a.row["commandId"]="other"
                if name=="reuse": a.observed=a._pending_debit.observed
            a.on_read=change
            with self.subTest(case=name), self.assertRaises(RuntimeError):
                a.io_read(PREP)
            self.assertEqual((a.inputs,a.reads,a.saves),(1,1,1))

    def test_low_budget(self):
        a = Session().buy()
        a.deadline = perf_counter()+15
        a.frames = [view(),after()]
        with self.assertRaises(RuntimeError):
            a.io_read(PREP)
        self.assertEqual(a.reads,1)

    def test_no_debit_for_free_or_sold(self):
        for free in (True,False):
            a = Session(price=0 if free else 3)
            if not free:
                a.receipt.update(submitted=False,reason="sold")
            a.buy()
            debit.require_clear(a)
            self.assertTrue(debit.audit(a.logs,MODE,START+10))

    def test_reward_keeps_original_source_with_two_free_picks(self):
        a = Session().buy()
        for i in (1,2):
            s = after()
            s["self"]["shop"].update(rewardPending=True,rewardPhase=True,slots=[])
            a.frames.insert(0,s)
            a.io_read(PREP)
            with self.assertRaises(RuntimeError):
                a.io_decide()
            a.row = dict(commandId="free-"+str(i),round=7,t=START+i+1,decision="recruitment reward",
                         command=dict(name="reward",slot=0))
            a.logs.append(dict(a.row,result=dict(receipt=dict(price=0,fundsBefore=5,submitted=True,round=7))))
        a.io_read(PREP)
        self.assertTrue(debit.audit(a.logs,MODE,START+10))
        self.assertEqual(a.logs[-1]["result"]["sourceCommandId"],"alpha")
        a.logs[1]["result"]["receipt"]["price"]=1
        self.assertFalse(debit.audit(a.logs,MODE,START+10))

    def test_quote_or_receipt_mismatch(self):
        a = Session()
        a.model_state["self"]["funds"]=6
        with self.assertRaises(RuntimeError):
            a.buy()
        self.assertEqual(a.inputs,0)
        a = Session()
        a.receipt.update(fundsBefore=6)
        with self.assertRaises(RuntimeError):
            a.buy()
        self.assertEqual((a.inputs,a.saves),(1,1))

    def test_orphan_duplicate_late_and_mutated_proof(self):
        a = Session().buy()
        a.io_read(PREP)
        order,proof = a.logs
        for rows in ([order],[proof],[order,proof,proof],[order,proof,order,proof],
                     [order,dict(round=7,decision="prep",t=START+2),proof],
                     [order,dict(round=7,decision="starting battle",t=START+2),proof],
                     [order,dict(proof,t=START)],[order,dict(proof,round=8)]):
            self.assertFalse(debit.audit(rows,MODE,START+10))
        for k,v in dict(fundsAfter=4,slot=False,sourceCommandId="x",reads=3,modeId="m",stageId="s",
                        id="z",sold=1,rewardInterposed=True,shopLevel=4,price=0).items():
            bad = dict(proof,result=dict(proof["result"],**{k:v}))
            self.assertFalse(debit.audit([order,bad],MODE,START+10))


if __name__=="__main__":
    unittest.main()
