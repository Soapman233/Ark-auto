"""Joint END budget checks. --replay uses archived proposals, never a device."""
from copy import deepcopy
from functools import lru_cache
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
import desktop_economy as economy
from desktop_clock import PrepClock, start_layout_worker, timed_layout
from desktop_worker import DesktopLive, KIT
sys.path.insert(0, str(KIT))
from harness.adapters.alpha import AlphaBackend
from harness.catalog import NEWSIM_CATALOG, load
from harness.core.track import Track
from harness.planning.rules import Rules


@lru_cache(None)
def catalog(mode):
    return load(NEWSIM_CATALOG).for_mode(mode)


def example(rnd=9):
    ids = ["chess_char_5_16_a", "chess_char_5_15_a", "chess_char_4_18_a", "chess_char_5_07_a",
           "chess_char_5_11_a", "chess_char_2_14_b", "chess_char_5_06_b", "chess_char_4_18_a"]
    board = [dict(uid=i, kind="chess", id=cid, row=9, col=i, dir="RIGHT", items=[])
             for i, cid in enumerate(ids, 1)]
    slots = [dict(kind="chess", id=cid, price=4, sold=False) for cid in ("chess_char_3_09_a", ids[0])]
    hand = [dict(uid=9, kind="chess", id=ids[0], items=[])] + [None]*9
    own = dict(board=board, hand=hand, temp=[None]*5, deployCount=8, deployCap=8, funds=10,
               bandId="band_amiya", canReady=True, lp=8, deployField="bossLeft" if rnd >= 14 else "normal",
               deployTiles={f"9,{i}": "ground" for i in range(1, 9)},
               shop=dict(slots=slots, level=5, rewardPhase=False, rewardOffer=None))
    return {"match": dict(round=rnd, stageId="act3autochess_m06"), "self": own,
            "config": dict(modeId="mode_multi_abyss")}


class _Recorded:
    """Feed only the original model choice through the bundled AlphaBackend."""

    def io_decide(self):
        st = self.backend.model_view(self.model_state, self.state)
        result = self.backend.decide(st, "prep", ctx=NS(actions=0, freezes=0), sc=None, state=self.state)
        self.action, self.row = result
        self.command = result.command
        self.row.update(commandId="offline", command=self.command)
        self.facts.update(command=self.command["name"], moveVisits=0)


class Replay(DesktopLive, _Recorded):
    def __init__(self, view, left, alpha, template=None):
        self.guard, self.clock = Mock(), PrepClock()
        self.model_state, self.observed = view, deepcopy(view)
        mode = view["config"]["modeId"]
        self.gd = catalog(mode)
        self.rules = Rules(self.gd)
        self.track = Track(self.gd, legacy_equip_snapshot=False)
        self.track.calibrate(view)
        # Recreate original tracker UIDs, including bench gaps and acquisitions.
        own, rnd = view["self"], view["match"]["round"]
        for area in ("board", "hand", "temp"):
            for i, p in enumerate(own[area]):
                if p and (area == "board" or i < len(getattr(self.track, area))):
                    piece = self.track.board[f"{p['row']},{p['col']}"] if area == "board" else getattr(self.track, area)[i]
                    piece.uid, piece.bought = p["uid"], p.get("boughtRound")
        self.state = NS(game=0, round=rnd, stage_id=view["match"]["stageId"], mode_id=mode,
                        leader_template=template, prep_round=rnd, clock_round=rnd, holdings_round=rnd,
                        band_id=own["bandId"], dirty_areas=[], shop_level_uncertain=False, reconnecting=False,
                        sold_bases=[], _deadline=left)
        self.a, self.req = NS(multi=True), dict(mode="joint")
        self.facts = dict(screen="preparation")
        self.style = dict(core=[], status="rules", id="fixture")
        self._shop_open, self.income_rules = True, False
        self.backend = AlphaBackend(Mock())
        self.backend.policy.predict.return_value = alpha
        self.policy_action_name = self.backend.action_name

    def select(self):
        with patch("desktop_clock.time.perf_counter", return_value=0):
            self.io_decide()
        return self.command["name"]


def sample(seconds=30, op="buy", *, index=0, rnd=9, view=None):
    action = dict(kind=op)
    if op == "buy":
        action["idx"] = index
    if op == "sell":
        action["uid"] = 9
    return Replay(view or example(rnd), seconds, dict(action=action, ok=True, count=3), "act3autochess_h07_03")


