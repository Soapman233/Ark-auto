"""Sale and redeployment budgets, synthetic same-turn choices only."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT))/"tools"),str(ROOT/"tests")]
from desktop_replacement import _original, _quote_matches, _ranking, _resolved, undo_count
import desktop_replacement as fill
from desktop_resolution import JointClock
from test_desktop_roster_window import roster, Offline, piece, Prediction


def offer(price=5, **kwargs):
    return dict(dict(kind="chess", id="new", sold=False, price=price), **kwargs)


def store(pc=False, *, credit=2, rnd=7):
    live = Offline(pc)
    live.state.round = rnd
    live.backend.turn = (0, rnd)
    live.backend.counts = dict(buys=6, sells=3, refreshes=4)
    live.track.gd = NS(sell_price=lambda cid: credit if cid == "unit_2" else 0, base_id_of=lambda cid: cid)
    live.track._completes_chess_merge = lambda cid: cid == "pair"
    own = live.model_state["self"]
    own.update(funds=3, shop=dict(level=1, slots=[None, offer()]), temp=[])
    return live, own


def predict_sale(live):
    """Mirror AlphaBackend's turn reset and speculative increment before the worker veto."""
    backend = live.backend
    if backend.turn != (live.state.game, live.state.round):
        backend.turn = (live.state.game, live.state.round)
        backend.fielded, backend.benched = set(), set()
        backend.counts = dict(buys=0, sells=0, refreshes=0)
    backend.counts["sells"] += 1
    live.command = dict(name="sell", uid=2)
    live.action = 1
    live.row = dict(action="sell", command=live.command, alphaArk=dict(action=dict(kind="sell", uid=2)))


def sale_window(live):
    live.clock.reserve(dict(name="sell", uid=2), 60, rnd=live.state.round,
                       boss=live.state.round in (14, 15), view=live.model_state, track=live.track)
    return live.clock.last_replacement


