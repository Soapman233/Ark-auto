"""Offline failure injection for the real joint session, recovery and ledger."""
from contextlib import ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP / "tools"), str(KIT), str(ROOT / "tests")]
sys.path.append(str(ROOT / "tools"))
import desktop_reward_trace as archive
import desktop_joint
from desktop_core_guard import protect_core
from desktop_joint_audit import _paid_guard_evidence, _scan_evidence
from desktop_shop_recovery import ShopRecovery, repeats_paid
from desktop_worker import JointClock
import ladder_recovery as recovery
from test_desktop_facing_session import worker_session
from harness import live
from harness.adapters.alpha import AlphaBackend
from harness.core.actions import ACT
from harness.core.checkpoint import restore_track, load_checkpoint
from harness.screen.read import shop_reward_choices

MODE = "mode_multi_funny"
DATA = archive.BASE / "game00"


def fixture(case, session, seconds=54, deployed=7):
    app = object.__new__(session)
    old = load_checkpoint(DATA / "state.json")
    app.gd = live.load(live.NEWSIM_CATALOG).for_mode(MODE)
    app.rules = live.Rules(app.gd)
    app.track = live.Track(app.gd, legacy_equip_snapshot=False)
    assert restore_track(app.track,old)
    app.state = live.GameState(**old["state"])
    app.state._deadline = perf_counter()+seconds
    app.state.prep_expires_at = None
    app._prep_timer = ((app.state.game,7),perf_counter())
    app.clock, app.guard = JointClock(), NS(check=Mock(),pc=False)
    app.a = NS(start="attach",multi=True,field_check=False,save_battle_layout=False)
    app.req = dict(mode="joint", device="adb", token="127.0.0.1:16384", modeId=MODE, commander="band_amiya")
    app.facts = dict(start="current",multi=True,screen="preparation",limit=False,previous="Prep.ShopNext",
                     equipmentReward=False,rewardVisible=True,rewardPending=True,rewardKind=None,
                     fullScan=False,hasCheckpoint=False,loop=False,confirm=False,collected=False)
    app.events, app.choice_source = live.Events(), None
    app.reader = NS(reward_kind_hint="chess",preparation_frame=(None,None))
    app.tasker = NS(screen_recognizers=NS())
    app.stop_event, app.sc, app._fresh_opening = None, None, False
    app.save, app.log, app.io_battle = Mock(), Mock(), Mock()
    app.backend = AlphaBackend(Mock())
    app.observed = deepcopy(case["observed"])
    app.observed["self"]["deployCount"] = deployed
    app.model_state = deepcopy(app.observed)
    offers = app.model_state["self"]["shop"]
    choices = shop_reward_choices(offers["slots"],min_cards=1,reward_phase=True)
    _, _, slots = app.backend.reward_view(app.model_state,choices)
    app.command = deepcopy(case["command"])
    idx = app.command["slot"]
    app.reward_slot = slots[idx]
    app.offer = offers["rewardOffer"]["slots"][idx]
    app.action, app.row = 41+idx, dict(round=7, action="reward", decision="recruitment reward", command=app.command)
    app.row.update(actionId=app.action, commandId=f"{app.action:032x}")
    return app


def paid_observation(app):
    after = deepcopy(app.observed)
    after["self"]["shop"].update(rewardOffer=None,rewardPending=False,rewardPhase=False,
        slots=[None, dict(kind="chess",id="chess_char_1_14_a",price=2,sold=False),None,None,None])
    return after


def selected(case):
    order = NS(expected_round=7, slot=3, expected_id=case["selected"]["id"], expected_price=0, reward_kind="chess")
    read = lambda *_: dict(position=case["position"],purchase=case["selected"])
    assert recovery._selected(archive.as_job(case["nodes"]),order,read) is None
    # Remove the historical reopen and second input ONLY in this counterfactual.
    one = archive.as_job(case["nodes"][:3]+case["nodes"][5:])
    purchase = recovery._selected(one,order,read)
    assert purchase == case["selected"]
    return recovery._SelectedOnly(purchase,True)


