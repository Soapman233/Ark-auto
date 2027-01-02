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
from desktop_resolution import JointClock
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
        if not hand.selection(order,debit.quote(self.observed,self.command["slot"]),self.before):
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

    def selection(self, route):
        a = Session(item=route=="item",price=0 if route=="free" else 3)
        a.action = a.row["actionId"] = 4
        a.reader.mode_id_hint = MODE
        a._debit_order = debit.capture(a)
        if route not in ("item","free"):
            # Isolate the input gate. The gain planner has separate roster tests.
            a._debit_order.hand.route = route
        purchase = dict(debit.quote(a.observed,0),screenSlot=0 if route=="item" else 1)
        order = NS(reader=a.reader,_shop_owner=a,reward_kind=None,expected_price=purchase["price"])
        return a,order,purchase

    def test_every_paid_route_binds_first_click_to_original_quote(self):
        for route in ("item","bench","merge","queue","uncertain","upgrade"):
            for field,value in dict(fundsBefore=7,price=2,round=8,shopLevel=4,slot=False,id="other",kind="other").items():
                a,order,purchase = self.selection(route)
                with self.subTest(route=route,field=field):
                    self.assertFalse(hand.selection(order,dict(purchase,**{field:value}),a.before))
                    self.assertIsNone(getattr(order,"_selected_debit",None))
                    self.assertFalse(debit.current_purchase(order,purchase,popup=True))

    def test_selection_and_popup_require_the_same_live_ticket(self):
        for route in ("item","bench","merge"):
            for popup in (False,True):
                for change in ("epoch","actions","cid","command","actionId","round","clockRound","game",
                               "level","deadline","clock","reader","track","row","view","funds","ticket","missing"):
                    a,order,purchase = self.selection(route)
                    if popup:
                        self.assertTrue(hand.selection(order,purchase,a.before))
                    if change=="epoch": a._desktop_ready_epoch = 1
                    if change=="actions": a.state.actions += 1
                    if change=="cid": a.row["commandId"] = "new"
                    if change=="command": a.command["name"] = "buy"
                    if change=="actionId": a.action = a.row["actionId"] = 5
                    if change=="round": a.state.round += 1
                    if change=="clockRound": a.state.clock_round += 1
                    if change=="game": a.state.game += 1
                    if change=="level": a.state.shop_level += 1
                    if change=="deadline": a.deadline += 1
                    if change=="clock": a.clock = object()
                    if change=="reader": a.reader = order.reader = deepcopy(a.reader)
                    if change=="track": a.track = deepcopy(a.track)
                    if change=="row": a.row = deepcopy(a.row)
                    if change=="view": a.observed = deepcopy(a.observed)
                    if change=="funds": a.model_state["self"]["funds"] -= 1
                    if change=="missing": a._debit_order = None
                    if change=="ticket":
                        if not popup:
                            continue  # No recognizer is bound until its first successful selection.
                        a._debit_order = debit.capture(a)
                    with self.subTest(route=route,popup=popup,change=change):
                        if popup:
                            self.assertFalse(debit.current_purchase(order,purchase,popup=True))
                        else:
                            self.assertFalse(hand.selection(order,purchase,a.before))

    def test_real_popup_rechecks_ticket_after_card_recognition(self):
        import desktop_shop
        for route in ("item","bench","merge","free"):
            for changed in (False,True):
                a,order,purchase = self.selection(route)
                self.assertTrue(hand.selection(order,purchase,a.before))
                position = {"screenIndex":purchase["screenSlot"]}
                order._joint_selection = MODE,purchase,position
                def target(*args,**kw):
                    if changed:
                        a.observed["self"]["funds"] -= 1
                    return NS(detail=dict(purchase=dict(purchase,pendingConfirmation=True),position=position))
                with self.subTest(route=route,changed=changed),patch.object(desktop_shop,"_joint_target",return_value=True):
                    result = desktop_shop._popup(None,NS(target=target),order,None)
                    self.assertEqual(result is None,changed)
                    self.assertEqual(bool(getattr(order,"_shop_blocked",False)),changed)
                    self.assertIsNone(desktop_shop._popup(None,NS(target=target),order,None))

    def style(self, *, merge=None, original=1, prior=1, sent=True, price=3):
        a = Session(price=price)
        a.clock = JointClock()
        a.frames = [after(8-price)]
        a.track.gd = NS(base_id_of=lambda operator: operator)
        a.track._completes_chess_merge = lambda operator: operator == merge
        a.command = dict(name="buy", slot=0)
        a.row.update(command=a.command, proposedCommand=dict(name="buy", slot=prior),
                     decisionSource="style", timeLeftSec=41.)
        a.receipt["submitted"] = sent
        with patch("desktop_clock.time", NS(perf_counter=lambda:100.)):
            a.clock.reserve(dict(name="buy", slot=original), 41., rnd=7, boss=False,
                            view=a.model_state, track=a.track)

        receipt = Sink._receipt
        def submit(live, result):
            receipt(live, result)
            # Live.log calls observe before ShopRecovery can validate the submission.
            live.clock.observe(live.logs[-1])
        with patch.object(Sink, "_receipt", submit):
            a.buy()
        self.assertIsNone(a.clock._pending)
        self.assertFalse(a.clock._samples["buy"])
        return a

    def next_buy(self, a, wall=16., rnd=7):
        with patch("desktop_clock.time", NS(perf_counter=lambda:100.+wall)):
            return a.clock.reserve(dict(name="buy",slot=1),25.,rnd=rnd,boss=False,
                                   view=a.model_state,track=a.track)

    def test_confirmed_style_keeps_original_start_until_next_inference(self):
        for elapsed, budget in ((4.,24.1), (16.,28.)):
            for reads in (1,2):
                a = self.style()
                if reads == 2:
                    a.frames.insert(0,after(6))
                self.assertEqual(a.io_read(PREP),reads)
                self.assertEqual(a.clock._pending_at,100.)
                self.assertFalse(a.clock._samples["buy"])
                self.assertEqual(self.next_buy(a,elapsed),budget)
                self.assertEqual(list(a.clock._samples["buy"]),[elapsed])
                self.assertEqual(a.inputs,1)

    def test_ordinary_style_cannot_inherit_a_different_class_or_slot(self):
        for args in (dict(merge="B"), dict(merge="A"), dict(original=0), dict(prior=0), dict(price=2)):
            with self.subTest(args=args):
                a = self.style(**args)
                a.io_read(PREP)
                a.track._completes_chess_merge = lambda operator: False
                self.assertEqual(self.next_buy(a),24.1)
                self.assertFalse(any(a.clock._samples.values()))

    def test_style_break_before_and_after_proof_cannot_resume_a_timer(self):
        for why in ("manual takeover","reconnect","prep recovery","interrupted action",
                    "holdings refresh","recruitment reward","prep cutoff","match start","stop"):
            for before in (True,False):
                with self.subTest(why=why,before=before):
                    a = self.style()
                    if before:
                        a.clock.observe(dict(decision=why))
                    a.io_read(PREP)
                    if not before:
                        a.clock.observe(dict(decision=why))
                    self.assertEqual(self.next_buy(a),24.1)
                    self.assertFalse(a.clock._samples["buy"])

    def test_failed_style_does_not_teach_or_resubmit(self):
        a = self.style(sent=False)
        self.assertEqual(self.next_buy(a),24.1)
        for failure in ("hand","price","id"):
            a = self.style()
            if failure == "hand":
                a.frames = [after(),after()]
                a.images = [frame(),frame()]
            elif failure == "price":
                a.frames = [after(7),after(7)]
            else:
                a.row["commandId"] = "new"
            with self.assertRaises(RuntimeError):
                a.io_read(PREP)
            with self.assertRaises(RuntimeError):
                a.io_buy()
            self.assertEqual(a.inputs,1)
            self.assertIsNone(a._pending_debit.style_timer)
            self.assertIsNone(a.clock._pending)

    def test_deferred_style_is_specific_to_the_exact_reservation_and_receipt(self):
        for key in ("timer","command","slot","id","reward","round"):
            a = self.style()
            ticket = a._pending_debit
            if key=="timer":
                ticket.style_timer = tuple(list(ticket.style_timer))
            elif key=="reward":
                ticket.reward = True
            elif key=="command":
                ticket.cid = a.row["commandId"] = "other"
            elif key in ("slot","id"):
                a.clock._deferred_buy[3][key] = "different"
            a.io_read(PREP)
            self.assertEqual(self.next_buy(a,rnd=8 if key=="round" else 7),24.1)
            self.assertFalse(a.clock._samples["buy"])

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
        for name in ("stop","clock","round","game","stage","sequence","time","focus","command","reuse","epoch"):
            a = Session().buy()
            def change():
                if name=="stop": a.stop_event=NS(is_set=lambda:True)
                if name=="clock": a.clock=object()
                if name=="round": a.state.round=8
                if name=="game": a.state.game=1
                if name=="stage": a.observed["match"]["stageId"]="other"
                if name=="sequence": a.state.actions += 1
                if name=="epoch": a._desktop_ready_epoch = 1
                if name=="time": a.deadline += 3
                if name=="focus": raise RuntimeError("foreground")
                if name=="command": a.row["commandId"]="other"
                if name=="reuse": a.observed=a._pending_debit.observed
            a.on_read=change
            with self.subTest(case=name), self.assertRaises(RuntimeError):
                a.io_read(PREP)
            self.assertEqual((a.inputs,a.reads,a.saves),(1,1,1))

    def test_recovering_before_capture_is_safe_but_never_revives_an_order(self):
        a = Session()
        a._desktop_ready_epoch = 1
        a.buy()
        a.io_read(PREP)
        self.assertTrue(debit.audit(a.logs,MODE,START+10))
        interrupted = deepcopy(a.logs)
        interrupted[-1]["result"]["screen"] = "disconnect"
        self.assertFalse(debit.audit(interrupted,MODE,START+10))
        for phase in ("before-read","after-failure"):
            a = Session().buy()
            if phase=="before-read":
                a._desktop_ready_epoch = 1
            else:
                a.frames = [after(8),after(8)]
            with self.assertRaises(RuntimeError):
                a.io_read(PREP)
            n = a.reads
            a.frames = [after()]
            with self.assertRaises(RuntimeError):
                a.io_read(PREP)
            self.assertEqual((a.reads,a.inputs,len(a.logs)),(n,1,1))

    def test_interrupted_sale_timing_does_not_include_reconnect(self):
        from desktop_clock import PrepClock
        for event in (dict(decision="reconnect"),dict(decision="manual takeover"),
                      dict(result=dict(screen="disconnect")),dict(error="lost"),dict(decision="prep recovery")):
            for kind in ("sell","sell.hand","level","move"):
                clock = PrepClock()
                clock.reserve(dict(name=kind),41,rnd=10,boss=False)
                clock.observe(event)
                clock.reserve(dict(name=kind),25,rnd=10,boss=False)
                self.assertFalse(any(clock._samples.values()))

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