class PaidRefreshTests(unittest.TestCase):
    """Exercise the production decision chain with an in-memory shop endpoint."""
    def proposed(self, price=1, seconds=75, *, mode="mode_multi_funny", device=None):
        from desktop_shop_recovery import ShopRecovery
        from desktop_resolution import JointClock

        class Store:
            def _receipt(self, result):
                self.state.actions+=1
            def io_refresh(self):
                self.sent+=1
            def io_read(self, entry):
                self.observed=self.frames.pop(0)
                if not self.frames and self.after_read:
                    self.after_read(self)

        class Trial(DesktopLive, ShopRecovery, _Recorded, Store):
            __init__=Replay.__init__
            select=Replay.select

        v=example(6)
        v["config"]["modeId"]=mode
        v["self"].update(funds=8,hand=[None]*10)
        slots=[dict(kind="chess",id="chess_char_"+s+"_a",price=int(s[0]),sold=False)
               for s in ("1_06","1_18","2_05","1_06","2_05")]
        v["self"]["shop"].update(level=2,refreshPrice=price,slots=slots)
        t=Trial(v, seconds,dict(ok=True,count=4,action=dict(kind="refresh")))
        t.clock=JointClock(pc=device=="pc")
        if device:
            t.req.update(device=device)
            t.guard.pc=device=="pc"
        t.sent,t.stop_event,t.after_read=0,None,None
        t.state.actions,t.state.shop_level=0,2
        t.facts.update(previous="Prep.ShopNext",multi=True)
        self.assertEqual(t.select(),"refresh")
        t.row.update(commandId="a"*32,round=6,decision="prep",actionId=t.action)
        return t

    def submitted(self, price=1, seconds=75, *, alter=None, disputed=False):
        t=self.proposed(price, seconds)
        if disputed:
            t._unconfirmed_card=(0,6,2,0,"chess_char_1_06_a",1)
        with patch("desktop_shop_window.perf_counter",return_value=0):
            t.io_refresh()
        # A receipt must retain a pending cost even if a field was lost
        # after submission. Invalid initial requests are covered separately.
        if alter:
            for view in (t.observed, t.model_state):
                alter(view["self"])
        before=dict(round=6,level=2,funds=8)
        t._receipt(dict(action="refresh",clicked=True,before=before,after=dict(before,funds=8-price)))
        return t

    def read(self,t,*frames):
        from desktop_shop_recovery import ShopRecovery
        t.frames=list(frames)
        with patch("desktop_recovery.perf_counter",return_value=0):
            ShopRecovery.io_read(t,"Screen.ReadPreparation")
        self.assertFalse(t.frames)
        t.model_state=deepcopy(t.observed)

    def test_initial_request_rechecks_inputs_before_dispatch(self):
        for field in ("funds","price","missing","level","free","tactic","self.funds","self.shop.refreshPrice"):
            with self.subTest(field=field):
                t=self.proposed()
                if field=="funds":t.observed["self"]["funds"]=0
                elif field=="price":t.row["state"]["self"]["shop"]["refreshPrice"]=0
                elif field=="missing":t.model_state["self"]["shop"]["refreshPrice"]=None
                elif field=="level":t.observed["self"]["shop"]["level"]=3
                elif field=="free":t.model_state["self"]["shop"]["freeRefreshes"]=1
                elif field=="tactic":t.state.tactic_free_refreshes=1
                else:t.observed["unread"]=[field]
                with patch("desktop_shop_window.perf_counter",return_value=0), self.assertRaisesRegex(
                        RuntimeError,"刷新报价"):
                    t.io_refresh()
                self.assertEqual((t.sent,t.state.actions),(0,0))

    def test_optional_quote_metadata_and_solo_still_work(self):
        t=self.proposed(price=0)
        t.observed["self"]["shop"].pop("refreshPrice")
        t.observed["self"]["shop"]["slots"][1]=None
        with patch("desktop_shop_window.perf_counter",return_value=0):
            t.io_refresh()
        self.assertEqual(t.sent,1)
        t=self.proposed()
        t.clock=None
        t.observed["self"]["funds"]=0
        t.io_refresh()
        self.assertEqual(t.sent,1)

    def test_native_refresh_frame_must_confirm_the_same_quote(self):
        from desktop_shop_recovery import _QUOTE, _REJECTED, _RefreshQuote

        for case in ("paid","free","cacheFree","cachePaid","zero","round","level","both","blank",
                     "expired","expiredDuringOcr","changedOwner","changedCommand","training"):
            with self.subTest(case=case):
                t=self.proposed(int(case not in ("free","cacheFree")))
                t.req.update(device="adb")
                t.reader=NS(mode_id_hint=t.state.mode_id)
                session=NS(desktop_wait_owner=t)
                t.tasker=NS(screen_recognizers=session)
                t._desktop_shop_submitted={t.row["commandId"]}
                gate=_RefreshQuote(t,t.tasker)
                now=[0.]
                def text(name,**kw):
                    if name=="Screen.RefreshPrice" and case=="expiredDuringOcr":
                        now[0]=28.
                    return {"Screen.PrepSeconds":"11" if case=="expired" else "30",
                            "Round.Number":"回合7" if case=="round" else "回合6",
                            "Screen.Funds":"0" if case=="zero" else "8",
                            "Screen.RefreshPrice":"" if case in ("free","cachePaid","blank") else "1"}[name]
                frame=NS(text=text,first_hit=lambda key:"Shop.LevelBadge."+("3" if case=="level" else "2"),
                         rows=lambda *a,**kw:[NS(text="入门协议" if case=="training" else "标准模拟",score=.99)],
                         hit=lambda key:key=="Shop.FreeRefresh" and case in ("free","cachePaid","both"))
                if case=="changedOwner":session.desktop_wait_owner=None
                if case=="changedCommand":t.row["commandId"]="f"*32
                arg=NS(custom_recognition_param=json.dumps(_QUOTE),image=NS(shape=(720,1280,3)))
                with patch("harness.screen.native.Frame",return_value=frame), \
                     patch("desktop_shop.perf_counter",side_effect=lambda:now[0]), \
                     patch("desktop_shop_recovery.perf_counter",side_effect=lambda:now[0]):
                    allowed=case in ("paid","free")
                    self.assertEqual(bool(gate.analyze(None,arg)),allowed)
                    self.assertIsNone(gate.analyze(None,arg))  # never authorize a retry
                    arg.custom_recognition_param=json.dumps(_REJECTED)
                    self.assertEqual(bool(gate.analyze(None,arg)),not allowed)
                    self.assertEqual(t.sent,0)

    def test_refresh_native_scope_and_binding(self):
        from desktop_shop_recovery import refresh_task
        for device,mode in (("pc","mode_multi_funny"),("pc","mode_multi_abyss"),
                            ("adb","mode_multi_funny"),("adb","mode_multi_abyss")):
            for session in (None,NS(desktop_wait_owner=None)):
                t=self.proposed(mode=mode,device=device)
                t.tasker=NS(screen_recognizers=session)
                with patch("desktop_shop_window.perf_counter",return_value=0),self.assertRaisesRegex(
                        RuntimeError,"绑定当前多人"):
                    t.io_refresh()
                self.assertEqual(t.sent,0)
        for device,mode in (("pc","mode_multi_funny"),("adb","mode_multi_hard")):
            t=self.proposed(mode=mode,device=device)
            if device=="pc":
                t.clock=None
            task=Mock(return_value="original")
            self.assertEqual(refresh_task(t,task,None,"Shop.RequestRefresh",None),"original")
            task.assert_called_once_with(None,"Shop.RequestRefresh",None)

    def refresh_input(self, *, mode="mode_multi_abyss", price=1, fault=None, device="pc"):
        """Drive production dispatch and final recognition without sending D or a tap."""
        from desktop_shop_recovery import _QUOTE, _RefreshQuote
        t=self.proposed(mode=mode,device=device,price=price)
        t.reader=NS(mode_id_hint=mode)
        t.tasker=NS(screen_recognizers=NS(desktop_wait_owner=t))
        with patch("desktop_shop_window.perf_counter",return_value=0):
            t.io_refresh()
        gate=_RefreshQuote(t,t.tasker)
        if fault=="deadline":
            t.state._deadline=4.9
        values={"Screen.PrepSeconds":"5" if fault=="seconds" else "55",
                "Round.Number":"回合6","Screen.Funds":"8",
                "Screen.RefreshPrice":"0" if fault=="price" else str(price)}
        label="终极模拟" if mode=="mode_multi_abyss" else "标准模拟"
        frame=NS(roi=lambda k:[1192,534,30,26] if device=="pc" else None, text=lambda key,**kw:values[key],
                 first_hit=lambda key:"Shop.LevelBadge.2",
                 rows=lambda *a,**kw:[NS(text=label,score=.99)],
                 hit=lambda key:key=="Shop.FreeRefresh" and price==0)
        arg=NS(custom_recognition_param=json.dumps(_QUOTE),image=NS(shape=(720,1280,3)))
        with patch("harness.screen.native.Frame",return_value=frame), \
             patch("desktop_shop.perf_counter",return_value=0), \
             patch("desktop_shop_recovery.perf_counter",return_value=0):
            self.assertEqual(bool(gate.analyze(None,arg)),fault is None)
            self.assertIsNone(gate.analyze(None,arg))
        before=dict(round=6,level=2,funds=8)
        return t,dict(action="refresh",clicked=True,before=before,after=dict(before,funds=8-price))

    def test_refresh_rejected_on_changed_price_or_deadline(self):
        for device in ("pc","adb"):
            for fault in ("price","deadline","seconds"):
                t,_=self.refresh_input(fault=fault,device=device)
                self.assertIsNone(getattr(t,"_refresh_key",None))
                self.assertEqual(t.state.actions,0)

    def test_pc_key_needs_receipt_even_when_command_is_reissued(self):
        for fault in ("missing","cash","command","round","clicked","malformed"):
            with self.subTest(fault=fault):
                t,receipt=self.refresh_input()
                if fault=="cash":receipt["after"]["funds"]=8
                if fault=="command":t.row["commandId"]="c"*32
                if fault=="round":receipt["before"]["round"]=5
                if fault=="clicked":receipt["clicked"]=False
                if fault=="malformed":receipt["after"]["level"]=2.0
                if fault!="missing":
                    with self.assertRaisesRegex(RuntimeError,"按键回执"):
                        t._receipt(receipt)
                t.row["commandId"]="b"*32
                with self.assertRaisesRegex(RuntimeError,"阻止再次刷新"):
                    t.io_refresh()
                self.assertEqual((t.sent,t.state.actions),(1,0))
                t.state.round=7
                t._check_repeat_refresh()

    def test_pc_receipt_is_not_a_debit_and_free_refresh_keeps_no_debt(self):
        for mode in ("mode_multi_funny","mode_multi_abyss"):
            with self.subTest(mode=mode):
                t,receipt=self.refresh_input(mode=mode)
                t._receipt(receipt)
                self.assertIsNone(t._refresh_key)
                self.assertIsNotNone(t._previous_paid)
                self.read(t,deepcopy(t.observed),deepcopy(t.observed))
                self.blocked(t)
                changed=deepcopy(t.observed)
                changed["self"]["funds"]=7
                self.read(t,changed)
                t._check_repeat_refresh()
                t,receipt=self.refresh_input(mode=mode,price=0)
                t._receipt(receipt)
                self.assertIsNone(t._refresh_key)
                self.assertIsNone(t._previous_paid)
                with self.assertRaisesRegex(RuntimeError,"免费刷新"):
                    t._check_repeat_refresh()

    def test_adb_abyss_needs_a_receipt_for_paid_and_free_taps(self):
        for price in (0,1):
            t,_=self.refresh_input(device="adb",price=price)
            t.row["commandId"]="b"*32
            with self.assertRaisesRegex(RuntimeError,"阻止再次刷新"):
                t.io_refresh()
            self.assertEqual((t.sent,t.state.actions),(1,0))

    def test_native_free_refresh_requires_a_changed_available_card(self):
        for case in ("stale","sold","priceOnly","balance","partial","unread","newFree","newPaid"):
            with self.subTest(case=case):
                t,r=self.refresh_input(device="adb",price=0)
                t._receipt(r)
                fresh=deepcopy(t.observed)
                shop=fresh["self"]["shop"]
                if case=="sold":shop["slots"][1]=dict(sold=True)
                if case=="priceOnly":shop.update(refreshPrice=1)
                if case not in ("stale","sold","priceOnly"):
                    shop["slots"][1]["id"]="chess_char_1_06_a"
                if case=="balance":fresh["self"]["funds"]=7
                if case=="partial":shop["slots"][2]=None
                if case=="unread":fresh["unread"]=["self.shop.slots[1].id"]
                if case=="newPaid":shop.update(refreshPrice=1)
                self.read(t,deepcopy(t.observed),fresh)
                t.row["commandId"]="b"*32
                if case.startswith("new"):
                    t._check_repeat_refresh()
                else:
                    with self.assertRaisesRegex(RuntimeError,"免费刷新"):
                        t.io_refresh()
                self.assertEqual((t.sent,t.state.actions),(1,1))

    def test_free_refresh_survives_nonsettling_receipt_and_expires_next_round(self):
        t,r=self.refresh_input(device="adb",price=0,mode="mode_multi_funny")
        t._receipt(r)
        t.command=dict(name="move")
        t.row.update(commandId="b"*32,command=t.command)
        t._receipt(dict(submitted=True))
        with self.assertRaisesRegex(RuntimeError,"免费刷新"):
            t._check_repeat_refresh()
        t.state.round+=1
        t._check_repeat_refresh()

    def test_paid_to_free_transition_still_needs_debit_or_new_offer(self):
        for device in ("adb","pc"):
            for case in ("badge","priceOnly","sold","partial","unread","debit","newOffer"):
                with self.subTest(device=device,case=case):
                    t,r=self.refresh_input(device=device)
                    t._receipt(r)
                    t.state.tactic_free_refreshes=2
                    fresh=deepcopy(t.observed)
                    shop=fresh["self"]["shop"]
                    shop.update(refreshPrice=0,freeRefreshes=2)
                    if case=="priceOnly":shop["slots"][1]["price"]=2
                    if case=="sold":shop["slots"][1]=dict(sold=True)
                    if case=="debit":fresh["self"]["funds"]-=1
                    if case in ("newOffer","partial","unread"):
                        shop["slots"][1]["id"]="chess_char_1_06_a"
                    if case=="partial":shop["slots"][2]=None
                    if case=="unread":fresh["unread"]=["self.shop.slots[1].id"]
                    if case in ("debit","newOffer"):
                        self.read(t,fresh)
                        t._check_repeat_refresh()
                    else:
                        self.read(t,fresh,deepcopy(fresh))
                        self.blocked(t)

    def test_unresolved_refresh_survives_nonsettling_receipts(self):
        for name,receipt in (("freeze",dict(action="freeze",clicked=True)),
                             ("move",dict(submitted=True)), ("equip",dict(submitted=True)),
                             ("g.buy",dict(submitted=False,reason="sold")),
                             ("buy",dict(submitted=True,alreadyTracked=True))):
            with self.subTest(name=name):
                t=self.submitted()
                self.read(t,deepcopy(t.observed),deepcopy(t.observed))
                t.command=dict(name=name)
                t.row.update(commandId="b"*32,command=t.command)
                t._receipt(receipt)
                same=deepcopy(t.observed)
                if name.endswith("buy"):
                    same["self"]["shop"]["slots"][0]=dict(sold=True)
                self.read(t,same)
                with self.assertRaisesRegex(RuntimeError,"阻止再次付费"):
                    t.select()
                self.assertEqual((t.sent,t.state.actions),(1,2))

    def test_clock_can_still_replace_stale_proposal_with_ready(self):
        t=self.submitted()
        self.read(t,deepcopy(t.observed),deepcopy(t.observed))
        t.command=dict(name="buy")
        t._receipt(dict(submitted=False,reason="sold"))
        t.state._deadline=11
        self.assertEqual(t.select(),"ready")
        t.command=dict(name="refresh")
        with self.assertRaisesRegex(RuntimeError,"阻止再次付费"):
            t.io_refresh()
        self.assertEqual(t.sent,1)

    def test_two_stale_reads_cannot_dispatch_another_paid_refresh(self):
        t=self.submitted()
        self.read(t,deepcopy(t.observed),deepcopy(t.observed))
        self.read(t,deepcopy(t.observed))  # one recheck only
        with self.assertRaisesRegex(RuntimeError,"阻止再次付费"):
            t.select()
        t.row["commandId"]="b"*32
        with self.assertRaisesRegex(RuntimeError,"阻止再次付费"):
            t.io_refresh()
        self.assertEqual((t.sent,t.state.actions),(1,1))

    def test_observation_catches_up_before_new_decision(self):
        t=self.submitted()
        changed=deepcopy(t.observed)
        changed["self"]["funds"]=7
        changed["self"]["shop"]["slots"][1]["id"]="chess_char_1_06_a"
        self.read(t,deepcopy(t.observed),changed)
        self.assertEqual(t.select(),"refresh")
        t.row.update(commandId="b"*32,round=6,decision="prep")
        with patch("desktop_shop_window.perf_counter",return_value=0):
            t.io_refresh()
        self.assertEqual(t.sent,2)
        self.assertEqual(t.state._deadline,75)

    def test_no_extra_scan_in_ready_reserve(self):
        t=self.submitted(seconds=25)
        self.read(t,deepcopy(t.observed))
        with self.assertRaisesRegex(RuntimeError,"阻止再次付费"):
            t.select()
        self.assertEqual(t.sent,1)

    def test_changed_context_during_recheck_rejected(self):
        t=self.submitted()
        changed=deepcopy(t.observed)
        changed["match"]["round"]=7
        with self.assertRaisesRegex(RuntimeError,"重读期间"):
            self.read(t,deepcopy(t.observed),changed)

    def test_free_debited_changed_and_later_actions_are_not_stale(self):
        for scenario in ("free","debited","changed","later","nextRound"):
            with self.subTest(scenario=scenario):
                t=self.submitted(price=int(scenario!="free"))
                fresh=deepcopy(t.observed)
                if scenario=="debited":fresh["self"]["funds"]=7
                if scenario=="changed":fresh["self"]["shop"]["slots"][3]["price"]=2
                if scenario=="later":t.state.actions+=1
                if scenario=="nextRound":t.state.round=7
                self.read(t,fresh)
                t._check_repeat_refresh()

    def blocked(self,t):
        with self.assertRaisesRegex(RuntimeError,"阻止再次付费"):
            t._check_repeat_refresh()
        t.row.update(commandId="b"*32)
        with self.assertRaisesRegex(RuntimeError,"阻止再次付费"):
            t.io_refresh()
        self.assertEqual((t.sent,t.state.actions),(1,1))

    def test_unknown_before_never_loses_the_pending_cost(self):
        for alter in (lambda own:own.update(funds=None),
                      lambda own:own["shop"].update(refreshPrice=None),
                      lambda own:own["shop"]["slots"].__setitem__(2,None),
                      lambda own:own["shop"]["slots"][2].update(price=None),
                      lambda own:own["shop"]["slots"][2].update(price=0),
                      lambda own:own["shop"].update(slots=[dict(sold=True)]*5)):
            with self.subTest(alter=alter):
                t=self.submitted(alter=alter)
                self.assertIsNotNone(t._previous_paid)
                self.read(t,deepcopy(t.observed),deepcopy(t.observed))
                self.blocked(t)

    def test_unknown_after_cannot_prove_change_even_on_recheck(self):
        for alter in (lambda own:own.update(funds=None),
                      lambda own:own.update(funds=9),
                      lambda own:own.update(funds=6),
                      lambda own:own["shop"].update(refreshPrice=None),
                      lambda own:own["shop"]["slots"].pop(),
                      lambda own:own["shop"]["slots"].__setitem__(2,None),
                      lambda own:own["shop"]["slots"][2].update(price=0),
                      lambda own:own["shop"]["slots"][2].update(price=None)):
            with self.subTest(alter=alter):
                t=self.submitted()
                changed=deepcopy(t.observed)
                changed["self"]["shop"]["slots"][1]["id"]="chess_char_1_06_a"
                alter(changed["self"])
                self.read(t,deepcopy(t.observed),changed)
                self.blocked(t)

    def test_unknown_or_conflicting_model_after_debit_blocks_dispatch(self):
        for side in ("observed","model_state"):
            for field in ("slot","cash","quote","self.funds","self.shop.slots","self.shop.refreshPrice"):
                with self.subTest(side=side,field=field):
                    t=self.submitted()
                    changed=deepcopy(t.observed)
                    changed["self"]["funds"]=7
                    self.read(t,changed)
                    self.assertEqual(t.select(),"refresh")
                    own=getattr(t,side)["self"]
                    if field=="slot":
                        own["shop"]["slots"][1]=None
                    elif field=="cash":
                        own["funds"]=None
                    elif field=="quote":
                        own["shop"]["slots"][1]["price"]=2
                    else:
                        getattr(t,side)["unread"]=[field]
                    self.blocked(t)

    def test_only_shorter_valid_deadline_survives_independent_read(self):
        for deadline in (74.4,75,75.01,0,float("inf"),float("nan"),None,True):
            with self.subTest(deadline=deadline):
                t=self.submitted()
                changed=deepcopy(t.observed)
                changed["self"]["funds"]=7
                t.after_read=lambda live:setattr(live.state,"_deadline",deadline)
                if deadline in (74.4,75):
                    self.read(t,deepcopy(t.observed),changed)
                    self.assertEqual(t.prep_deadline(),deadline)
                    t._check_repeat_refresh()
                else:
                    with self.assertRaisesRegex(RuntimeError,"重读期间"):
                        self.read(t,deepcopy(t.observed),changed)
                self.assertEqual(t.sent,1)

    def test_only_strict_refresh_proof_releases_disputed_card(self):
        for case in ("unknownBefore","partialAfter","debitOnly","newRackOnly","verified"):
            with self.subTest(case=case):
                unknown=lambda own:own["shop"]["slots"].__setitem__(2,None)
                t=self.submitted(disputed=True,alter=unknown if case=="unknownBefore" else None)
                t.log=Mock()
                after=deepcopy(t.observed)
                if case!="newRackOnly":
                    after["self"]["funds"]=7
                if case!="debitOnly":
                    after["self"]["shop"]["slots"][1]["id"]="chess_char_1_06_a"
                if case=="partialAfter":
                    unknown(after["self"])
                if case in ("unknownBefore","partialAfter"):
                    self.read(t,deepcopy(t.observed),after)
                    self.blocked(t)
                else:
                    self.read(t,after)
                    t._check_repeat_refresh()
                self.assertEqual(t._unconfirmed_card is None,case=="verified")
                self.assertEqual(t.log.call_count,int(case=="verified"))


