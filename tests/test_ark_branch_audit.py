"""Entirely synthetic. No replay files, model weights or clients required."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_branch_audit as audit


def make_pair(*, legacy=False, free_buy=False, end=False, late=False):
    """One R2 offer, one R14 purchase. In split mode they control different arms."""
    def event(r, arm):
        offer = r == 2
        kind = "offer" if offer else "buy"
        required = 39 if offer else 38.1
        left = required - (1 if late and offer else 0)
        action = dict(kind=kind, idx=0)
        old = dict(kind="offer", idx=1) if offer else dict(kind="end" if end else "refresh")
        price = 0 if offer or free_buy else 2
        cards = [dict(id=c, sold=False, kind="chess", price=price) for c in ("a", "b")]
        shop = dict(slots=cards, rewardPhase=offer, rewardOffer=dict(slots=deepcopy(cards)) if offer else None,
                    refreshPrice=1)
        me = dict(hand=[None], board=[], temp=[], shop=shop, bonds=[], playerId="ai_0", bandId="band_bonus",
                  funds=4, lp=12)
        state = dict(config=dict(modeId=audit.ABYSS, difficulty="ABYSS", bossRound=14, lastRound=14, hiddenRound=15),
                     match=dict(round=r, stageId="map", bossId="enemy", disabledBonds=[], drawnDisabledBonds=[]),
                     self=me)
        if left < required:
            reason = ["insufficient_time"]
        elif arm == "base":
            reason = ["control"]
        elif arm not in (kind, "guided"):
            reason = ["other_arm"]
        elif arm == "buy" and not price:
            reason = ["outside_price_scope"]
        else:
            reason = []
        chosen = old if reason else action
        is_end = chosen["kind"] == "end"
        slot, hand = None, [None]
        cost = 0 if is_end else 1
        if chosen["kind"] in ("buy", "offer"):
            card = cards[chosen["idx"]]
            slot = dict(id=card["id"], kind="chess", soldBefore=False, soldAfter=True, price=price)
            hand = [dict(uid=3, kind="chess", id=card["id"])]
            cost = price
        tx = dict(action=deepcopy(chosen), round=r, decision=r, fundsBefore=4, fundsAfter=4-cost, delta=-cost,
                  slot=slot, handAfter=hand, shopSoldAfter=[chosen["kind"]=="buy", False], offersAfter=0,
                  source="end" if is_end else "C.apply", ok=None if is_end else True)
        e = dict(round=r, decision=r, action=action, original=old, selected=chosen, proposal=kind, name="a",
                 boss=not offer, eligible=left>=required, adopted=not reason, reasons=reason, receipt=tx,
                 required=required, fixture=dict(state=state, priorLp=12, left=left))
        if not legacy:
            e.update(price=price, originalPrice=0 if offer else None)
        return e

    def trajectory(arm):
        events = [event(r, arm) for r in (2,14)]
        rounds = []
        for r in range(1,15):
            ev = next((e for e in events if e["round"] == r), None)
            selection = dict(choices=1, skip={} if ev else {"none":1}, cutoffs=0, eligible=bool(ev and ev["eligible"]))
            rounds.append(dict(round=r, selection=selection, formed=False, cores=0, layers=0, lp=12, lpLost=0, leaks=0))
        return dict(rounds=rounds, events=events, decisions=14, skipCounts={"none":12}, cutoffs=0, stale=0,
                    lateAttempts=int(late), alive=True, hidden=False, hiddenReached=False, win=True, passed=14,
                    seatRounds=14, life=12, lpLost=0, leaks=0, formed=False, ever=False, peak=0, target=0, cores=0)
    base = trajectory("base")
    alt = trajectory("guided") if legacy else {k:trajectory(k) for k in ("buy","offer")}
    opening = dict(modeId=audit.ABYSS, bands=["band_bonus","a","b","c"], stage="map", boss="enemy",
                   disabled=[], staticOff=[])
    return dict(opening=opening, base=base, replay=deepcopy(base), guided=alt, replayOk=True, style="test",
                version="act3autochess@V3_1_1", mode=audit.ABYSS, band="band_bonus")


class BranchAuditTests(unittest.TestCase):
    def test_first_true_intervention_and_noop(self):
        p = make_pair()
        self.assertEqual(audit.audit_pair(p, branch="paid")["round"], 14)
        self.assertEqual(audit.audit_pair(p, branch="offer")["round"], 2)
        self.assertEqual(audit.audit_pair(make_pair(legacy=True))["round"], 2)
        self.assertFalse(audit.audit_pair(make_pair(late=True), branch="offer")["eligible"])
        noop = make_pair(free_buy=True)
        self.assertIsNone(audit.paired_input(noop, audit.ABYSS, self.fail, branch="buy"))
        noop["guided"]["buy"]["life"] -= 1
        with self.assertRaises(ValueError):
            audit.audit_pair(noop, branch="buy")

    def test_prefix_is_not_just_the_switch(self):
        for edit in (lambda a:a["rounds"][0].update(lp=10),
                     lambda a:a["events"][0]["fixture"].update(left=41),
                     lambda a:a["events"][0].update(reasons=["control"]),
                     lambda a:a["events"][1]["fixture"].update(left=50),
                     lambda a:a["rounds"][1]["selection"].update(eligible=False),
                     lambda a:a["events"][1].update(decision=2)):
            p = make_pair()
            edit(p["guided"]["buy"])
            with self.assertRaises(ValueError):
                audit.audit_pair(p, branch="buy")

    def test_boss_and_deadline_derived_independently(self):
        for change in ("boss", "upper", "below", "config", "price", "out_of_scope", "negative"):
            p = make_pair()
            for a in (p["base"],p["replay"],p["guided"]["buy"]):
                e = a["events"][1]
                if change=="boss": e.update(boss=False, required=24.1)
                if change=="upper": e["fixture"]["left"]=196
                if change=="below": e["fixture"]["left"]=38.099
                if change=="config": e["fixture"]["state"]["config"]["bossRound"]=15
                if change=="price": e["price"]=1
                if change=="out_of_scope": e["originalPrice"]=0
                if change=="negative": e["action"]["idx"]=-1
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit.audit_pair(p, branch="buy")

    def test_wrong_receipt_rejected_on_either_surface(self):
        for branch,idx in (("buy",1),("offer",0)):
            for edit in (lambda t:t.update(source="end"), lambda t:t.update(ok=False),
                         lambda t:t.update(decision=3), lambda t:t.update(round=3),
                         lambda t:t["slot"].update(soldAfter=False), lambda t:t["slot"].update(id="b"),
                         lambda t:t.update(handAfter=[None]), lambda t:t["handAfter"][0].update(id="b"),
                         lambda t:t.update(delta=-1, fundsAfter=3), lambda t:t.update(shopSoldAfter=[True,True])):
                p = make_pair()
                edit(p["guided"][branch]["events"][idx]["receipt"])
                with self.assertRaises(ValueError):
                    audit.audit_pair(p, branch=branch)

    def test_end_and_settlement(self):
        p = make_pair(end=True)
        audit.audit_pair(p, branch="buy")
        for a in (p["base"],p["replay"]):
            a["events"][1]["receipt"].update(ok=True,source="C.apply")
        with self.assertRaises(ValueError):
            audit.audit_pair(p, branch="buy")
        for edits in (dict(passed=13),dict(hidden=True),dict(hiddenReached=True),dict(ever=True),
                      dict(seatRounds=15),dict(formed=True),dict(peak=3),dict(stale=1)):
            p = make_pair()
            p["guided"]["buy"].update(**edits)
            with self.assertRaises(ValueError):
                audit.audit_pair(p, branch="buy")

    def test_no_future_field_in_projection(self):
        p = make_pair()
        for a in (p["base"],p["replay"],p["guided"]["offer"]):
            e = a["events"][0]
            e["fixture"]["state"]["self"]["win"]=True
            e["fixture"]["state"]["self"]["shop"]["slots"][0]["future"]=1
            e["fixture"]["later"]=2
        p["guided"]["offer"].update(win=False,passed=13,seatRounds=13,life=0)
        def extract(style, e):
            self.assertFalse({"selected","decision","receipt","adopted","seed"} & set(e))
            self.assertNotIn("later",e["fixture"])
            me = e["fixture"]["state"]["self"]
            self.assertNotIn("win",me)
            self.assertNotIn("future",me["shop"]["slots"][0])
            return {"round":float(e["round"])}
        self.assertEqual(audit.paired_input(p,audit.ABYSS,extract,branch="offer"),{"round":2.})


if __name__ == "__main__":
    unittest.main()
