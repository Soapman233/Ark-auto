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
        self.piece = NS(uid=5)
        self.loc = dict(area="board",key="9,8",piece=self.piece)
        self.session = s = NS(_recognizers={},desktop_pending_stop=None)
        self.live = s.desktop_wait_owner = NS(
            state=NS(game=0, round=6, reconnecting=False), gd=NS(boss_round=14,hidden_round=15),
            guard=NS(check=Mock(),pc=False),track=NS(_loc_by_uid=lambda uid:self.loc),
            clock=NS(_pending_at=100.,layout_reserve=lambda *a,**k:12),
            command=dict(name="sell",uid=5),row=dict(reserveSec=23.7,
                replacementWindow=dict(uid=5,afterSec=17.5,reserveSec=23.7)),
            prep_deadline=lambda:self.end, _joint_ready_bounds=lambda:(154,120), start_prep_timer=Mock(),
            _removal=NS(rnd=6,piece=self.piece))
        s.live = NS(active=NS(live=self.live))
        self.rec = NS(analyze=Mock(return_value=NS(detail=dict(before=dict(round=6)))))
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
        self.sent = 0

    def native(self, tasker,name,override):
        listener = tasker.add_context_sink.call_args.args[0]
        result = self.rec.analyze(self.ctx,self.args)
        if result is not None:
            self.queue()
            listener.on_raw_notification(self.ctx,"Node.Action.Starting",
                dict(name=self.args.node_name,task_id=81,action_id=103))
            if not tasker.post_stop.called:
                self.sent += 1
        return NS(finished=lambda name:bool(self.sent),nodes=[NS(action=NS(action_id=103))])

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
        self.live.guard.pc = True
        self.node["action"] = dict(type="LongPress",param=dict(duration=100))
        self.end = 124.
        self.live.guard.check.side_effect = [None,None,None]
        self.queue = lambda:setattr(self,"now",106.25)
        self.veto()

    def test_shorter_hud_includes_elapsed_recognition_time(self):
        self.hud = "23"
        def recognize(ctx,args):
            self.now = 106.5
            return NS(detail=dict(before=dict(round=6)))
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
        self.live.guard.pc = True
        for value in (None, float("nan"), float("inf"), 123.7):
            self.end = value
            self.veto()
        self.end = 124.
        clock = self.execute()
        self.assertTrue(clock["localOnly"])
        self.assertIsNone(clock["hudSec"])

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


if __name__=="__main__":
    unittest.main()
