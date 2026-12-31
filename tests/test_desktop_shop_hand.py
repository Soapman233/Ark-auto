"""Offline checks for paid operator gains on the two sides of a shop click."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT))/"tools"),str(ROOT/"tests")]
from test_desktop_shop_debit import Session, Native, PREP, MODE, START, frame, after, match
import desktop_shop_debit as debit


def audit(rows):
    return debit.audit(rows,MODE,START+10,require_hand=True)


def prior(session,slot=8,operator="A"):
    for state in (session.row["state"],session.model_state):
        state["self"]["hand"][slot] = dict(kind="chess",uid=4,id=operator)


class HandTests(unittest.TestCase):
    def setUp(self):
        self.read = self.enterContext(patch("desktop_shop_hand.source_slot",side_effect=match))

    def test_old_and_new_evidence_and_equipment(self):
        for item in (True,False):
            a = Session(item=item).buy()
            a.io_read(PREP)
            self.assertTrue(audit(a.logs))
            if item:
                self.read.assert_not_called()
                continue
            self.assertEqual(self.read.call_count,2)
            self.assertEqual(a.logs[-1]["result"].pop("hand")["uid"],10)
            self.assertTrue(debit.audit(a.logs,MODE,START+10))
            self.assertFalse(audit(a.logs))

    def test_preclick_conflict_never_submits(self):
        for invalid in ("slot","occupied","candidate","shape","ledger","missing","track"):
            a = Session()
            if invalid=="slot": a.before.hit["screenSlot"]=8
            if invalid=="occupied": a.before=frame("occupied","A")
            if invalid=="candidate": a.before.hit["candidateIds"]=["A"]
            if invalid=="shape": a.before.shape=(360,640,3)
            if invalid=="ledger": a.row["state"]["self"]["hand"][8]={}
            if invalid=="missing": a.model_state["self"].pop("hand")
            if invalid=="track": a.track._handslot=lambda kind:8
            with self.subTest(invalid=invalid),self.assertRaises(RuntimeError):
                a.buy()
            self.assertEqual(a.inputs,0)

    def test_weak_wrong_slot_and_empty_get_one_passive_retry(self):
        for fields in (dict(id="B"),dict(screenSlot=8),dict(confidence=.799),dict(confidence=float("nan")),
                       dict(source="track"),dict(status="empty"),dict(candidateIds=["A","B"]),dict(id="A_b")):
            a = Session().buy()
            bad = frame("occupied","A")
            bad.hit.update(fields)
            a.images = [bad,deepcopy(bad)]
            a.frames.append(after())
            with self.subTest(fields=fields),self.assertRaises(RuntimeError):
                a.io_read(PREP)
            self.assertEqual((a.reads,a.inputs,len(a.logs)),(2,1,1))
            self.assertIn("hand",a.state.dirty_areas)
            with self.assertRaises(RuntimeError):
                a.io_ready()

    def test_delayed_pass_or_no_time(self):
        for tight in (False,True):
            a = Session().buy()
            a.images = [frame()]
            a.frames.append(after())
            if tight:
                a.deadline = perf_counter()+8
                with self.assertRaises(RuntimeError):
                    a.io_read(PREP)
                self.assertEqual(a.reads,1)
            else:
                self.assertEqual(a.io_read(PREP),2)
                self.assertTrue(audit(a.logs))
            self.assertEqual(a.inputs,1)

    def test_same_name_requires_both_slots_before_and_after(self):
        for keep in (True,False):
            a = Session()
            prior(a)
            def check(reader,image,index,*,view):
                if index==9:
                    return match(reader,image,index,view=view)
                return dict(frame("occupied","A").hit,screenSlot=8) if keep or image is a.before else None
            self.read.side_effect = check
            a.buy()
            a.frames.append(after())
            if keep:
                a.io_read(PREP)
                self.assertTrue(audit(a.logs))
                a.logs[-1]["result"]["hand"]["priorSlots"]=[]
                self.assertFalse(audit(a.logs))
            else:
                with self.assertRaises(RuntimeError):
                    a.io_read(PREP)

    def test_wrong_binding_stale_frame_and_lost_clock(self):
        for invalid in ("stale","view","reader","uid","swap","deadline"):
            a = Session().buy()
            if invalid=="stale": a.images=[a.before]
            if invalid=="view": a.on_read=lambda:setattr(a.reader,"preparation_frame",({},frame()))
            if invalid=="reader": a.reader=NS()
            if invalid=="uid": a.gain.uid=7
            def change(reader,image,index,*,view):
                if invalid=="swap": reader.preparation_frame=(a.observed,frame())
                if invalid=="deadline": a.deadline=perf_counter()-1
                return match(reader,image,index,view=view)
            self.read.side_effect=change
            with self.subTest(invalid=invalid),self.assertRaises(RuntimeError):
                a.io_read(PREP)
            self.assertEqual((a.reads,a.inputs,a.saves),(1,1,1))
            self.read.side_effect=match

    def test_uid_reuse_and_mutated_audit_proofs(self):
        a = Session()
        prior(a,operator="B")
        a.gain.uid = 4
        with self.assertRaises(RuntimeError):
            a.buy()
        self.assertEqual(a.inputs,1)
        a = Session()
        prior(a,operator="B")
        a.buy().io_read(PREP)
        self.assertTrue(audit(a.logs))
        for k,v in dict(route="merge",uid=4,slot=8,id="B",upgraded=True,emptyBefore=1,confidence=.79).items():
            rows = deepcopy(a.logs)
            rows[-1]["result"]["hand"][k]=v
            self.assertFalse(audit(rows))

    def merged(self):
        a = Session()
        prior(a)
        a.track.merge_chess_sources=lambda op:[NS()]
        a.buy().io_read(PREP)
        self.assertFalse(audit(a.logs))
        return a

    def test_merge_requires_applied_scan_before_next_input(self):
        a = self.merged()
        self.read.assert_not_called()
        for fn in (a.io_decide,a.io_ready,a.io_refresh,a.io_sell,a.io_move,a.io_buy):
            with self.assertRaises(RuntimeError):
                fn()
        def scan(*args,**kwargs):
            a.state.dirty_areas.clear()
            a.state.holdings_round=7
            a.facts={"holdingsApplied":True}
            return dict(reads=dict(hand="uncertain change in this area"))
        with patch.object(Native,"refresh_holdings",scan,create=True):
            result = a.refresh_holdings(a.observed,{})
        debit.require_clear(a)
        a.log(dict(screen="preparation",round=7,decision="holdings refresh",result=result))
        self.assertTrue(audit(a.logs))
        self.assertFalse(audit(a.logs+[a.logs[-1]]))
        for k,v in dict(purchaseHand="b",reads={},applied=False).items():
            rows=deepcopy(a.logs)
            rows[-1]["result"][k]=v
            self.assertFalse(audit(rows))

    def test_hidden_queue_full_hand_and_upgrade_require_rescan(self):
        for route in ("uncertain","queue","upgrade"):
            a = Session()
            if route in ("queue","uncertain"):
                # Hidden duplicates can trigger a merge without a visible copy.
                a.track.merge_chess_sources=lambda op:[NS(area="temp")]
            if route=="queue":
                a.track._handslot=lambda kind:-1
                for i in range(10):
                    for state in (a.row["state"],a.model_state):
                        state["self"]["hand"][i]=dict(kind="chess",uid=i+1,id="C")
            if route=="uncertain":
                actual=deepcopy(a.model_state)
                actual["self"]["temp"].append(dict(kind="item",uid=17,id="X"))
                a.track.to_screen=lambda **kw:actual
            if route=="upgrade":
                a.tactic_chess_purchase=lambda op:"A_b"
            a.buy().io_read(PREP)
            proof=a.logs[-1]["result"]["hand"]
            self.assertEqual(proof,dict(route=route))
            self.assertFalse(audit(a.logs))
            if route!="upgrade":
                a.log(dict(screen="preparation",round=7,decision="holdings refresh",
                           result=dict(reads=dict(hand="dirty"),purchaseHand="alpha")))
                self.assertTrue(audit(a.logs))
            with self.assertRaises(RuntimeError):
                a.io_decide()

    def test_scan_clock_guard_and_unresolved_inventory(self):
        for invalid in ("clock","time","round","actions","unapplied"):
            a = self.merged()
            if invalid=="clock": a.clock=object()
            if invalid=="time": a.deadline=perf_counter()+5
            if invalid=="round": a.state.round=9
            if invalid=="actions": a.state.actions+=1
            with patch.object(Native,"refresh_holdings",return_value={"applied":False},create=True) as scan:
                if invalid=="unapplied":
                    a.refresh_holdings(a.observed,{})
                else:
                    with self.assertRaises(RuntimeError):
                        a.refresh_holdings(a.observed,{})
                    scan.assert_not_called()
                with self.assertRaises(RuntimeError):
                    a.io_decide()


if __name__=="__main__":
    unittest.main()