class EconomyTests(unittest.TestCase):
    def test_normal_and_boss_boundaries(self):
        for rnd, idx, floor, end, limit in [(9, 0, 24.1, 25.9, 38), (9, 1, 39, 25.9, 52.9),
                                            (14, 0, 38.1, 58.5, 70.6), (15, 1, 53, 58.5, 85.5)]:
            for left, want in ((floor if floor <= end else end, "ready"), (limit + .01, "buy"),
                               (end, "ready" if end <= floor else "buy"), (end + .01, "end"), (limit, "end")):
                with self.subTest(rnd=rnd, index=idx, seconds=left):
                    live = sample(left, index=idx, rnd=rnd)
                    self.assertEqual(live.select(), want)
                    mark = live.row["economyClock"]
                    self.assertEqual((mark["endSec"], mark["nextSec"], mark["actionReserveSec"]), (end, limit, floor))
                    if want == "end":
                        self.assertEqual(live.row["reserveSec"], end)
                        self.assertEqual(live.row["proposedCommand"], dict(name="buy", slot=idx))
                        self.assertEqual(live.backend.counts["buys"], 0)
                        self.assertIsNone(live.clock._pending)
                        self.assertIs(live.model_state, live.row["state"])
                        self.assertEqual(live.facts["command"], "end")

    def test_optional_proposals_undo_only_speculation_and_preserve_other_commands(self):
        for op, cost in (("buy", 12.1), ("sell", 6.2), ("level", 5.2), ("freeze", 5.9), ("refresh", 4.5)):
            with self.subTest(op=op):
                live = sample(29, op)
                live.backend.turn = (0, 9)
                live.backend.fielded, live.backend.benched = set(), set()
                counts = dict(buys=4, sells=2, refreshes=3)
                live.backend.counts = counts.copy()
                self.assertEqual(live.select(), "end")
                self.assertEqual(live.backend.counts, counts)
                self.assertEqual(live.row["economyClock"]["nextSec"], round(25.9 + cost, 1))
        live = sample(30, "end")
        self.assertEqual(live.select(), "end")
        self.assertNotIn("economyClock", live.row)
        self.assertNotIn("decisionSource", live.row)
        live = sample(30, "sell")
        live.style["core"] = [live.gd.chess(live.model_state["self"]["hand"][0]["id"])["name"]]
        self.assertEqual(live.select(), "sell")

    def test_do_not_replace_when_unverified(self):
        for change in (
            lambda s: s.observed["self"].update(funds=12),
            lambda s: s.observed["self"].update(canReady=None),
            lambda s: s.observed["self"]["shop"]["slots"][0].update(sold=True),
            lambda s: s.facts.update(rewardVisible=True),
            lambda s: s.req.update(mode="solo"),
            lambda s: s.req.update(commander="other"),
            lambda s: setattr(s.state, "pending_action", "pending"),
            lambda s: setattr(s.state, "holdings_round", 8),
            lambda s: setattr(s.state, "dirty_areas", ["hand"]),
            lambda s: setattr(s.state, "layout_before", {}),
            lambda s: setattr(s, "_desktop_recovery", (0, 9)),
            lambda s: setattr(s, "_shop_open", False),
            lambda s: setattr(s, "pending_trial", True),
            lambda s: setattr(s, "income_rules", True),
            lambda s: setattr(s.rules, "command_end", lambda st: {"effectId": 3}),
            lambda s: s.backend.policy.predict.return_value.update(count=1),
            lambda s: setattr(s.track.hand[0], "uid", 74),
        ):
            live = sample()
            change(live)
            self.assertEqual(live.select(), "buy")
            self.assertEqual(live.backend.counts["buys"], 1)
            self.assertNotIn("decisionSource", live.row)

    def test_full_hand_overflow_summon_unknown_direction_and_bench(self):
        for change in (
            lambda own: own.update(hand=[dict(own["hand"][0], uid=9+i) for i in range(10)]),
            lambda own: own["temp"].append(dict(own["hand"][0], uid=45)),
            lambda own: own["temp"].__setitem__(0, dict(uid=46, kind="item", id="chess_item_3_14_e_a")),
            lambda own: own["hand"][0].update(kind="token"),
            lambda own: own["board"][0].update(dir=None),
            lambda own: own.update(deployTiles={}),
            lambda own: own.update(deployCount=7),
        ):
            view = example()
            change(view["self"])
            for seconds, expected in ((30, "buy"), (18, "ready")):
                self.assertEqual(sample(seconds, view=view).select(), expected)

    def test_same_price_merge_does_not_displace_affordable_buy(self):
        for seconds, slot in ((44, 0), (52.9, 0), (53, 1)):
            s = sample(seconds)
            own = s.model_state["self"]
            s.style["core"] = [s.gd.chess(own["hand"][0]["id"])["name"]]
            s.select()
            self.assertEqual(s.command, dict(name="buy", slot=slot))
            if slot == 0:
                self.assertEqual(s.row["preferenceSkipped"], "layout_budget")
                self.assertEqual(s.row["reserveSec"], 24.1)
                self.assertIsNone(s._biased_round)
            else:
                self.assertEqual(s.row["decisionSource"], "style")
                self.assertEqual(s.row["reserveSec"], 39)

    def test_bonus_merge_and_reward_sales_use_their_own_windows(self):
        bonus = example(14)
        bonus["self"]["bandId"] = "band_bonus"
        s = sample(90, index=1, view=bonus)
        self.assertEqual(s.select(), "end")
        self.assertEqual(s.row["economyClock"]["nextSec"], 97.3)
        self.assertEqual(s.row["reserveSec"], 58.5)
        sale = example()
        sale["self"]["hand"][0]["id"] = "chess_char_3_17_a"
        s = sample(41, "sell", view=sale)
        self.assertEqual(s.select(), "end")
        self.assertEqual(s.row["economyClock"]["nextSec"], 52.9)
        self.assertEqual(s.backend.counts["sells"], 0)

    def test_no_extra_preflight_when_too_late_and_shrinking_budget(self):
        with patch("desktop_economy._verified", side_effect=AssertionError):
            for left in (None, 1, 20, 25.9):
                self.assertEqual(sample(left, index=1).select(), "ready")
        for last in (25.9, 19, None):
            s = sample()
            s.prep_deadline = Mock(side_effect=[30, last])
            self.assertEqual(s.select(), "ready")
            self.assertEqual(s.row["economyClock"]["reason"], "shortened")

    def test_learn_observed_setup_time_on_completed_end_only(self):
        clock = PrepClock()
        row = dict(decision="prep", command=dict(name="end"), timeLeftSec=34.25,
                   result=dict(layoutTiming=dict(leftSec=24), ready=dict(submitted=False)))
        clock.observe(row)
        self.assertEqual(clock.end_window(24.1, 8, boss=False)["entrySec"], 6.8)
        row["result"]["ready"]["submitted"] = True
        clock.observe(row)
        self.assertEqual(clock.end_window(24.1, 8, boss=False)["endSec"], 29.4)

    def test_confirm_short_only_on_matching_board_and_native_receipt(self):
        def finish():
            s = sample()
            self.assertEqual(s.select(), "end")
            board = [dict(uid=p["uid"], to=[p["row"], p["col"]], dir=p["dir"]) for p in s.model_state["self"]["board"]]
            board[0]["dir"] = "UP"
            receipt = dict(stageId=s.state.stage_id, row=9, col=1, handSlot=9, submitted=True)
            actions = [dict(uid=1, op="bench", receipt=receipt),
                       dict(uid=1, op="deploy", receipt=dict(receipt, round=9, facing="UP", facingSwipes=1))]
            proof = dict(round=9, signal="Battle.MultiReadyWaiting", clicks=1, confirmedPrompt=False)
            result = dict(sidecar=dict(ops=[]), rosterSource="alpha-ark", rosterUids=list(range(1, 9)),
                          layoutTiming=dict(fullSteps=5, selectedSteps=2),
                          layout=dict(board=board, round=9, stageId=s.state.stage_id, actions=actions),
                          ready=dict(submitted=True, startedRound=9, readyProof=proof))
            return s, dict(s.row, result=result)

        s, row = finish()
        economy.observe(s, row)
        self.assertEqual(s._economy_end["status"], "confirmed")
        self.assertTrue(row["economyClock"]["shortCompleted"])
        with self.assertRaises(RuntimeError):
            s.select()
        self.assertEqual(s.backend.policy.predict.call_count, 1)
        for fault in (
            lambda r: r["ready"].pop("readyProof"),
            lambda r: r["ready"]["readyProof"].update(clicks=2),
            lambda r: r["sidecar"].update(ops=[{"op": "sell"}]),
            lambda r: r["rosterUids"].pop(),
            lambda r: r["layout"]["board"][0].update(dir="RIGHT"),
            lambda r: r["layout"]["board"][1].update(to=[9, 8]),
            lambda r: r["layout"]["actions"][0]["receipt"].update(handSlot=8),
            lambda r: r["layout"]["actions"][1]["receipt"].update(round=8),
            lambda r: r["layout"]["actions"][1]["receipt"].update(submitted=False),
            lambda r: r["layoutTiming"].update(selectedSteps=1),
        ):
            s, row = finish()
            fault(row["result"])
            economy.observe(s, row)
            self.assertEqual(s._economy_end["status"], "unverified")
            self.assertFalse(row["economyClock"]["shortCompleted"])
            with self.assertRaises(RuntimeError):
                s.select()
        s, row = finish()
        row["result"]["layoutTiming"].update(selectedSteps=0)
        row["result"]["layout"] = dict(actions=[], skipped="clock", moves=5)
        economy.observe(s, row)
        self.assertEqual(row["economyClock"]["layout"], "skipped")
        self.assertFalse(row["economyClock"]["shortCompleted"])

    def test_only_checked_no_input_recovery_can_reconsider(self):
        for safe in (True, False):
            live = sample()
            live.select()
            live._desktop_recovery = (0, 9)
            result = dict(reason="layout_picker_missing", continuation="redecide", inputReplayed=not safe,
                          scan=dict(boardSource="screen"))
            economy.observe(live, dict(decision="prep recovery", round=9, result=result))
            if not safe:
                with self.assertRaises(RuntimeError):
                    live.select()
            else:
                self.assertEqual(live.select(), "buy")
                self.assertEqual(live.backend.counts["buys"], 1)


