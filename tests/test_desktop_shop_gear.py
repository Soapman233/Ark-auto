"""Receipt-level tests with a synthetic catalog, no engine or game required."""
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_desktop_shop_elite import build, purchase, complete, hit, readout, BASE, GOLD, MODE, START, debit
import desktop_shop_gear as gear


def item(ident):
    if ident=="lens":
        return dict(itemType="EQUIP",mergeable=True,upgradeNum=2,upgradeChessId="scope")
    return dict(itemType="EQUIP",isGolden=ident=="scope")


def equipped(*,prior=(),carry=(("lens",),()),board=False):
    a=build(board=board)
    a.track.gd=a.gd
    a.gd.item=item
    a.gd.chess=lambda key:{}
    for i,src in enumerate(a.track.merge_chess_sources(BASE)):
        src["piece"].uid=i+1
        src["piece"].items=[NS(id=k) for k in carry[i]]
    for state in (a.model_state,a.row["state"]):
        me=state["self"]
        for i,ids in enumerate(carry):
            (me["board"][i] if board else me["hand"][6+i])["items"]=list(ids)
        for i,k in enumerate(prior):
            me["temp"][i]=dict(kind="item",id=k,uid=i+30)
    return a


def scanned(*items,board=False):
    data=(readout(board=[dict(row=9,col=9,id=GOLD,candidateIds=[GOLD],source="details")])
          if board else readout(hit()))
    data["temp"]=[dict(screenSlot=i,status="empty",id=None,candidateIds=[],source="rack_occupancy")
                  for i in range(5)]
    for i,k in enumerate(items):
        data["temp"][i]=dict(screenSlot=i,status="occupied",id=k,candidateIds=[k])
    return data


def valid(rows):
    return debit.audit(rows,MODE,START+10,require_gear=True)


class GearTests(unittest.TestCase):
    def test_board_and_hand_keep_old_rack_and_observe_returns_in_any_order(self):
        for board in (True,False):
            a=purchase(equipped(board=board,prior=("scope",),carry=(("lens",),("cap",))))
            self.assertIn("temp",a.state.dirty_areas)
            raw=scanned("lens","scope","cap",board=board)
            raw["temp"].reverse()
            out=complete(a,raw)
            self.assertEqual(out["purchaseElite"]["rack"],["lens","scope","cap",None,None])
            self.assertTrue(valid(a.logs))
            debit.require_clear(a)

    def test_missing_extra_and_replaced_items_do_not_clear_order(self):
        for items in [(),("cap",),("lens",),("cap","wrong"),("cap","lens","extra")]:
            a=purchase(equipped(prior=("cap",)))
            with self.assertRaisesRegex(RuntimeError,gear.ERROR):
                complete(a,scanned(*items))
            self.assertEqual(a.commits,0)
            self.assertIn("temp",a.state.dirty_areas)
            self.assertFalse(valid(a.logs))
            with self.assertRaises(RuntimeError):
                debit.require_clear(a)

    def test_full_prior_row_only_fits_if_upgrade_is_verified(self):
        other=("one","two","three","four")
        a=equipped(prior=other+("five",))
        with self.assertRaisesRegex(RuntimeError,gear.BEFORE):
            purchase(a)
        self.assertEqual(a.inputs,0)
        for wrong in ("lens","fake"):
            a=purchase(equipped(prior=other+("lens",)))
            with self.assertRaisesRegex(RuntimeError,gear.ERROR):
                complete(a,scanned(*other,wrong))
            self.assertEqual(a.commits,0)
        a=purchase(equipped(prior=other+("lens",)))
        complete(a,scanned(*other,"scope"))
        with patch.object(gear,"_upgrade",return_value="scope"):
            self.assertTrue(valid(a.logs))
        with patch.object(gear,"_upgrade",return_value=None):
            self.assertFalse(valid(a.logs))

    def test_partial_or_ambiguous_scan_stops_before_reconciliation(self):
        cases=[dict(scanned("lens"),rackSlots=[0]),dict(scanned("lens"),temp=None)]
        partial=scanned("lens")
        partial["temp"].pop()
        cases.append(partial)
        for i,changes in [(1,dict(screenSlot=3)),(2,dict(status="unknown")),(2,dict(screenSlot=True)),
                          (1,dict(candidateIds=["lens"])),(0,dict(candidateIds=["lens","scope"])),
                          (0,dict(id=None)),(0,dict(source="prediction"))]:
            raw=scanned("lens")
            raw["temp"][i].update(changes)
            cases.append(raw)
        for raw in cases:
            a=purchase(equipped())
            with self.assertRaisesRegex(RuntimeError,gear.ERROR):
                complete(a,raw)
            self.assertEqual(a.commits,0)

    def test_source_or_record_drift(self):
        for rec in ("row","source"):
            a=equipped()
            if rec=="row":
                a.row["state"]["self"]["hand"][6]["items"]=[]
            else:
                a.track.merge_chess_sources(BASE)[0]["piece"].items=[]
            with self.assertRaises(RuntimeError):
                purchase(a)
            self.assertEqual(a.inputs,0)
        a=purchase(equipped())
        a.model_state["self"]["hand"][6]["items"]=["another"]
        with self.assertRaises(RuntimeError):
            complete(a,scanned("lens"))
        self.assertEqual(a.commits,0)

    def test_ledger_rollback_if_native_assignment_disagrees(self):
        a=purchase(equipped())
        original=deepcopy(a.track.to_screen())
        with self.assertRaisesRegex(RuntimeError,gear.ERROR):
            complete(a,scanned("lens"),omit_rack=True)
        self.assertEqual(a.track.to_screen(),original)
        self.assertNotIn("purchaseElite",a.logs[-1]["result"])
        self.assertIn("temp",a.state.dirty_areas)

    def test_replay_reconstructs_equipment_from_purchase_state(self):
        a=purchase(equipped())
        complete(a,scanned("lens"))
        self.assertTrue(valid(a.logs))
        for what in ("delete","extra","alter","read","slot","prior"):
            logs=deepcopy(a.logs)
            end=logs[-1]["result"]
            q=end["purchaseElite"]
            if what=="delete":
                del q["rack"]
                self.assertTrue(debit.audit(logs,MODE,START+10,require_elite=True))
            elif what=="extra":
                q["rack"][1]="lens"
            elif what=="alter":
                q["rack"][0]="other"
            elif what=="read":
                del end["reads"]["temp"]
            elif what=="slot":
                end["rackSlots"]=[0]
            else:
                logs[0]["state"]["self"]["hand"][6]["items"]=[]
            self.assertFalse(valid(logs))

    def test_direct_gift_cannot_stand_in_for_a_missing_item(self):
        for kind in ("SERVER_POOL_EQUIP","SERVER_GAIN_EQUIP"):
            a=equipped()
            a.gd.chess=lambda key:dict(garrisonIds=["gift"])
            a.gd.garrison=lambda key:dict(eventType="SERVER_GAIN",effectType=kind)
            with self.assertRaisesRegex(RuntimeError,"赠装"):
                purchase(a)
            self.assertEqual(a.inputs,0)

    def test_unrelated_merge_has_no_rack_requirement(self):
        a=purchase(build())
        complete(a,readout(hit()))
        self.assertTrue(valid(a.logs))
        a.logs[-1]["result"]["purchaseElite"]["rack"]=[None]*5
        self.assertFalse(valid(a.logs))


if __name__=="__main__":
    unittest.main()
