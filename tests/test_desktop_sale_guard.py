"""Exercise board removal callbacks with no device, game or native dependencies."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP/"tools"))
import desktop_sale_guard as sale


class SaleGuardTests(unittest.TestCase):
    def setUp(self):
        self.now, self.end = 101., 154.
        self.hud, self.rnd = "52", 6
        self.enterContext(patch.object(sale,"perf_counter",lambda:self.now))
        self.enterContext(patch.dict(sys.modules,{
            "maa.context":NS(ContextEventSink=object),
            "harness.screen.native":NS(Frame=lambda ctx,img:NS(text=lambda *a,**kw:self.hud)),
            "harness.screen.read":NS(screen_integer=lambda *a:self.rnd),
        }))
        self.piece = NS(uid=5,kind="chess",id="ordinary")
        self.loc = dict(area="board",key="9,8",piece=self.piece)
        self.session = s = NS(_recognizers={},desktop_pending_stop=None)
        self.live = s.desktop_wait_owner = NS(
            state=NS(game=0, round=6, reconnecting=False), gd=NS(boss_round=14,hidden_round=15),
            guard=NS(check=Mock(),pc=False),track=NS(_loc_by_uid=lambda uid:self.loc),
            clock=NS(_pending_at=100.,layout_reserve=lambda *a,**k:12),
            command=dict(name="sell",uid=5),row=dict(commandId="selected",reserveSec=23.7,
                replacementWindow=dict(uid=5,afterSec=17.5,reserveSec=23.7)),
            prep_deadline=lambda:self.end, _joint_ready_bounds=lambda:(154,120), start_prep_timer=Mock(),
            _removal=NS(rnd=6,piece=self.piece))
        s.live = NS(active=NS(live=self.live))
        self.box = (500,300,50,30)
        self.rec = NS(analyze=Mock(return_value=NS(box=self.box,detail=dict(before=dict(round=6)))))
        s._recognizers["ArkSell"] = NS(active=self.rec)
        self.tasker = self.live.tasker = NS(screen_recognizers=s,add_context_sink=Mock(return_value=12),
            remove_context_sink=Mock(), post_stop=Mock(return_value=object()))
        self.args = NS(node_name="Board.ClickSell",image=object())
        self.node = dict(action=dict(type="Click",param={}),repeat=1,pre_delay=0,post_delay=200)
        self.ctx = NS(tasker=self.tasker,get_task_job=lambda:NS(job_id=81),get_node_data=lambda *a:self.node)
        self.code = NS(run_task=self.native)
        self.install = (self.code,"Board.Sell","Board.ClickSell","ArkSell","sell")
        sale._install(*self.install)
        self.queue = lambda:None
        self.before_press = lambda:None
        self.reco_id = 99
        self.cancelled = None
        self.press = (0,520,310,1)
        self.sent = 0

    def pc(self):
        self.live.guard.pc = True
        self.session.desktop_pc_controller = self.live.controller = NS(
            held=set(),touch_down=Mock(return_value=True),touch_up=Mock(return_value=True),
            key_down=Mock(),key_up=Mock())
        return self.live.controller

    def native(self, tasker,name,override):
        listener = tasker.add_context_sink.call_args.args[0]
        result = self.rec.analyze(self.ctx,self.args)
        if result is not None:
            listener.on_raw_notification(self.ctx,"Node.Recognition.Succeeded",
                dict(name=self.args.node_name,task_id=81,reco_id=99,
                     reco_details=dict(name=self.args.node_name,reco_id=99,box=list(self.box))))
            if self.cancelled is not None:
                return NS(finished=lambda name:False,nodes=[])
            self.queue()
            listener.on_raw_notification(self.ctx,"Node.Action.Starting",
                dict(name=self.args.node_name,task_id=81,action_id=103,reco_id=self.reco_id))
            if not tasker.post_stop.called:
                if self.live.guard.pc:
                    port = self.live.controller
                    self.before_press()
                    self.sent += int(port.touch_down(*self.press))
                    port.touch_up(0)
                else:
                    self.sent += 1
        return NS(finished=lambda name:bool(self.sent),
                  nodes=[NS(action=NS(action_id=103),recognition=NS(reco_id=99))])

    def execute(self):
        self.code.run_task(self.tasker,"Board.Sell")
        return self.live.row.get("removalClock")

    def veto(self):
        with self.assertRaises(RuntimeError):
            self.execute()
        self.assertEqual(self.sent,0)
        self.assertNotIn("removalClock",self.live.row)

    def test_native_result_and_cleanup_even_after_repeat_installation(self):
        native = self.rec.analyze
        sale._install(*self.install)
        clock = self.execute()
        self.assertIs(self.rec.analyze,native)
        self.assertEqual((self.sent,clock["actionId"],clock["hudSec"]),(1,103,52))
        self.assertFalse(clock["localOnly"])
        self.tasker.remove_context_sink.assert_called_once_with(12)
        self.live.start_prep_timer.assert_called_once_with(6,100.,53.)

    def test_time_already_spent_not_charged_twice(self):
        self.end = 124.
        self.now = 105.
        clock = self.execute()
        self.assertEqual((clock["leftMs"],clock["requiredMs"]),(19000,18700))

    def test_queue_stall_before_press_protects_follow_up_window(self):
        self.end = 124.
        self.queue = lambda:setattr(self,"now",106.5)
        self.veto()
        self.tasker.post_stop.assert_called_once_with()
        self.assertIs(self.session.desktop_pending_stop,self.tasker.post_stop.return_value)
        self.tasker.remove_context_sink.assert_called_once_with(12)

    def test_elapsed_guard_and_pc_press_cost(self):
        self.pc()
        self.node["action"] = dict(type="LongPress",param=dict(duration=100))
        self.end = 124.
        self.queue = lambda:setattr(self,"now",106.25)
        self.veto()

    def test_shorter_hud_includes_elapsed_recognition_time(self):
        self.hud = "23"
        def recognize(ctx,args):
            self.now = 106.5
            return NS(box=self.box,detail=dict(before=dict(round=6)))
        self.rec.analyze = recognize
        self.veto()
        self.assertIs(self.rec.analyze,recognize)

    def test_wrong_round_and_missing_or_expired_adb_countdown(self):
        for rnd,hud in ((7,"52"),(None,"52"),(6,""),(6,"0"),(6,"121"),(6,"2")):
            with self.subTest(rnd=rnd,hud=hud):
                self.rnd,self.hud = rnd,hud
                self.veto()

    def test_unknown_pc_countdown_requires_valid_local_deadline(self):
        self.hud = ""
        self.pc()
        for value in (None, float("nan"), float("inf"), 123.7):
            self.end = value
            self.veto()
        self.end = 124.
        clock = self.execute()
        self.assertTrue(clock["localOnly"])
        self.assertIsNone(clock["hudSec"])

    def test_pc_rechecks_at_controller_after_native_authorization(self):
        for problem in ("late","stop","owner","slot","command","uid","wrong_point","lost_guard"):
            with self.subTest(problem=problem):
                self.setUp()
                port = self.pc()
                def stale():
                    if problem=="late":self.now=106.3
                    if problem=="stop":self.live.guard.check.side_effect=RuntimeError("stop")
                    if problem=="owner":self.session.desktop_wait_owner=None
                    if problem=="slot":self.loc["key"]="8,8"
                    if problem=="command":self.live.row["commandId"]="other"
                    if problem=="uid":self.piece.uid=6
                    if problem=="wrong_point":self.press=(0,550,310,1)
                    if problem=="lost_guard":self.session.desktop_pc_controller=None
                self.before_press=stale
                self.end=124.
                self.veto()
                port.touch_down.assert_not_called()
                port.touch_up.assert_not_called()

    def test_pc_uses_latest_budget_and_releases_forwarded_press_when_focus_is_lost(self):
        port = self.pc()
        self.end=124.
        self.before_press=lambda:setattr(self,"now",106.)
        def pressed(*a):
            self.live.guard.check.side_effect=RuntimeError("stop")
            return True
        port.touch_down.side_effect=pressed
        clock=self.execute()
        self.assertTrue(clock["pcPressChecked"])
        self.assertEqual((clock["spentMs"],clock["leftMs"],clock["requiredMs"]),(6000,18000,17700))
        port.touch_up.assert_called_once_with(0)

    def test_missing_pc_controller_and_conflicting_recognition_are_not_authority(self):
        self.live.guard.pc=True
        self.veto()
        self.live.guard.pc=False
        self.reco_id=99.0
        self.veto()
        self.tasker.post_stop.assert_called_once()

    def test_same_frame_observer_aborts_before_action(self):
        with patch("desktop_spectator.is_spectator",return_value=True) as blocked:
            self.veto()
        blocked.assert_called_once()
        self.tasker.post_stop.assert_called_once()

    def test_deadline_expires_before_action_is_copied(self):
        self.live.guard.check.side_effect=[None,None,RuntimeError("stop")]
        self.ctx.override_pipeline=lambda opts: setattr(self,"cancelled",opts) or True
        self.veto()
        self.assertEqual(self.cancelled["Board.ClickSell"]["action"],"DoNothing")
        self.tasker.post_stop.assert_not_called()

    def test_changed_task_ownership_or_location_cannot_click(self):
        self.queue = lambda:setattr(self.session,"desktop_wait_owner",object())
        self.veto()
        self.session.desktop_wait_owner = self.live
        self.queue = lambda:setattr(self,"loc",dict(self.loc,key="9,7"))
        self.veto()

    def test_ordinary_recognition_miss_not_a_receipt(self):
        self.rec.analyze.return_value = None
        self.assertIsNone(self.execute())
        self.tasker.post_stop.assert_not_called()
        self.assertEqual(self.sent,0)

    def test_desktop_owner_missing_and_stopped_guard(self):
        self.session.desktop_dispatch_required = True
        with patch.object(self.session,"desktop_wait_owner",None):
            self.veto()
        self.live.guard.check.side_effect = [None,None,RuntimeError("停止")]
        self.veto()
        self.tasker.post_stop.assert_called_once_with()

    def test_ambiguous_adb_result_still_spends_number(self):
        self.reco_id = 301
        self.veto()
        self.live.row = dict(self.live.row, commandId="retry")
        self.live.state.round = 7
        self.live._removal = NS(rnd=7,piece=self.piece)
        with self.assertRaisesRegex(RuntimeError, "重复出售"):
            self.execute()
        self.tasker.add_context_sink.assert_called_once()

    def test_pc_failure_after_forwarding_still_blocks_sale(self):
        port = self.pc()
        port.touch_down.side_effect = RuntimeError("lost receipt")
        with self.assertRaisesRegex(RuntimeError,"lost receipt"):
            self.execute()
        with self.assertRaisesRegex(RuntimeError,"重复出售"):
            self.execute()
        port.touch_down.assert_called_once()

    def test_pc_rejected_coordinate_does_not_spend_number(self):
        port = self.pc()
        self.press = (0,499,310,1)
        self.veto()
        port.touch_down.assert_not_called()
        self.press = (0,520,310,1)
        self.execute()
        self.assertEqual(self.sent,1)

    def test_adb_rechecks_when_another_request_won_during_recognition(self):
        def first(ctx,args):
            sale.check_sale(self.live,5,reserve=True,expected_game=0)
            return NS(box=self.box,detail=dict(before=dict(round=6)))
        self.rec.analyze = first
        self.ctx.override_pipeline = Mock(side_effect=lambda p: setattr(self,"cancelled",p) or True)
        self.veto()
        self.assertEqual(self.cancelled["Board.ClickSell"]["action"],"DoNothing")

    def test_other_uid_new_game_and_fresh_session(self):
        self.execute()
        sale.check_sale(self.live,6)
        self.live.state.game = 1
        with self.assertRaises(RuntimeError):
            sale.check_sale(self.live,5,reserve=True,expected_game=0)
        self.execute()
        self.assertEqual(self.sent,2)
        self.live.state.game = 0
        with self.assertRaisesRegex(RuntimeError,"重复出售"):
            self.execute()
        sale.check_sale(NS(state=self.live.state),5)
        for game,uid in ((False,5),(1,True),(-1,7),(0,0)):
            with self.assertRaises(RuntimeError):
                sale.check_sale(NS(state=NS(game=game)),uid)

    def test_joint_nested_unbound_board_sale_stops_before_open(self):
        self.session.desktop_dispatch_required = True
        self.live.command = dict(name="end")
        self.veto()
        self.session.desktop_dispatch_required = False
        self.live.req = dict(mode="joint")
        self.veto()
        self.tasker.add_context_sink.assert_not_called()

    def test_direct_withdrawal_keeps_its_post_delay(self):
        self.live.command = dict(name="move",uid=5,to=dict(area="hand",idx=3))
        self.session.live.active.live = NS(track=self.live.track,uid=5,options=dict(expected_round=6))
        self.session._recognizers["ArkWithdraw"] = NS(active=self.rec)
        self.args.node_name = "Withdraw.Click"
        self.node["post_delay"] = 300
        self.end = 124.
        self.queue = lambda:setattr(self,"now",106.25)
        module = NS(run_task=self.native)
        sale._install(module,"Withdraw.Board","Withdraw.Click","ArkWithdraw","move")
        with self.assertRaises(RuntimeError):
            module.run_task(self.tasker,"Withdraw.Board")
        self.assertEqual(self.sent,0)

    def test_inspection_and_layout_batches_are_not_intercepted(self):
        original = Mock()
        module = NS(run_task=original)
        sale._install(module,*self.install[1:])
        for name in ("Board.InspectSale","HandSale.Run"):
            self.assertIs(module.run_task(self.tasker,name),original.return_value)
        self.assertIs(module.run_task(NS(screen_recognizers=self.session),"Board.Sell"),original.return_value)
        self.tasker.add_context_sink.assert_not_called()


class ReassignedSaleTests(unittest.TestCase):
    def setUp(self):
        self.track = NS(hand=[None]*10,board={},temp=[])
        self.live = NS(track=self.track,state=NS(game=0))
        def locate(uid):
            for i,p in enumerate(self.track.hand):
                if p and p.uid==uid:
                    return dict(area="hand",idx=i,piece=p)
            for k,p in self.track.board.items():
                if p.uid==uid:
                    return dict(area="board",key=k,piece=p)
        self.track._loc_by_uid = locate
        self.track.hand[9] = self.card(1)

    def card(self,uid,cid="A"):
        return NS(uid=uid,id=cid,kind="chess")

    def sell(self,uid=1):
        sale.check_sale(self.live,uid,reserve=True,expected_game=self.live.state.game)
        self.track.hand[9] = None

    def blocked(self,uid):
        with self.assertRaisesRegex(RuntimeError,"来源"):
            sale.check_sale(self.live,uid)

    def delivery(self,uid,**changes):
        hand = NS(operator="A",uid=uid,slot=9,track=self.track,uids=set(),cascade=None,
                  route="bench",empty=True)
        ticket = NS(hand=hand,turn=(0,6),reward=False,picks=[],epoch=0,invalidated=False)
        self.live._pending_debit = ticket
        proof = dict(route="bench",id="A",slot=9,uid=uid,confidence=.98,emptyBefore=True,upgraded=False)
        for name,value in changes.items():
            if name in ("reward","turn","picks"):
                setattr(ticket,name,value)
            else:
                proof[name] = value
        sale.confirmed_delivery(self.live,ticket,proof)

    def test_interrupted_delivery_cannot_clear_a_new_identity(self):
        self.sell()
        self.track.hand[9] = self.card(2)
        self.live._desktop_ready_epoch = 1
        self.delivery(2)
        self.blocked(2)

    def test_same_address_unverified_new_number_at_both_gates(self):
        self.sell()
        self.track.hand[9] = self.card(2)
        self.blocked(2)
        with self.assertRaisesRegex(RuntimeError,"来源"):
            self.sell(2)
        self.assertEqual(self.live._desktop_sale_attempts,{(0,1)})

    def test_rescan_then_board_move_and_next_round_remain_uncertain(self):
        self.sell()
        self.track.hand[9] = self.card(2)
        sale.observe_roster(self.live)
        self.track.board["1,2"],self.track.hand[9] = self.track.hand[9],None
        self.live.state.round = 7
        self.blocked(2)
        self.live.state.game = 1
        sale.check_sale(self.live,2)

    def test_board_rescan_rejects_only_ambiguous_copy(self):
        self.track.board["4,8"] = self.card(4)
        sale.check_sale(self.live,4,reserve=True,expected_game=0)
        self.track.board["4,8"] = self.card(7)
        sale.observe_roster(self.live)
        self.blocked(7)
        self.track.board["4,8"] = self.card(8,"A-elite")
        sale.check_sale(self.live,8)
        self.track.board["4,8"] = self.card(1)
        self.track.hand[9] = None
        sale.check_sale(self.live,1)

    def test_known_same_name_overflow_is_not_a_new_copy(self):
        self.track.temp = [None]*5+[self.card(2)]
        self.sell()
        self.track.hand[9] = self.track.temp.pop()
        sale.observe_roster(self.live)
        self.sell(2)
        self.track.hand[9] = self.card(3)
        self.blocked(3)

    def test_conflict_follows_unattributable_new_copies_but_not_stable_peer(self):
        self.track.hand[8] = self.card(2)
        self.sell()
        self.track.hand[9] = self.card(3)
        sale.observe_roster(self.live)
        before = sale.before_roster(self.live)
        self.track.hand[5:] = [self.card(4),self.card(5),self.card(6,"B"),self.card(2),None]
        sale.observe_roster(self.live,before)
        for uid in (4,5):
            self.blocked(uid)
        for uid in (2,6):
            sale.check_sale(self.live,uid)

    def test_new_verified_purchase_does_not_erase_old_uncertainty(self):
        self.sell()
        self.track.hand[9] = self.card(2)
        sale.observe_roster(self.live)
        self.track.hand[7],self.track.hand[9] = self.track.hand[9],self.card(3)
        self.delivery(3)
        sale.observe_roster(self.live)
        self.sell(3)
        self.blocked(2)
        self.track.hand[9] = self.card(4)
        self.blocked(4)

    def test_unrelated_receipts_do_not_certify_replacements(self):
        for i,change in enumerate((dict(reward=True),dict(turn=(1,6)),dict(slot=8),dict(id="B"),
                                   dict(upgraded=True),dict(emptyBefore=False),dict(route="merge"),
                                   dict(confidence=.79),dict(confidence=float("nan")),dict(picks=[1]))):
            with self.subTest(change=change):
                if i==0:
                    self.sell()
                self.track.hand[9] = self.card(i+2)
                self.delivery(i+2,**change)
                self.blocked(i+2)

    def test_admission_is_bound_to_live_tracker(self):
        self.track.hand[7] = self.card(2)
        self.sell()
        self.track.hand[9],self.track.hand[7] = self.track.hand[7],None
        self.live.track = NS(**vars(self.track))
        self.blocked(2)

    def test_missing_sold_uid_before_first_refresh_still_tracks_other_slots(self):
        self.sell()
        previous = sale.before_roster(self.live)
        self.assertIsNotNone(previous)
        self.track.hand[8] = self.card(3)
        self.track.board["1,2"] = self.card(4)
        self.track.temp = [self.card(5)]
        sale.observe_roster(self.live, previous)
        self.assertEqual(self.live._desktop_sale_uncertain, {(0,3), (0,4), (0,5)})
        self.track.hand[3] = self.track.temp.pop()
        for uid in (3, 4, 5):
            self.blocked(uid)
            with self.assertRaisesRegex(RuntimeError, "来源"):
                sale.check_sale(self.live, uid, reserve=True, expected_game=0)
        self.assertEqual(self.live._desktop_sale_attempts, {(0,1)})

    def test_selling_known_peer_cannot_admit_unverified_replacement(self):
        self.track.hand[5] = self.card(2)
        self.sell()
        self.track.hand[4] = self.card(3)
        sale.check_sale(self.live, 2, reserve=True, expected_game=0)
        self.track.hand[5] = None
        self.blocked(3)
        self.track.hand[3] = self.card(4, "A-elite")
        sale.check_sale(self.live, 4)
        self.live.state.game = 1
        sale.check_sale(self.live, 3)

    def test_verified_delivery_may_move_but_cannot_vouch_for_another_uid(self):
        self.sell()
        self.track.hand[9] = self.card(3)
        self.delivery(3)
        previous = sale.before_roster(self.live)
        self.track.hand[8], self.track.hand[9] = self.track.hand[9], None
        self.track.hand[7] = self.card(4)
        sale.observe_roster(self.live, previous)
        sale.check_sale(self.live, 3)
        self.blocked(4)

    def test_missing_sold_uid_cannot_hide_tracker_or_game_switch(self):
        self.sell()
        previous = sale.before_roster(self.live)
        self.live.track = NS(**vars(self.track))
        with self.assertRaisesRegex(RuntimeError, "来源"):
            sale.observe_roster(self.live, previous)
        self.live.track = self.track
        self.live.state.game = 1
        with self.assertRaisesRegex(RuntimeError, "来源"):
            sale.observe_roster(self.live, previous)


class HandSaleTests(unittest.TestCase):
    """Open the hand details and exercise the final sale on a fake task."""

    class Handle(NS):
        """Allow the native score reader to weakly bind this synthetic frame."""

    def setUp(self):
        self.now = 101.
        self.frame = self.Handle(round=6, text=Mock(return_value="48"), spectator=False,
                                 identity=dict(id="ordinary", candidateIds=["ordinary"]))
        self.frame.results = {
            key: NS(name=key, algorithm="OCR", hit=True, filtered_results=[NS(text=value, score=.97)])
            for key, value in (("Board.CarriedName","甲"), ("Board.OperatorLevel","60"),
                               ("Round.Number","回合6"), ("Screen.PrepSeconds","48"))}
        self.buttons = [NS(box=(638, 358, 4, 4), text="出售", score=.95)]
        self.names = [NS(text="甲", score=.99)]
        self.frame.rows = lambda key, **kwargs: self.names

        def identity(reader, frame):
            rows = frame.rows("Board.CarriedName", expected="catalog")
            return dict(frame.identity, name=rows[0].text)

        def require_own(frame):
            if frame.spectator:
                raise RuntimeError("观战")

        self.enterContext(patch.object(sale, "perf_counter", lambda: self.now))
        self.enterContext(patch.dict(sys.modules, {
            "maa.context": NS(ContextEventSink=object),
            "harness.screen.native": NS(Frame=lambda ctx, image: image),
            "harness.screen.read": NS(screen_integer=lambda frame, *a: frame.round,
                                      chess_identity=identity),
            "desktop_spectator": NS(require_own=require_own),
        }))
        self.rec = NS(expected_round=6, inspect=False, source=(500, 600, 1, 1), name="甲",
                      sell_button=lambda frame, buttons: buttons[0].box,
                      identity_mismatch=False, analyze=self.original)
        self.session = s = NS(desktop_dispatch_required=True, _recognizers={"ArkHandSale": NS(active=self.rec)})
        self.port = port = NS(screen_recognizers=s, add_context_sink=Mock(return_value=42),
                              remove_context_sink=Mock(), post_stop=Mock(return_value=object()))
        self.piece = NS(kind="chess", id="ordinary", uid=7)
        self.origin = dict(area="hand", idx=1, piece=self.piece)
        self.removal = NS(rnd=6, stage="a", tasker=port, loc=self.origin, piece=self.piece)
        self.state = NS(game=0, round=6, stage_id="a", clock_round=6, end_round=None, reconnecting=False,
                        pending_action=dict(action="sell", round=6, areas=["hand"]))
        self.live = s.desktop_wait_owner = NS(
            tasker=port, reader=object(), req=dict(mode="joint"), a=NS(multi=True),
            slots={"hand":{"centersByView":{"normal":[(400,600),(500,600)]}}},
            _removal=self.removal, track=NS(_loc_by_uid=lambda uid: dict(self.origin)),
            state=self.state, gd=NS(boss_round=14,hidden_round=15), guard=NS(pc=False,check=Mock()),
            row=dict(commandId="one",round=6,reserveSec=21), command=dict(name="sell",uid=7),
            clock=NS(_pending_at=100.,layout_reserve=lambda *a,**kw:12),
            prep_deadline=lambda:155., _joint_ready_bounds=lambda:(155.,120), start_prep_timer=Mock())
        s.live = NS(active=NS(live=self.live))
        self.ctx = self.Handle(tasker=port, get_task_job=lambda:NS(job_id=3),
                      get_node_data=lambda name:dict(action=dict(type="Click",param={}),
                                                     repeat=1,pre_delay=0,post_delay=200))
        self.frame.context, self.frame.image = self.ctx, self.frame
        self.sent = []
        self.after_open = lambda:None
        self.code = NS(run_task=self.native)
        self.install = self.code,"HandSale.Run","HandSale.Click","ArkHandSale","sell"
        sale._install(*self.install)

    def original(self, ctx, args):
        if args.node_name == "HandSale.Click":
            self.rec.sell_button(args.image, self.buttons)
        box = self.rec.source if args.node_name=="HandSale.Open" else (640,360,1,1)
        return NS(box=box,detail=dict(round=6))

    def native(self, tasker, name, override):
        self.assertEqual(override["HandSale.Open"]["next"][1], sale._BLOCKED)
        sink = tasker.add_context_sink.call_args.args[0]
        def invoke(node,kind):
            return self.rec.analyze(self.ctx,NS(node_name=node, image=self.frame,
                                                 custom_recognition_param=sale.json.dumps(kind)))
        def halted():
            self.frame.round = 6
            self.frame.spectator = False
            self.frame.identity = dict(id="ordinary",candidateIds=["ordinary"])
            self.assertIsNone(invoke("HandSale.Click","sell"))
            self.assertIsNotNone(invoke(sale._BLOCKED,sale._BLOCKED))
            return NS(finished=lambda key:False,nodes=[])
        if invoke("HandSale.Open","open") is None:
            return halted()
        self.sent.append("open")
        self.after_open()
        result = invoke("HandSale.Click","sell")
        if result is None:
            return halted()
        proof = dict(name="HandSale.Click",task_id=3,reco_id=4,action_id=5)
        sink.on_raw_notification(self.ctx,"Node.Recognition.Succeeded",
            dict(proof,reco_details=dict(name="HandSale.Click",reco_id=4,box=list(result.box))))
        sink.on_raw_notification(self.ctx,"Node.Action.Starting",proof)
        self.sent.append("sell")
        return NS(finished=lambda key:key=="HandSale.Click",
                  nodes=[NS(action=NS(action_id=5),recognition=NS(reco_id=4))])

    def run_order(self):
        return self.code.run_task(self.port,"HandSale.Run")

    def blocked(self, opened=True):
        with self.assertRaises(RuntimeError):
            self.run_order()
        self.assertEqual(self.sent, ["open"] if opened else [])
        self.assertEqual(self.rec.analyze,self.original)
        self.assertNotIn("removalClock",self.live.row)
        self.assertNotIn("handSaleEvidence",self.live.row)

    def test_confirmed_hand_order_bound_once(self):
        sale._install(*self.install)
        self.run_order()
        self.assertEqual(self.sent,["open","sell"])
        self.assertEqual(self.rec.analyze,self.original)
        self.port.remove_context_sink.assert_called_once_with(42)
        self.assertNotIn("removalClock",self.live.row)
        fields = self.live.row["handSaleEvidence"]
        self.assertEqual((fields["hudSec"], fields["round"], fields["uid"], fields["slot"],
                          fields["taskId"], fields["recognitionId"], fields["actionId"], fields["commandId"]),
                         (48, 6, 7, 1, 3, 4, 5, "one"))
        self.assertTrue(fields["identityVerified"])
        self.assertEqual(fields["operatorId"], "ordinary")
        self.assertEqual(fields["scores"], dict(titleScore=.97, catalogNameScore=.99, levelScore=.97,
                                                roundScore=.97, timerScore=.97, buttonScore=.95))
        with self.assertRaises(RuntimeError):
            self.run_order()
        self.assertEqual(self.sent,["open","sell"])

    def test_weak_or_absent_evidence_cannot_dispatch(self):
        for key in (*self.frame.results, "button", "catalog"):
            with self.subTest(key=key):
                row = (self.buttons[0] if key=="button" else self.names[0] if key=="catalog"
                       else self.frame.results[key].filtered_results[0])
                with patch.object(row, "score", .949):
                    self.blocked()
                self.sent.clear()
                self.removal._hand_sale_started = False
        self.frame.results.pop("Board.OperatorLevel")
        self.blocked()

    def test_disagreeing_full_names_cannot_dispatch(self):
        self.names[0].text = "乙"
        self.blocked()

    def test_missing_evidence_on_end_turn_cannot_dispatch(self):
        self.live.command = dict(name="end")
        self.state.end_round = 6
        self.live.end = NS(rnd=6,stage="a",row=dict(round=6,decision="end recovery"))
        self.frame.results.clear()
        self.blocked()

    def test_rebuilt_hand_request_and_board_uid_share_budget(self):
        self.run_order()
        self.live._removal = NS(rnd=6,stage="a",tasker=self.port,loc=self.origin,piece=self.piece)
        self.live.row = dict(self.live.row,commandId="retry")
        self.state.end_round = 6
        self.live.end = NS(row={},rnd=6,stage="a")
        with self.assertRaisesRegex(RuntimeError,"重复出售"):
            self.run_order()
        self.assertEqual(self.sent,["open","sell"])
        self.port.add_context_sink.assert_called_once()

    def test_unsent_detail_allows_new_request(self):
        self.frame.identity = dict(id="elite",candidateIds=["elite"])
        self.blocked()
        self.live._removal = NS(rnd=6,stage="a",tasker=self.port,loc=self.origin,piece=self.piece)
        self.frame.identity = dict(id="ordinary",candidateIds=["ordinary"])
        self.run_order()
        self.assertEqual(self.sent,["open","open","sell"])

    def test_same_name_different_rank_stays_blocked_on_later_clean_frame(self):
        self.frame.identity = dict(id="elite",candidateIds=["elite"])
        self.blocked()

    def test_ambiguous_detail_does_not_fall_back_to_base(self):
        self.frame.identity = dict(id=None,candidateIds=["ordinary","elite"])
        self.blocked()

    def test_known_elite_intentionally_sold(self):
        self.piece.id = "elite"
        self.frame.identity = dict(id="elite",candidateIds=["elite"])
        self.run_order()
        self.assertEqual(self.sent,["open","sell"])

    def test_first_round_unreadable_even_with_native_expected_value(self):
        self.frame.round = None
        self.blocked(False)

    def test_second_round_changed(self):
        self.after_open = lambda:setattr(self.frame,"round",7)
        self.blocked()

    def test_second_frame_is_spectator(self):
        self.after_open = lambda:setattr(self.frame,"spectator",True)
        self.blocked()

    def test_previous_pc_wrapper_rejected_round(self):
        self.rec.reason = "round mismatch"
        self.after_open = lambda:setattr(self.rec,"_desktop_round_blocked",True)
        self.blocked()

    def test_hud_shortened_after_open(self):
        self.after_open = lambda:setattr(self.frame.text,"return_value","8")
        self.blocked()

    def test_local_clock_expires_during_recognition(self):
        self.after_open = lambda:setattr(self,"now",138.)
        self.blocked()

    def test_hand_slot_changed(self):
        self.after_open = lambda:self.origin.update(idx=0)
        self.blocked()

    def test_sale_for_another_uid(self):
        self.live.command["uid"] = 6
        self.blocked(False)

    def test_pending_request_replaced(self):
        self.after_open = lambda:setattr(self.state,"pending_action",dict(self.state.pending_action))
        self.blocked()

    def test_removal_replaced(self):
        self.after_open = lambda:setattr(self.live,"_removal",NS(**vars(self.removal)))
        self.blocked()

    def test_missing_session_owner(self):
        self.session.desktop_wait_owner = None
        self.blocked(False)

    def test_end_turn_removal_uses_own_source_and_deadline(self):
        self.live.command = dict(name="end")
        self.state.end_round = 6
        self.live.end = NS(rnd=6,stage="a",row=dict(round=6,decision="end recovery"))
        del self.live.row
        self.live.clock._pending_at = None
        self.run_order()
        self.assertEqual(self.sent,["open","sell"])
        proof, = self.live.end.row["endHandSales"]
        self.assertEqual((proof["uid"], proof["slot"], proof["operatorId"]), (7, 1, "ordinary"))
        self.assertEqual(proof["scores"]["buttonScore"], .95)

    def test_nonjoint_and_inspection_unchanged(self):
        raw = Mock()
        mod = NS(run_task=raw)
        sale._install(mod,*self.install[1:])
        self.rec.inspect = True
        self.assertIs(mod.run_task(self.port,"HandSale.Run",{"inspect":True}),raw.return_value)
        self.rec.inspect = self.session.desktop_dispatch_required = self.live.a.multi = False
        self.live.req["mode"] = "solo"
        self.assertIs(mod.run_task(self.port,"HandSale.Run"),raw.return_value)
        self.port.add_context_sink.assert_not_called()
        self.assertFalse(hasattr(self.removal,"_hand_sale_started"))


if __name__=="__main__":
    if sys.argv[1:]==["--dispatch"]:
        sys.path.insert(0,str(ROOT/"tests"))
        from replay_removal_dispatch import replay
        dest=Path(os.environ["ARK_REPLAY_OUTPUT"])/"removal"
        replay(dest)
    else:
        unittest.main()