class ReplacementTests(unittest.TestCase):
    def after_sale(self, pc=False):
        live, own = store(pc)
        own.update(deployField="normal",bandId="band",hand=[piece(3),piece(4),piece(5),None])
        live.sc = object()
        live.state.actions = 10
        sale = sale_window(live)
        view = dict(config=dict(modeId="mode_multi_funny"),match=dict(stageId="map",round=7),self=own)
        prev = dict(state=deepcopy(view), decision="prep", commandId="first", round=7,
                    command=dict(name="sell",uid=2),alphaArk=dict(ok=True,action=dict(kind="sell",uid=2)),
                    replacementWindow=sale,removalClock=dict(node="Board.ClickSell",actionId=1,round=7,
                                                            afterSec=sale["afterSec"]),
                    result=dict(estimated=True,name="sold",stageId="map",row=7,col=2,price=2,
                                before=dict(round=7,funds=3),after=dict(round=7,funds=5)))
        own.update(deployCount=1,board=[piece(1)],funds=5)
        window = dict(source="buy",category="buy",slot=1,id="new",price=5,reserveSec=24.1)
        index = [dict(act=dict(uid=u)) for u in (3,5)]
        catalog = dict(chess={"unit_2":dict(name="sold")})
        def link():
            return fill._sale_link(prev,view,window,index,[4],catalog=catalog)
        return live, prev, view, window, index, link

    def test_funded_sale_preserves_move_budget_and_candidate_order(self):
        for pc in (True,False):
            live, prev, view, window, index, link = self.after_sale(pc)
            self.assertEqual(link(),dict(commandId="first",uid=2,actionId=1,benched=[4]))
            self.assertEqual(fill._chain_limit(24.1,17.2 if pc else 16.5),31.5 if pc else 30.8)
            self.assertEqual(fill._chain_limit(26.1,20.0),36.3)
            index.reverse()
            self.assertIsNone(link())
            index.pop()
            self.assertIsNone(link())

    def test_funded_sale_requires_same_receipt_ledger_and_purchase(self):
        for field, value in (("name","other"),("submitted",False),("price",True),("row",8),("col",1),
                             ("alreadyTracked",True),("stageId","other"),("after",dict(round=7,funds=4))):
            with self.subTest(field=field):
                _, prev, _, _, _, link = self.after_sale()
                prev["result"][field]=value
                self.assertIsNone(link())
        for defect in ("funds","slot","merge","clock","receipt","secondGap","round","wrongSale","changedHand"):
            with self.subTest(defect=defect):
                _,prev,view,window,_,link=self.after_sale()
                if defect=="funds":view["self"]["funds"]=6
                if defect=="slot":view["self"]["shop"]["slots"][1]["price"]=4
                if defect=="merge":window["category"]="buy+merge"
                if defect=="clock":prev["removalClock"]["actionId"]=False
                if defect=="receipt":prev.pop("result")
                if defect=="secondGap":view["self"]["deployCount"]=0
                if defect=="round":view["match"]["round"]=8
                if defect=="wrongSale":prev["command"]["uid"]=1
                if defect=="changedHand":view["self"]["hand"][1]=None
                self.assertIsNone(link())

    def test_sale_proof_is_one_use_and_cannot_cross_session(self):
        fill.observe(NS(),{})
        for defect in (None,"round","game","actions","backend","state","sc","event"):
            live,prev,*_=self.after_sale()
            fill.observe(live,prev)
            if defect in ("round","game","actions"):
                setattr(live.state,defect,getattr(live.state,defect)+1)
            if defect in ("backend","state","sc"):
                setattr(live,defect,deepcopy(getattr(live,defect)))
            if defect=="event":fill.observe(live,dict(decision="stop"))
            self.assertEqual(fill._previous_sale(live),prev if defect is None else None)
            self.assertIsNone(fill._previous_sale(live))

    def price(self, c, own, uid=2, boss=False):
        return c.reserve(dict(name="sell", uid=uid), 60, rnd=14 if boss else 7, boss=boss, view=dict(self=own))

    def test_sale_uses_one_ready_allowance_on_both_devices(self):
        for pc,normal,boss in ((False,23.7,35.7),(True,25.8,37.8)):
            for is_boss,want in ((False,normal),(True,boss)):
                for cap in (2,3):
                    c = JointClock(pc=pc)
                    view = dict(roster(),deployCap=cap)
                    self.assertEqual(self.price(c,view,boss=is_boss),want)
                    w = c.last_replacement
                    self.assertEqual(w["source"],"sell")
                    self.assertEqual(w["readySec"],26 if is_boss else 12)
                    self.assertAlmostEqual(w["firstSec"]+w["afterSec"],want)
                    self.assertEqual(w["buySec"],0)
                    self.assertEqual(w["count"],2)

    def test_no_substitute_allows_time_to_acquire_a_card(self):
        for pc in (True,False):
            c = JointClock(pc=pc)
            self.assertEqual(self.price(c,dict(roster(),hand=[None]*10)),37.9 if pc else 35.8)
            self.assertFalse(c.last_replacement["spare"])
            self.assertEqual(c.last_replacement["buySec"],12.1)

    def test_bonus_and_equipment_costs_are_preserved(self):
        for pc in (True,False):
            own = roster()
            c = JointClock(pc=pc)
            own["board"][1]["items"] = ["equipment"]
            self.assertEqual(self.price(c,own),39 if pc else 36.9)
            own["board"][1]["id"] = "chess_char_3_17_b"
            self.assertEqual(self.price(c,own),58.4 if pc else 57.7)
            self.assertEqual(c._pending[1],"sell+award")

    def test_hands_and_summons_are_not_deployed_chess(self):
        own = roster()
        own["board"].append(dict(kind="token",uid=8,id="summon",ownerUid=2))
        for pc in (True,False):
            c = JointClock(pc=pc)
            self.assertEqual(self.price(c,own),25.8 if pc else 23.7)
            self.assertEqual(self.price(c,own,uid=3),24.9 if pc else 18.2)
            self.assertIsNone(c.last_replacement)
            self.price(c,own,uid=8)
            self.assertIsNone(c.last_replacement)

    def test_no_inferences_from_ambiguous_cards(self):
        for changes in (dict(deployCount=True),dict(canReady=False),dict(deployCap=1),
                        dict(hand=[piece(2),None]),dict(board=[piece(1),piece(1)]),
                        dict(temp=[piece(2)])):
            c = JointClock()
            self.price(c,dict(roster(),**changes))
            self.assertIsNone(c.last_replacement)

    def test_one_decision_does_not_advance_clock_twice(self):
        c = JointClock()
        with patch("desktop_clock.time.perf_counter",side_effect=(0,8,14)):
            c.reserve(dict(name="move"),68,rnd=7,boss=False)
            self.assertEqual(self.price(c,roster()),27.2)
            self.assertEqual(c.last_replacement["moveSec"],8)
            self.assertEqual(list(c._samples["move"]),[8])
            self.assertEqual(c._pending,(7,"sell",60))
            c.reserve(dict(name="ready"),54,rnd=7,boss=False)
            self.assertIsNone(c.last_replacement)
            self.assertEqual(list(c._samples["sell"]),[6])

    def test_canceled_bench_keeps_old_marks_and_active_chess(self):
        for pc in (False,True):
            live = Offline(pc)
            live.model_state["self"]["deployCap"] = 3
            self.assertEqual(live.choose(19),"ready")
            self.assertEqual(live.row["replacementWindow"]["source"],"bench")
            self.assertEqual(live.backend.benched,{12})
            self.assertEqual(live.track.deployed_chess_count(),2)

    # No end-layout engine in this fixture. Let the real clock decide after
    # the independent layout path fails verification.
    @patch("desktop_worker.economy._verified", lambda live: False)
    @patch.object(Prediction, "io_decide", predict_sale)
    def test_full_board_sale_worker_holds_at_limit_only(self):
        for pc, plain, boss in ((False, 23.7, 35.7), (True, 25.8, 37.8)):
            for rnd, base in ((7, plain), (14, boss), (15, boss)):
                for visible in (True, False):
                    limit = round(base + (12.1 if visible else 0), 1)
                    for delta in (-.001, 0, .001):
                        with self.subTest(pc=pc, rnd=rnd, shop=visible, delta=delta):
                            live, own = store(pc, rnd=rnd)
                            if not visible:
                                own.pop("shop")
                            self.assertEqual(live.choose(limit + delta), "sell" if delta > 0 else "ready")
                            w = live.row["replacementWindow"]
                            self.assertEqual("fundedPurchase" in w, visible)
                            self.assertEqual(w["reserveSec"], limit)
                            self.assertEqual(w["readySec"], 12 if rnd == 7 else 26)
                            self.assertEqual(live.backend.counts, dict(buys=6, sells=4 if delta > 0 else 3, refreshes=4))
                            self.assertEqual(live.clock._pending is None, delta <= 0)

    def test_incremental_affordability_and_variable_credits(self):
        for price, credit, needs_budget in ((3, 2, False), (4, 2, True), (5, 2, True),
                                             (6, 2, False), (4, 0, False), (4, True, False),
                                             (6, None, True), (3, None, False)):
            with self.subTest(price=price, credit=credit):
                live, own = store(credit=credit)
                own["shop"]["slots"][1] = offer(price)
                w = sale_window(live)
                self.assertTrue(w["spare"])
                self.assertEqual(w["buySec"], 12.1 if needs_budget else 0)
                self.assertEqual(w.get("fundedPurchase"),
                                 dict(slot=1, id="new", price=price, credit=credit, funds=3,
                                      reserveSec=24.1) if needs_budget else None)

    def test_sold_unknown_and_temporary_offers_do_not_fund_purchase(self):
        for card in (None, {}, offer(sold=True), offer(sold=None), offer(sold=0), offer(id=""),
                     offer(kind="item"), offer(kind="unknown"), offer(None), offer(5.0)):
            with self.subTest(card=card):
                live, own = store()
                own["shop"]["slots"][1] = card
                self.assertNotIn("fundedPurchase", sale_window(live))
        for key in ("levelPreview", "rewardPhase", "rewardPending", "rewardOffer"):
            live, own = store()
            own["shop"][key] = True
            self.assertNotIn("fundedPurchase", sale_window(live))
        for change in (dict(deployCap=3), dict(funds=None), dict(funds=True), dict(funds=-1)):
            live, own = store(credit=None)
            own.update(change)
            self.assertNotIn("fundedPurchase", sale_window(live))

    def test_most_expensive_eligible_purchase_time_without_second_tick(self):
        for rnd, floor in ((7, 12), (14, 26)):
            for bonus, cost in ((False, 27), (True, 32.9)):
                live, own = store(rnd=rnd)
                if bonus:
                    own["bandId"] = "band_bonus"
                own["shop"]["slots"].extend([offer(4, id="pair"), offer(4, id="single")])
                w = sale_window(live)
                self.assertEqual(w["fundedPurchase"]["slot"], 2)
                self.assertEqual(w["fundedPurchase"]["reserveSec"], floor + cost)
                self.assertEqual(w["buySec"], cost)
                self.assertEqual(live.clock._pending, (rnd, "sell", 60))
                self.assertFalse(live.clock._samples)
                own["shop"]["slots"][2]["sold"] = True
                self.assertEqual(sale_window(live)["buySec"], 12.1)

    @patch("desktop_worker.economy._verified", lambda live: False)
    @patch.object(Prediction, "io_decide", predict_sale)
    def test_unavailable_uses_current_turn_only_even_when_canceled(self):
        for group in ("fielded", "benched"):
            for turn in ((0, 7), (0, 6), (1, 7)):
                with self.subTest(group=group, turn=turn):
                    live, own = store()
                    own.pop("shop")
                    live.backend.turn = turn
                    getattr(live.backend, group).add(3)
                    current = turn == (0, 7)
                    self.assertEqual(live.choose(28), "ready" if current else "sell")
                    self.assertEqual(live.row["replacementWindow"]["spare"], not current)
                    self.assertEqual(live.backend.counts["sells"], 3 if current else 1)
                    self.assertEqual(3 in getattr(live.backend, group), current)
        live, own = store()
        own["hand"].append(piece(4))
        own.pop("shop")
        live.backend.benched.add(3)
        self.assertEqual(live.choose(28), "sell")
        self.assertTrue(live.row["replacementWindow"]["spare"])

    @patch.object(Prediction, "io_decide", predict_sale)
    def test_canceled_first_proposal_resets_old_counts(self):
        live, _ = store()
        live.backend.turn = (0, 6)
        self.assertEqual(live.choose(None), "ready")
        self.assertEqual(live.backend.counts, dict(buys=0, sells=0, refreshes=0))
        self.assertEqual(live.row["proposedCommand"], dict(name="sell", uid=2))

    def test_undo_only_exact_alpha_increment_and_action(self):
        for cmd, action, key in ((dict(name="sell", uid=2), dict(kind="sell", uid=2), "sells"),
                                 (dict(name="buy", slot=0), dict(kind="buy", idx=0), "buys"),
                                 (dict(name="refresh"), dict(kind="refresh"), "refreshes")):
            for delta, matching in ((1, True), (1, False), (0, True), (2, True)):
                with self.subTest(key=key, delta=delta, matching=matching):
                    before = dict(buys=2, sells=3, refreshes=1)
                    current = dict(before, **{key: before[key]+delta})
                    backend = NS(counts=current.copy())
                    wrong = dict(sells=dict(kind="sell", uid=3), buys=dict(kind="buy", idx=1),
                                 refreshes=dict(kind="end"))
                    row = dict(alphaArk=dict(action=action if matching else wrong[key]))
                    undo_count(backend, cmd, row, before)
                    self.assertEqual(backend.counts, before if matching and delta == 1 else current)

    def test_previous_offer_needs_fresh_inventory_in_same_match(self):
        live, _ = store()
        self.assertTrue(_resolved(live))
        old = (0, 6, 2, 0, "unit_4", 3)
        live.state.prep_round = live.state.holdings_round = 7
        live.facts["holdingsApplied"] = True
        live._unconfirmed_card = old
        self.assertTrue(_resolved(live))
        self.assertIs(live._unconfirmed_card, old)
        for card in ((0, 7, *old[2:]), (0, 8, *old[2:]), (1, 6, *old[2:]),
                     old[:-1], (*old[:-1], 0), (0, 6, 2, False, "unit_4", 3)):
            live._unconfirmed_card = card
            self.assertFalse(_resolved(live))
            self.assertIs(live._unconfirmed_card, card)
        live._unconfirmed_card = old
        for prep, holdings, applied in ((6, 7, True), (7, 6, True), (7, 7, 1), (7, 7, False)):
            live.state.prep_round, live.state.holdings_round = prep, holdings
            live.facts["holdingsApplied"] = applied
            self.assertFalse(_resolved(live))

    def test_original_proposal_uses_first_empty_slot_and_current_prices(self):
        _, own = store()
        own["hand"] = [piece(3), None, None]
        for slot in (0, 1, 2, True):
            cmd = dict(kind="bench", uid=2, to=dict(area="hand", idx=slot))
            self.assertIs(_original(own, cmd), slot == 1 and type(slot) is int)
        self.assertTrue(_original(own, dict(kind="sell", uid=2)))
        self.assertFalse(_original(own, dict(kind="sell", uid=3)))
        buy = dict(kind="buy", idx=1)
        for card, possible in ((offer(3), True), (offer(4), False), (offer(3, sold=True), False),
                               (offer(0), False), (offer(None), False), (offer(1, kind="item"), False)):
            own["shop"]["slots"][1] = card
            self.assertIs(_original(own, buy), possible)

    def test_enumeration_preserves_end_sales_and_bench_order(self):
        own = dict(roster(), hand=[piece(3), None, piece(4), piece(5)], deployCount=2,
                   temp=[], deployTiles={"7,3":"melee"})
        for kind, idx, start, valid in [("bench",9,6,True), ("bench",5,6,False),
                                       ("sell",4,6,True), ("sell",10,6,False),
                                       ("buy",1,7,True), ("buy",0,7,False), ("bench",9,2,False)]:
            rows = [dict(i=start+j, p=.07, act=dict(kind="field", uid=j+3, to=dict(area="board",row=7,col=3)))
                    for j in range(3)]
            detail = dict(fields=3, originalIndex=idx, original=dict(kind=kind),
                          selectedIndex=start, originalProbability=.12)
            def check():
                return _ranking(rows, rows[0]["act"], .07, 12, detail, own)
            self.assertEqual(check(), valid)
            rows[-1]["act"]["slot"] = 4
            self.assertFalse(check())

    def test_repricing_requires_a_matching_previous_move_and_clock(self):
        detail = dict(moveSec=16.5, leftSec=20.0, priorMoveLeftSec=24.5)
        row = dict(reserveSec=16.6, timeLeftSec=19.9)
        self.assertTrue(_quote_matches(row, detail))
        for bad in (dict(priorMoveLeftSec=None), dict(priorMoveLeftSec=24.39),
                    dict(priorMoveLeftSec=25.0), dict(priorMoveLeftSec=True)):
            self.assertFalse(_quote_matches(row, dict(detail, **bad)))
        # A logged 19.90 may be 19.899, which rounds the elapsed cost up to 4.7.
        self.assertTrue(_quote_matches(dict(row, reserveSec=16.7), detail))
        for value in (16.4, 16.8, 16.61, True):
            self.assertFalse(_quote_matches(dict(row, reserveSec=value), detail))

    def test_rank_mass_uses_every_candidate_even_if_not_chosen(self):
        own = dict(roster(), hand=[piece(3), None, piece(4), piece(5)],
                   temp=[], deployTiles={"7,3":"melee"})
        rows = [dict(i=i, p=p, act=dict(kind="field", uid=i, to=dict(area="board", row=7, col=3)))
                for i,p in ((3, .09), (4, .08), (5, .02))]
        detail = dict(fields=3, originalIndex=0, selectedIndex=3, originalProbability=.12)
        def ranked(top=.12, selected=0, strict=True):
            r = rows[selected]
            return _ranking(rows, r["act"], r["p"], 11, dict(detail, originalProbability=top,
                            selectedIndex=r["i"]), own if strict else None)
        self.assertTrue(ranked())
        self.assertFalse(ranked(.095))  # 8 x .095 + .19 falls short of 1.
        self.assertTrue(ranked(.095, strict=False))
        self.assertTrue(ranked(.10125))
        self.assertFalse(ranked(.82))
        rows[1]["p"], rows[2]["p"] = .09, 0
        self.assertTrue(ranked())
        self.assertFalse(ranked(selected=1))

    def test_rank_checks_unselected_sources_order_and_destinations(self):
        own = dict(roster(), hand=[piece(3), None, piece(4), piece(5)], temp=[],
                   deployTiles={"7,3":"melee", "7,1":"melee"})
        for defect in ("valid", "missing", "duplicate", "gap", "overlap", "order", "occupied",
                       "unknown", "temp", "ambiguous", "bad_probability"):
            with self.subTest(defect=defect):
                rows = [dict(i=i, p=p, act=dict(kind="field", uid=i, to=dict(area="board", row=7, col=3)))
                        for i,p in ((3, .09), (4, .08), (5, .02))]
                current = own.copy()
                last = rows[2]["act"]
                if defect == "missing": last["uid"] = 9
                if defect == "duplicate": last["uid"] = 4
                if defect == "gap": rows[2]["i"] = 6
                if defect == "overlap": rows[2]["i"] = 4
                if defect == "order": rows[1]["act"]["uid"], last["uid"] = 5, 4
                if defect == "occupied": last["to"]["col"] = 1
                if defect == "unknown": last["to"]["col"] = 6
                if defect == "temp": current["temp"] = [piece(5)]
                if defect == "ambiguous": current["hand"] = own["hand"] + [piece(5)]
                if defect == "bad_probability": rows[2]["p"] = float("nan")
                detail = dict(fields=3, originalIndex=0, selectedIndex=3, originalProbability=.12)
                self.assertEqual(_ranking(rows, rows[0]["act"], .09, 11, detail, current), defect == "valid")


if __name__=="__main__":
    unittest.main()
