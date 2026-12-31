"""Paid merge regression tests. No private runtime, inputs or game files required."""
from contextlib import contextmanager
from copy import deepcopy
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT))/"tools"), str(ROOT/"tests")]
from test_desktop_shop_debit import Session, Native, MODE, START, PREP
import desktop_shop_debit as debit
import desktop_shop_elite as elite

BASE = "chess_char_3_16_a"
PAIR = "chess_char_2_18_a"
GOLD = BASE[:-2]+"_b"


def valid(rows):
    return debit.audit(rows,MODE,START+10,require_elite=True)


def build(*,base=BASE,board=False,upgrade=False,old=None):
    a = Session()
    a.gd.golden_id_of = lambda key:key[:-2]+"_b"
    a.gd.merge_count = lambda key:2 if key==PAIR else 3
    a.receipt["id"] = base
    sources = []
    if upgrade:
        a.tactic_chess_purchase = a.gd.golden_id_of
    else:
        for i in range(a.gd.merge_count(base)-1):
            area = "board" if board else "hand"
            sources.append(dict(area=area,piece=NS(id=base)))
    a.track.merge_chess_sources = lambda op:sources
    for state in (a.observed,a.model_state,a.row["state"]):
        own=state["self"]
        own["shop"]["slots"][0]["id"]=base
        if state is a.observed:
            continue
        for i,loc in enumerate(sources):
            piece = dict(id=base,uid=i+1,kind="chess")
            if board:
                own["board"].append(dict(piece,row=9,col=8+i))
            else:
                own["hand"][6+i]=piece
        if old:
            own["hand"][5]=dict(kind="chess",id=old,uid=7)
    a.track._handslot = lambda kind:9
    a.gain.id = a.gd.golden_id_of(base)
    return a


def hit(slot=9,operator=GOLD,source="bench"):
    return dict(screenSlot=slot,id=operator,kind="chess",candidateIds=[operator],
                confidence=.94,status="occupied",source=source)


def readout(*rows,board=None):
    hand = [dict(screenSlot=i,status="empty",id=None,candidateIds=[]) for i in range(10)]
    for row in rows:
        hand[row["screenSlot"]]=row
    return dict(round=7,stageId="map",funds=5,hand=hand,board=board,
                boardSource="screen" if board is not None else "track")


@contextmanager
def engine(a,raw,*,before=None,applied=True,wrong_commit=False,omit_rack=False):
    a.commits=0
    class Expanded:
        def io_shop_frame(self):
            self.facts={"frameComplete":True}
    class Bare:
        def consume_hand(self,scan):
            self.filtered=scan
    def reconcile(track,scan,**kwargs):
        a.commits+=1
        if applied:
            after = deepcopy(a.model_state)
            own = after["self"]
            own["hand"] = [p if p["status"]=="occupied" else None for p in scan["hand"]]
            if scan["board"] is not None:
                own["board"] = scan["board"]
            if scan.get("temp") is not None and not omit_rack:
                own["temp"] = [dict(p,kind="item") if p["status"]=="occupied" else None
                               for p in sorted(scan["temp"],key=lambda p:p["screenSlot"])]
            if wrong_commit:
                own["hand"]=[None]*10
            track.to_screen = lambda **kw:after
        return dict(applied=applied)
    module=NS(HoldingsRead=Expanded,reconcile_holdings=reconcile,set_shop_open=lambda *a:None)
    fake=NS(holdings=module,hand=NS(HandRead=Bare,run_task=lambda *a:None))
    existing=(module.reconcile_holdings,Expanded.io_shop_frame,Bare.consume_hand)
    def refresh(*args,**kwargs):
        if before:
            before(module,Expanded,Bare)
        rec=module.reconcile_holdings(a.track,raw,deploy_cap=8)
        if rec["applied"]:
            a.state.dirty_areas.clear()
            a.state.holdings_round=7
            a.facts={"holdingsApplied":True}
        reads={"hand":"dirty"}
        if raw.get("board") is not None:
            reads["board"]="dirty"
        if raw.get("temp") is not None:
            reads["temp"]="dirty"
        return dict(reads=reads,boardSource=raw["boardSource"],**rec)
    with patch.dict(sys.modules,{"harness.screen":fake}),patch.object(Native,"refresh_holdings",refresh,create=True):
        try:
            yield module
        finally:
            assert (module.reconcile_holdings,Expanded.io_shop_frame,Bare.consume_hand)==existing