def _plan(s, backend, sidecar, detail):
    from harness.planning.layout import build_layout_state, calibrated_layout_tiles, plan_layout
    from harness.screen.deploy import read_board
    st = s.model_state
    field = st["self"]["deployField"]
    suffix = "" if field == "normal" else "." + field
    board = read_board(KIT / f"calib/board.{s.state.stage_id.split('_')[-1]}{suffix}.json")
    assert board["stageId"] == s.state.stage_id
    tiles = calibrated_layout_tiles(board)
    start = time.perf_counter()
    proposed = backend.plan_end(sidecar, st)
    assert proposed["ops"] == []
    roster = sorted(p["uid"] for p in st["self"]["board"])
    assert sorted(p["uid"] for p in proposed["board"]) == roster
    layout = {"board": [dict(uid=p["uid"], to=[p["row"], p["col"]], dir=p["dir"]) for p in proposed["board"]]}
    state = build_layout_state(s.track, st, roster, require_bonds=False,
                               side="R" if field == "bossRight" else None, boss_template=s.state.leader_template)

    def preflight(candidate):
        return len(plan_layout(s.track, state, candidate, tiles))

    entry = detail["commitSec"] - detail["entrySec"]
    before = time.perf_counter()
    chosen, info = timed_layout(s.clock, state, layout, proposed["adapterLayout"], preflight,
                                before + entry, field != "normal")
    elapsed = time.perf_counter()
    info.update(modelMs=round(1000*(before-start), 2), preflightMs=round(1000*(elapsed-before), 2),
                skipped=chosen is None)
    if chosen:
        assert preflight(chosen) == info["selectedSteps"]
        assert info["selectedSteps"] == info["fullSteps"] or field == "normal"
    return info