def inventory(app, bench=None):
    # Synthetic post-merge board and rack. No complete R7 post-action scan exists.
    pieces = []
    for tile, piece in app.track.board.items():
        if tile == "12,5":
            continue
        r,c = map(int,tile.split(","))
        cid = "chess_char_1_10_b" if tile=="9,3" else piece.id
        pieces.append(dict(row=r,col=c,id=cid,candidateIds=[cid],facing=piece.dir,kind="chess"))
    hand = list(bench) if bench else [dict(screenSlot=i,status="empty") for i in range(8)]
    if not bench:
        hand.append(dict(screenSlot=8,status="occupied",kind="chess",id=app.offer["id"]))
    hand.append(dict(screenSlot=9,status="occupied",kind="token",id=app.track.hand[9].id))
    for row in hand:
        if row.get("id"):
            row["candidateIds"] = [row["id"]]
    return dict(round=7,funds=2,remaining=1,board=pieces,hand=hand,boardSource="screen",facingSource="field",
                temp=[dict(screenSlot=i,status="empty") for i in range(5)], unreadTiles=[],totalMs=1)


class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case, cls.session = archive.trace(), worker_session()

    def make(self, seconds=54, deployed=7):
        app = fixture(self.case,self.session,seconds,deployed)
        app.ready_battle = Mock(return_value=dict(startedRound=7,submitted=True,readyProof=dict(
            clicks=1,round=7,signal="Battle.MultiReadyWaiting",confirmedPrompt=False)))
        return app

    def recover(self,app,alter=None,error=None):
        first = paid_observation(app)
        second = deepcopy(first)
        if alter:
            alter(second)
        with patch("desktop_recovery._frame",side_effect=[first,second]), \
                patch("desktop_shop.clear_paid_shop",return_value=True):
            return recovery._recover(app,error or selected(self.case),app.guard.check)

    def test_reject_double_input_and_wrong_mapping(self):
        app = self.make()
        self.assertEqual((app.command["slot"],app.reward_slot,app.offer["id"]),
                         (3,3,"chess_char_4_01_a"))
        app.command.update(slot=2)
        self.assertFalse(self.recover(app))
        app.ready_battle.assert_not_called()
        self.assertFalse(app.log.called)

    def test_one_selection_is_bound_to_the_controller(self):
        data = self.case
        order = NS(expected_round=7,slot=3,expected_id=data["selected"]["id"],expected_price=0,reward_kind="chess")
        read = lambda *_: dict(position=data["position"],purchase=data["selected"])
        for action in ("Click","LongPress","LongPressKey","Swipe"):
            nodes = deepcopy(data["nodes"][:3]+data["nodes"][5:])
            nodes[2]["action"] = action
            job = archive.as_job(nodes)
            for pc in (True,False):
                self.assertEqual(recovery._selected(job,order,read,pc=pc),
                                 data["selected"] if action==("LongPress" if pc else "Click") else None)

    def test_forced_scan_never_reuses_premerge_ids(self):
        app = self.make()
        self.assertEqual(app.track.deployed_chess_count(),8)
        app.facts["rewardVisible"] = False
        self.assertTrue(self.recover(app))
        self.assertIsNone(app.reader.reward_kind_hint)
        self.assertEqual(app.log.call_args.args[0]["result"]["continuation"],"rescan")
        self.assertFalse(self.recover(app))
        with self.assertRaisesRegex(RuntimeError,"旧阵容"):
            ShopRecovery.io_decide(app)
        app.observed = paid_observation(app)
        app.facts.update(rewardVisible=False,rewardPending=False)
        with patch("harness.screen.holdings.scan_holdings",return_value=inventory(app)) as scan:
            row = app.refresh_holdings(app.observed,dict(stageId=app.state.stage_id))
        self.assertEqual(scan.call_args.kwargs["areas"],{"hand","board","temp"})
        self.assertEqual(scan.call_args.kwargs["saved_ids"],{})
        self.assertIsNone(scan.call_args.kwargs["rack_slots"])
        self.assertTrue(row["shopReconciled"])
        self.assertFalse(app.state.dirty_areas)
        self.assertEqual(app.track.deployed_chess_count(),7)
        self.assertEqual(app.track.hand[8].id,app.offer["id"])
        app.ready_battle.assert_not_called()

    def test_clock_shortened_between_steps(self):
        app = self.make(deployed=8)
        self.assertTrue(self.recover(app))
        row = app.log.call_args.args[0]
        app.observed = paid_observation(app)
        app.facts.update(rewardVisible=False,rewardPending=False)
        app.state._deadline = perf_counter()+36
        app.io_ledger()
        self.assertTrue(app.facts["readyBeforeScan"])
        app.io_budget_ready()
        ready = app.log.call_args.args[0]
        self.assertTrue(_scan_evidence([row,ready],"adb",MODE,True))
        self.assertEqual(ready["reserveSec"],42)
        self.assertFalse(_scan_evidence([ready],"adb",MODE,True))
        app.ready_battle.assert_called_once()

    def test_unverified_board_does_not_reach_policy(self):
        for issue in ("wrong_round","empty_shop","lost_slot","deploy","failed_scan","no_time","partial"):
            with self.subTest(issue=issue):
                app = self.make()
                self.assertTrue(self.recover(app))
                app.observed = view = paid_observation(app)
                app.facts.update(rewardVisible=False,rewardPending=False)
                if issue=="wrong_round": view["match"]["round"]=8
                if issue=="lost_slot": app.state.dirty_areas.remove("hand")
                if issue=="empty_shop": view["self"]["shop"]["slots"]=[None]*5
                if issue=="deploy": view["self"]["deployCount"]=8
                if issue=="no_time": app.state._deadline = perf_counter()+40
                scan=inventory(app)
                if issue=="failed_scan": scan["unreadTiles"]=[[9,8]]
                if issue=="partial": scan["boardSource"]="track"
                with patch("harness.screen.holdings.scan_holdings",return_value=scan):
                    if issue=="failed_scan":
                        self.assertFalse(app.refresh_holdings(view,dict(stageId=app.state.stage_id))["applied"])
                    else:
                        with self.assertRaises(RuntimeError):
                            app.refresh_holdings(view,dict(stageId=app.state.stage_id))
                with self.assertRaises(RuntimeError):
                    ShopRecovery.io_decide(app)
                app.ready_battle.assert_not_called()

    def test_short_full_field_ready_requires_distinct_checks_and_receipt(self):
        app = self.make(30,8)
        self.assertTrue(self.recover(app))
        report=app.log.call_args.args[0]["result"]
        self.assertEqual(report["continuation"],"ready")
        self.assertEqual(report["verifiedBoard"],report["confirmedBoard"])
        self.assertEqual(app.state.dirty_areas,["board","hand","temp"])
        app.io_battle.assert_called_once()
        self.assertFalse(self.recover(app))
        app.ready_battle.assert_called_once()
        for alter in (lambda x:x["self"].update(deployCount=7),lambda x:x["self"].update(lp=24),
                      lambda x:x["self"]["shop"].update(rewardPending=True)):
            app=self.make(30,8)
            self.assertFalse(self.recover(app,alter))
            app.ready_battle.assert_not_called()
        for sec,count in ((30,7),(5,8)):
            app=self.make(sec,count)
            self.assertFalse(self.recover(app))
            app.ready_battle.assert_not_called()

    def test_stop_and_invalid_receipts_never_retry(self):
        app=self.make(30,8)
        app.guard.check.side_effect=RuntimeError("stop")
        with self.assertRaisesRegex(RuntimeError,"stop"):
            self.recover(app)
        app.ready_battle.assert_not_called()
        for wrong in (dict(startedRound=8),dict(submitted=False),dict(readyProof={}),dict(alreadyTracked=True)):
            app=self.make(30,8)
            app.ready_battle.return_value.update(wrong)
            with self.assertRaisesRegex(RuntimeError,"回执"):
                self.recover(app)
            self.assertFalse(self.recover(app))
            app.ready_battle.assert_called_once()
            app.io_battle.assert_not_called()

    def paid_rescan(self, change=None, before="chess_char_2_02_a", after=None, prior=None, *, short=False):
        app = self.make(deployed=7 if short else 8)
        if short:
            app.track.board.pop("12,5")
        app.observed = paid_observation(app)
        cards = app.observed["self"]["shop"]["slots"]
        cards[2] = dict(cards[1])
        cards[3] = dict(cards[1], id="chess_char_1_16_a")
        app.model_state, first, latest = (deepcopy(app.observed) for _ in range(3))
        if change:
            change(*(v["self"]["shop"]["slots"] for v in (app.observed, app.model_state, first, latest)))
        app.facts.update(rewardVisible=False,rewardPending=False,command="buy")
        app.command = dict(name="buy",slot=1)
        app.track.hand[8] = app.track._new("chess",before)
        uid = app.track.hand[8].uid
        if prior:
            app.core_conflicts = {uid:"折光"}
            state = app.state
            game = state.game if prior=="same" else state.game+1
            app._reserve_origins = {uid:(app.track,game,state.mode_id,state.band_id,"折光")}
        buy = dict(self.case["selected"],slot=1,screenSlot=2,price=2,id=cards[1]["id"])
        with patch("desktop_recovery._frame",return_value=first), \
                patch("desktop_shop.clear_paid_shop",return_value=True):
            self.assertTrue(recovery._recover(app,recovery._SelectedOnly(buy,False),app.guard.check))
        app.observed = latest
        row = self.force_rescan(app, after or before)
        app.ready_battle.assert_not_called()
        app.model_state = deepcopy(latest)
        return app,row,uid

    def force_rescan(self, app, reserve):
        # Hold deployed cards fixed. Only the reserve slot is disputed.
        scan = inventory(app)
        scan["remaining"] = app.observed["self"]["deployCap"] - app.track.deployed_chess_count()
        scan["board"] = [dict(row=p["row"],col=p["col"],id=p["id"],candidateIds=[p["id"]],
                              facing=p["dir"],kind="chess") for p in app.track.to_screen()["self"]["board"]]
        scan["hand"][8].update(id=reserve,candidateIds=[reserve])
        with patch("harness.screen.holdings.scan_holdings",return_value=scan) as read:
            row = app.refresh_holdings(app.observed,dict(stageId=app.state.stage_id))
        self.assertEqual(read.call_args.kwargs["areas"],{"board","hand","temp"})
        self.assertEqual(read.call_args.kwargs["saved_ids"],{})
        self.assertTrue(row["shopReconciled"])
        self.assertFalse(app.state.dirty_areas)
        self.assertIsNone(app._shop_rescan)
        return row

    def test_duplicate_with_open_deployment_keeps_only_the_ready_window(self):
        for boss, left, allowed in ((False, 54, False), (False, 12.01, False),
                                    (False, 12, True), (False, 9, True), (False, 5, False),
                                    (True, 26, True), (True, 26.01, False)):
            with self.subTest(boss=boss, left=left):
                app, _, _ = self.paid_rescan(short=True)
                self.assertEqual(app.track.deployed_chess_count(), 7)
                if boss:
                    app.gd = NS(boss_round=app.state.round, hidden_round=15)
                app.command = dict(name="buy",slot=1)
                app.row = dict(decision="prep",action="buy",command=app.command,state=app.model_state)
                with patch.object(live.Live,"io_decide"), patch("desktop_recovery._remaining",return_value=left):
                    if allowed:
                        ShopRecovery.io_decide(app)
                        self.assertEqual(app.command,{"name":"ready"})
                        self.assertEqual(app.row["decisionSource"],"shop-guard")
                        self.assertEqual(app.row["proposedCommand"],{"name":"buy","slot":1})
                    else:
                        with self.assertRaisesRegex(RuntimeError,"重复购卡.*未满编"):
                            ShopRecovery.io_decide(app)
                        self.assertNotIn("decisionSource",app.row)
                app.ready_battle.assert_not_called()
                with patch.object(live.Live,"_buy") as send, self.assertRaisesRegex(RuntimeError,"重复"):
                    app._buy(ACT["BUY"]+1,app.model_state)
                send.assert_not_called()

    def test_short_duplicate_never_overrides_unverified_clock_or_counts(self):
        for fault in ("unknown","expired","round","mismatch","invalid","over","stop","other"):
            with self.subTest(fault=fault):
                app, _, _ = self.paid_rescan(short=True)
                app.state._deadline = perf_counter()+9
                app.command = dict(name="buy",slot=3 if fault=="other" else 1)
                app.row = dict(decision="prep",action="buy",command=app.command,state=app.model_state)
                if fault=="unknown": app.state._deadline = None
                if fault=="expired": app.state._deadline = perf_counter()-1
                if fault=="round": app.state.clock_round -= 1
                if fault=="mismatch": app.observed["self"]["deployCap"] = 7
                if fault=="invalid": app.model_state["self"]["deployCap"] = 8.0
                if fault=="over":
                    for view in (app.observed,app.model_state):
                        view["self"]["deployCap"] = 13
                if fault=="stop": app.guard.check.side_effect = RuntimeError("stop")
                with patch.object(live.Live,"io_decide"):
                    if fault=="other":
                        ShopRecovery.io_decide(app)
                        self.assertEqual(app.command,{"name":"buy","slot":3})
                    else:
                        with self.assertRaisesRegex(RuntimeError,"重复购卡|stop"):
                            ShopRecovery.io_decide(app)
                    self.assertNotIn("decisionSource",app.row)
                app.ready_battle.assert_not_called()

    def test_paid_reselection_requires_an_independently_verified_copy(self):
        def move(original, model, first, latest):
            latest[3], latest[1] = latest[1], None

        for case, change, slot, blocked in (
                ("repriced", lambda *views: views[3][1].update(price=1), 1, True),
                ("moved", move, 3, True),
                ("missing original", lambda *views: views[0][2].update(sold=True), 2, True),
                ("model mismatch", lambda *views: views[1][2].update(price=1), 2, True),
                ("first mismatch", lambda *views: views[2][2].update(price=1), 2, True),
                ("model omits target", lambda *views: views[1][1].update(sold=True), 2, True),
                ("first omits target", lambda *views: views[2][1].update(sold=True), 2, True),
                ("rescan mismatch", lambda *views: views[3][2].update(price=1), 2, True),
                ("verified copy", None, 2, False),
                ("unrelated", None, 3, False)):
            with self.subTest(case=case):
                app,row,_ = self.paid_rescan(change)
                self.assertFalse(row.get("coreConflicts"))
                buy = dict(name="buy",slot=slot)
                app.command = buy.copy()
                app.row = dict(decision="prep",action="buy",command=app.command,state=app.model_state)
                with patch.object(live.Live,"io_decide"):
                    ShopRecovery.io_decide(app)
                self.assertEqual(app.command,{"name":"ready"} if blocked else buy)
                with patch.object(live.Live,"_buy") as submit:
                    if blocked:
                        with self.assertRaisesRegex(RuntimeError,"重复"):
                            ShopRecovery._buy(app,1,app.observed,slot=slot)
                        submit.assert_not_called()
                    else:
                        ShopRecovery._buy(app,1,app.observed,slot=slot)
                        submit.assert_called_once_with(1,app.observed,slot=slot)

    def test_forced_scan_preserves_core_conflict_on_reassignment(self):
        for prior in (None,"same","other"):
            with self.subTest(prior=prior):
                before = "chess_char_2_02_a" if prior else "chess_char_2_01_b"
                after = "chess_char_1_13_a" if prior else "chess_char_2_01_a"
                app,row,old = self.paid_rescan(before=before,after=after,prior=prior)
                piece = app.track.hand[8]
                self.assertEqual(piece.id,after)
                self.assertNotEqual(piece.uid,old)
                if prior=="other":
                    self.assertNotIn(piece.uid,app.core_conflicts)
                    self.assertFalse(row.get("coreConflicts"))
                    continue
                self.assertEqual(row.get("coreConflicts"),{piece.uid:"折光"})
                self.assertEqual(app.core_conflicts[piece.uid],"折光")
                app.command = dict(name="sell",uid=piece.uid)
                app.row = dict(decision="prep",command=app.command,state=app.track.to_screen())
                with self.assertRaisesRegex(ValueError,"身份冲突.*折光"):
                    protect_core(app)

    def test_paid_copy_consumed_once_even_on_stale_shop(self):
        def triple(*views):
            for slots in views:
                slots[3] = dict(slots[1])

        for sold in (False, True):
            with self.subTest(sold=sold):
                app, scan, _ = self.paid_rescan(triple)
                rows = [app.log.call_args.args[0], dict(decision="holdings refresh", round=7, result=scan)]
                self.assertEqual(set(app._shop_copies), {2,3})
                first = dict(decision="prep", round=7, command=dict(name="buy", slot=2),
                             state=deepcopy(app.model_state), action="buy")
                receipt = dict(submitted=not sold, slot=2, round=7, fundsBefore=2)
                if sold:
                    receipt["reason"] = "sold"
                with patch("harness.screen.shop.buy_slot", return_value=receipt) as send, \
                        patch.object(app, "record_gain", return_value=True) as gain:
                    first["result"] = app._buy(ACT["BUY"]+2, app.model_state)
                    self.assertEqual(first["result"], receipt)
                    self.assertEqual(set(app._shop_copies), {3})
                    self.assertEqual(gain.call_count, int(not sold))
                    # New observations can retain a stale listing before or
                    # after recognition of the debit. Neither restores it.
                    with patch.object(live.Live, "io_read"):
                        for funds in (2, 0, 0):
                            app.observed = deepcopy(first["state"])
                            app.observed["self"]["funds"] = funds
                            ShopRecovery.io_read(app, "Screen.ReadPreparation")
                            self.assertTrue(repeats_paid(app, app.observed, 2))
                            self.assertFalse(repeats_paid(app, app.observed, 3))
                            with self.assertRaisesRegex(RuntimeError, "重复"):
                                app._buy(ACT["BUY"]+2, app.observed, slot=2)
                    send.assert_called_once()
                    self.assertEqual(gain.call_count, int(not sold))
                app.command = dict(name="buy", slot=2)
                app.row = dict(first, command=app.command)
                with patch.object(live.Live, "io_decide"):
                    ShopRecovery.io_decide(app)
                self.assertEqual(app.command, {"name":"ready"})
                self.assertEqual(app.row["decisionSource"], "shop-guard")
                self.assertTrue(_paid_guard_evidence([*rows, first, app.row]))
                self.assertFalse(_paid_guard_evidence([*rows, first, deepcopy(first)]))
                with patch("harness.screen.shop.buy_slot", return_value=dict(submitted=False)) as send:
                    app._buy(ACT["BUY"]+3, app.model_state, slot=3)
                    self.assertEqual(send.call_count, 1)
                self.assertEqual(app._shop_copies, {})
                app.state.round += 1
                self.assertFalse(repeats_paid(app, app.model_state, 2))

    def test_paid_copy_rescan_does_not_rearm_consumed_slot(self):
        for unsent in (True, False):
            with self.subTest(unsent=unsent):
                app, _, _ = self.paid_rescan()
                verified = app.log.call_args.args[0]["result"]["verifiedBoard"]
                with patch("harness.screen.shop.buy_slot", return_value=dict(submitted=False, reason="sold"),
                           side_effect=recovery._NoPurchaseInput() if unsent else None) as send:
                    if unsent:
                        with self.assertRaises(recovery._NoPurchaseInput):
                            app._buy(ACT["BUY"]+2, app.model_state)
                    else:
                        app._buy(ACT["BUY"]+2, app.model_state)
                    app._shop_rescan = ((app.state.game, app.state.round), verified, app.state.shop_level)
                    app.mark_holdings_dirty("board", "hand", "temp")
                    with self.assertRaisesRegex(RuntimeError, "重复"):
                        app._buy(ACT["BUY"]+2, app.model_state)
                    send.assert_called_once()
                self.force_rescan(app, app.track.hand[8].id)
                self.assertEqual(repeats_paid(app, app.observed, 2), not unsent)

    def test_paid_copy_reserves_decision_balance_and_drops_revoked_no_input(self):
        app, _, _ = self.paid_rescan()
        # A later command has its own budget, independent of the interrupted tap.
        app.observed["self"]["funds"] = app.model_state["self"]["funds"] = 5

        def native(tasker, reader, slot, **kwargs):
            ticket = reader._shop_copy
            self.assertIs(ticket.owner, app)
            self.assertEqual((ticket.slot, ticket.funds), (2, 5))
            self.assertNotIn(slot, app._shop_copies)
            ticket.revoked = True
            raise recovery._NoPurchaseInput()

        with patch("harness.screen.shop.buy_slot", side_effect=native):
            with self.assertRaises(recovery._NoPurchaseInput):
                app._buy(ACT["BUY"]+2, app.model_state, slot=2)
        self.assertFalse(hasattr(app.reader, "_shop_copy"))
        self.assertNotIn(2, app._shop_copies)
        self.assertTrue(repeats_paid(app, app.model_state, 2))

    def test_paid_copy_only_no_input_can_preserve_unchanged_quote(self):
        for fault in ("unsent", "repriced", "rescan", "round", "selected", "uncertain", "gain"):
            with self.subTest(fault=fault):
                app, _, _ = self.paid_rescan()
                quoted = dict(app._shop_copies)
                self.assertEqual(set(quoted), {2})

                def native(*args, **kwargs):
                    # A re-entrant route cannot submit the same slot either.
                    self.assertNotIn(2, app._shop_copies)
                    with self.assertRaisesRegex(RuntimeError, "重复"):
                        app._buy(ACT["BUY"]+2, app.model_state, slot=2)
                    if fault == "gain":
                        return dict(submitted=True, fundsBefore=2, slot=2, round=7)
                    if fault == "selected":
                        raise recovery._SelectedOnly(dict(slot=2), False)
                    if fault == "uncertain":
                        raise RuntimeError("unknown purchase result")
                    if fault == "repriced":
                        app.observed["self"]["shop"]["slots"][2]["price"] = 1
                    if fault == "rescan":
                        app._shop_copies = {}
                    if fault == "round":
                        app.state.round += 1
                    raise recovery._NoPurchaseInput()

                expected = (recovery._SelectedOnly if fault == "selected" else
                            RuntimeError if fault in ("uncertain", "gain") else recovery._NoPurchaseInput)
                with patch("harness.screen.shop.buy_slot", side_effect=native) as send, \
                        patch.object(app, "record_gain", side_effect=RuntimeError("after submit")):
                    with self.assertRaises(expected):
                        app._buy(ACT["BUY"]+2, app.model_state, slot=2)
                    send.assert_called_once()
                self.assertEqual(app._shop_copies, quoted if fault == "unsent" else {})
                if fault == "unsent":
                    self.assertFalse(repeats_paid(app, app.model_state, 2))
                elif fault != "round":
                    self.assertTrue(repeats_paid(app, app.model_state, 2))

    def test_paid_target_rejected_at_inference_and_submission(self):
        app=self.make(deployed=8)
        app.observed = paid_observation(app)
        app.model_state = deepcopy(app.observed)
        app.facts.update(rewardVisible=False,rewardPending=False,command="buy")
        app.command = dict(name="buy",slot=1)
        buy = dict(self.case["selected"],slot=1,screenSlot=2,price=2,id="chess_char_1_14_a")
        self.assertTrue(self.recover(app,error=recovery._SelectedOnly(buy,False)))
        recovered=app.log.call_args.args[0]
        self.assertTrue(repeats_paid(app,app.observed,1))
        app._shop_rescan = None
        app.state.dirty_areas = []
        with patch.object(live.Live,"io_decide"):
            ShopRecovery.io_decide(app)
        self.assertEqual(app.command,{"name":"ready"})
        checked=dict(app.row,state=app.model_state,decision="prep")
        scan=dict(decision="holdings refresh",result=dict(shopReconciled=True))
        self.assertTrue(_paid_guard_evidence([recovered,scan,checked]))
        self.assertFalse(_paid_guard_evidence([recovered,checked]))
        self.assertFalse(_paid_guard_evidence([recovered,scan,dict(checked,decisionSource=None,
                                                                  command=dict(name="buy",slot=1))]))
        with self.assertRaisesRegex(RuntimeError,"重复"):
            app._buy(1,app.observed,slot=1)
        app.observed["self"]["shop"]["slots"][1]["id"]="other"
        self.assertFalse(repeats_paid(app,app.observed,1))
        app.state.round=8
        self.assertFalse(repeats_paid(app,app.model_state,1))


if __name__ == "__main__":
    unittest.main()