def purchase(a):
    a.buy().io_read(PREP)
    return a


def complete(a,raw,**kwargs):
    with engine(a,raw,**kwargs):
        result=a.refresh_holdings(a.observed,{})
    a.log(dict(screen="preparation",round=7,decision="holdings refresh",result=result))
    return result


class EliteTests(unittest.TestCase):
    def test_hand_merge_upgrade_and_two_copy_rule(self):
        for base,upgrade in ((BASE,False),(PAIR,False),(BASE,True)):
            a=purchase(build(base=base,upgrade=upgrade))
            result=complete(a,readout(hit(operator=a.gain.id)))
            self.assertEqual(result["purchaseElite"]["ordinary"]["hand"],0)
            self.assertTrue(valid(a.logs))
            debit.require_clear(a)

    def test_no_mutation_for_empty_demoted_or_unproven(self):
        cases=[readout(),readout(hit(operator=BASE)),readout(hit(),hit(7,BASE)),
               readout(hit(source="review")),readout(hit(source="details+bench")),
               readout(dict(hit(),candidateIds=[GOLD,BASE])),readout(dict(hit(),confidence=.7)),
               dict(readout(hit()),round=8),dict(readout(hit()),stageId="another"),
               dict(readout(hit()),funds=6),readout(hit(),hit(8))]
        for raw in cases:
            a=purchase(build())
            with self.assertRaises(RuntimeError):
                complete(a,raw)
            self.assertEqual(a.commits,0)
            self.assertIn("hand",a.state.dirty_areas)
            with self.assertRaises(RuntimeError):
                a.io_ready()
            self.assertFalse(valid(a.logs))

    def test_existing_elite_and_other_elites_are_not_consumed(self):
        for old in (GOLD,"other_b"):
            a=purchase(build(old=old))
            with self.assertRaises(RuntimeError):
                complete(a,readout(hit()))
            self.assertEqual(a.commits,0)
            a=purchase(build(old=old))
            complete(a,readout(hit(5,old),hit()))
            self.assertTrue(valid(a.logs))

    def test_board_accepts_relocated_merge_but_not_hand_only(self):
        a=purchase(build(board=True))
        self.assertIn("board",a.state.dirty_areas)
        with self.assertRaises(RuntimeError):
            complete(a,readout(hit()))
        self.assertEqual(a.commits,0)
        a=purchase(build(board=True))
        tile=dict(row=9,col=9,id=GOLD,candidateIds=[GOLD],source="details")
        result=complete(a,readout(board=[tile]))
        self.assertTrue(valid(a.logs))
        self.assertEqual(result["purchaseElite"]["seen"],[dict(row=9,col=9,source="details")])

    def test_conflicting_variant_uses_one_native_detail_only_with_budget(self):
        normal=hit(operator=BASE)
        a=purchase(build())
        def before(module,expanded,bare):
            request=expanded()
            request.reader=a.reader
            request.hand={"slots":[normal]}
            request.io_shop_frame()
            self.assertFalse(request.facts["frameComplete"])
            check=bare()
            check.recognition=NS(reader=a.reader)
            check.selected=[9]
            check.summons=()
            scan=dict(hud=dict(round=7,funds=5,stageId="map"),empty=[0,9],bench=[normal],variants=[normal])
            check.consume_hand(scan)
            self.assertEqual(check.filtered["empty"],[0])
            self.assertFalse(check.filtered["bench"] or check.filtered["variants"])
            self.assertEqual(scan["bench"],[normal])
        with patch.object(elite,"_restored") as restored:
            result=complete(a,readout(hit(source="details")),before=before)
            restored.assert_called_once()
        self.assertEqual(result["purchaseElite"]["detailSlot"],9)
        self.assertTrue(valid(a.logs))
        for limit in (15,50):
            a=purchase(build())
            a.deadline=perf_counter()+limit
            with self.assertRaises(RuntimeError):
                complete(a,readout(hit()),before=before)
            self.assertEqual(a.commits,0)

    def test_rescan_must_apply_to_correct_track(self):
        a=purchase(build())
        with self.assertRaises(RuntimeError):
            complete(a,readout(hit()),wrong_commit=True)
        with self.assertRaises(RuntimeError):
            debit.require_clear(a)
        a=purchase(build())
        self.assertFalse(complete(a,readout(hit()),applied=False)["applied"])
        with self.assertRaises(RuntimeError):
            a.io_ready()

    def test_hidden_refill_and_full_tactic_block_before_input(self):
        for case in ("source","refill","full"):
            a=build(upgrade=case=="full")
            if case=="source":
                a.track.merge_chess_sources=lambda op:[dict(area="temp",piece=NS(id=op))]*2
            elif case=="refill":
                actual=deepcopy(a.model_state)
                actual["self"]["temp"].append(dict(kind="chess",uid=51,id="unrelated_a"))
                a.track.to_screen=lambda **kwargs:actual
            else:
                for view in (a.model_state,a.row["state"]):
                    view["self"]["hand"]=[dict(id="B",kind="chess",uid=i+1) for i in range(10)]
                a.track._handslot=lambda kind:-1
            with self.subTest(case=case),self.assertRaisesRegex(RuntimeError,"隐藏"):
                a.buy()
            self.assertEqual(a.inputs,0)

    def test_excess_normal_details_still_fail_and_restore_is_required(self):
        for outcome in ("ordinary","missing","failed","stale"):
            a=purchase(build())
            def before(module,expanded,bare):
                request=expanded()
                request.reader=a.reader
                request.hand={"slots":[hit(operator=BASE)]}
                request.io_shop_frame()
            raw = readout(hit(operator=BASE)) if outcome=="ordinary" else readout(hit())
            with patch.object(elite,"_restored",side_effect=RuntimeError("view")):
                if outcome=="missing":
                    raw=readout()
                if outcome=="stale":
                    a.observed=deepcopy(a.observed)
                with self.assertRaises(RuntimeError):
                    complete(a,raw,before=before)
            self.assertEqual(a.commits,0)
            self.assertTrue(a.state.dirty_areas)

    def test_clock_cannot_rebound_or_consume_ready_window(self):
        for value in ("35","15","3","-1",None,"４０","90"):
            a=purchase(build())
            a.gd.mode={"rounds":{"7":{"prepTime":60}}}
            ticket=a._debit_scan
            with patch("desktop_recovery._joint_mode"):
                def observe(text):
                    elite._hud(a,ticket,NS(text=lambda *args,**kw:text),9)
                observe("34")
                deadline=ticket.hand.gain.hud_deadline
                observe("34")
                self.assertEqual(deadline,ticket.hand.gain.hud_deadline)
                for node in ("Hand.ScanBare","Hand.Inspect"):
                    override=elite._passive(a,ticket,node,{"Other":{"keep":True}})
                    self.assertEqual(override["Other"],dict(keep=True))
                    self.assertNotIn("FoldShop",str(override))
                    self.assertNotIn("JumpBack",str(override))
                with self.assertRaises(RuntimeError):
                    observe(value)

    def test_replay_needs_bound_delta_and_unique_locations(self):
        a=purchase(build(old=GOLD))
        complete(a,readout(hit(4),hit()))
        self.assertTrue(valid(a.logs))
        for k,v in dict(id=BASE,area="board",seen=[],ordinary={"hand":True},detailSlot=9).items():
            rows=deepcopy(a.logs)
            rows[-1]["result"]["purchaseElite"][k]=v
            self.assertFalse(valid(rows))
        for k,v in dict(before=0,hand=1,hidden=1,board=1,id=BASE).items():
            rows=deepcopy(a.logs)
            rows[-2]["result"]["hand"]["elite"][k]=v
            self.assertFalse(valid(rows))
        rows=deepcopy(a.logs)
        rows[-1]["result"]["purchaseElite"]["seen"][0]["slot"]=9
        self.assertFalse(valid(rows))
        rows[-2]["result"]["hand"].pop("elite")
        rows[-1]["result"].pop("purchaseElite")
        self.assertFalse(valid(rows))
        self.assertTrue(debit.audit(rows,MODE,START+10,require_hand=True))


if __name__=="__main__":
    unittest.main()