def replay():
    """Counterfactual decisions use only the archived proposal and its current board.

    Later positions in a round are independent inputs, never continuations of
    a hypothetical earlier END. No receipts are manufactured for new plans.
    """
    pc = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark"
    mu = ROOT / "runs/desktop/joint034-live-01-c/live/alpha-ark/game00/decisions.jsonl"
    os.chdir(KIT)
    os.environ["PATH"] = str(KIT / "runtime") + os.pathsep + os.environ["PATH"]
    sys.argv = sys.argv[:1]
    from harness.adapters.alpha import SOURCE
    from harness.catalog import NEWSIM_VERSION
    from harness.config import settings
    from harness.decision import checkpoint_backend
    from harness.sidecar import Sidecar
    engine = settings("paths").newsim_engine
    backend = checkpoint_backend(KIT / "models/alpha-ark/econ-v0.3.0")
    sc = Sidecar(str(engine), version=NEWSIM_VERSION, **backend.engine_options)
    decisions, receipts, probes = [], [], []
    try:
        backend.worker = start_layout_worker(engine, SOURCE, backend.policy.checkpoint.parent)
        for path in [pc / f"game{n:02}/decisions.jsonl" for n in (2, 3, 4, 5)] + [mu]:
            template = {}
            for line, raw in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
                row = json.loads(raw)
                if row.get("decision") == "enemy preview":
                    template[row["round"]] = row["result"].get("template")
                if (row.get("decision") != "prep" or "timeLeftSec" not in row or not row.get("alphaArk")
                        or not row["state"]["config"]["modeId"].startswith("mode_multi_")):
                    continue
                st, rnd = row["state"], row["round"]
                if path == mu and row["command"]["name"] == "end":
                    mark = dict(board=sorted(p["uid"] for p in st["self"]["board"]),
                                stage=st["match"]["stageId"], round=rnd)
                    result = row["result"]
                    record = dict(round=rnd, layout=economy.layout_result(result, mark, st["self"]),
                                  readyProof="readyProof" in result["ready"])
                    if rnd == 6:
                        native = Replay(st, row["timeLeftSec"], row["alphaArk"])
                        assert native.select() == "end" and "decisionSource" not in native.row
                        record["nativeReplan"] = _plan(native, backend, sc, dict(commitSec=row["timeLeftSec"],
                                                                               entrySec=6.8))
                        for key in ("fullSteps", "selectedSteps"):
                            assert record["nativeReplan"][key] == result["layoutTiming"][key]
                    receipts.append(record)
                if row["alphaArk"]["action"]["kind"] not in economy.OPTIONAL:
                    continue
                for adjusted in (False, True):
                    left = row["timeLeftSec"]
                    if adjusted:
                        if path != mu or left not in (78.93, 61.01):
                            continue
                        left = 29 if left == 78.93 else 40
                    s = Replay(st, left, row["alphaArk"], template.get(rnd))
                    command = s.select()
                    detail = s.row.get("economyClock")
                    report = dict(log=path.relative_to(ROOT).as_posix(), line=line, round=rnd, leftSec=left,
                                  original=row["alphaArk"]["action"], command=command, budget=detail)
                    if command == "end":
                        assert s.row["decisionSource"] == economy.SOURCE
                        report["planned"] = _plan(s, backend, sc, detail)
                    (probes if adjusted else decisions).append(report)
    finally:
        backend.close()
        sc.close()
    ends = [r for r in decisions if r["command"] == "end"]
    assert [r["leftSec"] for r in ends] == [85.48, 58.64]
    assert [r["layout"] for r in receipts] == ["unchanged", "full", "short"]
    assert [r["command"] for r in probes] == ["end", "buy"]
    return dict(offline=True, samples=len(decisions), endProposals=len(ends),
                caveat="Each sample replays a recorded AlphaArk proposal independently with a cold budget. "
                       "Assumes a clean tracker and visible paid shop, models END entry cost, runs the real "
                       "layout network and preflight only. Stress probes change time remaining. "
                       "Archive layout receipts do not establish Ready proof, wins or actual move duration.",
                decisions=decisions, stressProbes=probes, archiveLayouts=receipts)


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        print(json.dumps(replay(), ensure_ascii=False, indent=2))
    else:
        unittest.main()
