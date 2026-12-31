"""No native libraries required. Exercise the real observation and route wrappers."""
import copy
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(APP/"tools"))
import desktop_pc_continuity as pc
import desktop_pc_stage as stage
import desktop_recovery as recovery


class Reader:
    slots = {"buttons":{"refresh":{"roi":[1135,463,130,44]}}}
    mode_id_hint = stage.MODE
    stage_hint = stage.M02
    mode_records = {stage.MODE:dict(rounds={str(i):dict(prepTime=100) for i in range(1,16)})}

    def resolve_stage(self, frame, mode=None):
        return self.stage_hint


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        reader = Reader()
        self.assertTrue(stage.install(reader))
        self.owner = NS(req=dict(mode="joint",device="pc",stageId=stage.M02,modeId=stage.MODE),
                        state=NS(game=1,mode_id=stage.MODE,stage_id=stage.M02,band_id="band_bonus",
                                 round=4,clock_round=4,_deadline=180,prep_expires_at=None),
                        facts=dict(start="current"),reader=reader,report=NS(doc={}))
        self.snap = dict(screen="preparation",round=4,prepSeconds=30,canReady=True)
        self.frame = NS(scene=lambda:"preparation",stage_id=Mock(return_value=stage.M02))
        self.hit = NS(detail=dict(snapshot=self.snap,stageId=stage.M02))
        self.analyze = Mock(return_value=self.hit)
        self.nav = NS(reader=None,action="recover-match",analyze=self.analyze)
        self.slot = NS(active=self.nav)
        self.tasker = NS(screen_recognizers=NS(desktop_wait_owner=self.owner,
                                               _recognizers={"ArkNavigation":self.slot}))
        self.argv = NS(image=object(),custom_recognition_param=json.dumps("snapshot"))
        self.guard = Mock()
        self.stopped = False
        self.read_number = Mock(side_effect=lambda *a: self.snap["round"])
        for ctx in (patch.dict(sys.modules, {"harness.screen.read":NS(screen_integer=self.read_number)}),
                    patch("desktop_pc_timer._label",return_value=True), patch("desktop_spectator.require_own"),
                    patch("desktop_round_read.pc_joint"),
                    patch.object(stage,"commander",return_value="band_bonus")):
            ctx.start()
            self.addCleanup(ctx.stop)

    def run_route(self, entry="Recovery.Route", after=None, calls=1):
        nav = self.nav
        nav.action = "observe" if entry=="Observe.Scene" else "recover-match"
        terminal = "Observe.Observed" if entry=="Observe.Scene" else "Recovery.Returned"
        def task(*args):
            for i in range(calls):
                # Returning a miss can send recovery into another device action.
                self.assertIs(nav.analyze(None,self.argv), self.hit)
            if after:
                after()
            self.stopped = True
            return NS(finished=lambda name: name == terminal)
        flow = NS(run_task=task,Frame=lambda *args:self.frame)
        recovery._install_ready(flow,self.guard)
        try:
            return flow.run_task(self.tasker,entry)
        finally:
            self.assertIs(nav.analyze, self.analyze)

    def test_bind_only_after_attach_for_this_reader_and_mode(self):
        w = self.owner
        for obj, key, value in ((w.req,"device","adb"),(w.req,"mode","solo"),
                                (w.facts,"start","attach"),(vars(w.state),"mode_id","mode_multi_funny"),
                                (vars(w.state),"stage_id",None),(vars(w),"_pc_attach_clock",()),
                                (vars(w),"_pc_probe_deadline",145)):
            with patch.dict(obj,{key:value}):
                self.assertIsNone(pc.binding(w))
        key = pc.binding(w)
        for obj, name, change in ((w,"reader",copy.copy(w.reader)),(w,"state",copy.copy(w.state)),
                                 (w.state,"game",True),(w.state,"game",2),(w.state,"stage_id",stage.M06),
                                 (w.reader,"mode_id_hint",None),(w.state,"band_id","other")):
            with patch.object(obj,name,change),self.assertRaises(ValueError):
                key.verify(w)

    def test_other_device_has_no_extra_recovery_or_frame_read(self):
        self.owner.req["device"]="adb"
        self.run_route()
        self.frame.stage_id.assert_not_called()
        self.assertFalse(hasattr(self.owner,"_desktop_pc_rejoin"))

    def test_recovery_rejects_before_receipt_without_changing_terminal_hit(self):
        self.frame.stage_id.return_value=stage.M06
        with self.assertRaisesRegex(ValueError,"地图"):
            self.run_route()
        self.assertTrue(self.stopped)
        self.assertEqual(self.owner.state.stage_id,stage.M02)
        self.assertEqual(self.owner.reader.stage_hint,stage.M02)
        self.assertEqual(self.owner.state._deadline,180)
        self.assertFalse(hasattr(self.owner,"_desktop_pc_rejoin"))

    def test_shifted_or_empty_navigation_does_not_complete_recovery(self):
        for calls in (0,2):
            with self.assertRaises(ValueError):
                self.run_route(calls=calls)
        with self.assertRaises(ValueError):
            self.run_route(after=lambda:setattr(self.slot,"active",None))

    def test_rejoin_requires_a_fresh_visible_commander_map_and_monotone_round(self):
        for source in (patch.object(stage,"commander",return_value=None),
                       patch.object(stage,"commander",return_value="band_amiya"),
                       patch("desktop_pc_timer._label",return_value=False),
                       patch.dict(self.snap,{"round":3}), patch.dict(self.snap,{"round":True})):
            with source,self.assertRaises(ValueError):
                self.run_route()
        self.frame.stage_id.return_value=None
        with patch.object(stage,"supplement",return_value=None),self.assertRaises(ValueError):
            self.run_route()
        with patch.object(stage,"supplement",return_value=stage.M02):
            self.run_route()
        self.assertIsInstance(self.owner._desktop_pc_rejoin,pc.Binding)

    def test_terminal_prep_requires_another_verified_observation_before_shop(self):
        self.run_route()
        key = self.owner._desktop_pc_rejoin
        with self.assertRaisesRegex(ValueError,"重连后"):
            pc.check(self.owner,self.frame,"shop")
        self.frame.stage_id.return_value=stage.M06
        with self.assertRaisesRegex(ValueError,"地图"):
            self.run_route("Observe.Scene")
        self.assertIs(self.owner._desktop_pc_rejoin,key)
        self.frame.stage_id.return_value=stage.M02
        with patch("desktop_pc_continuity.perf_counter",return_value=101), \
                patch("desktop_recovery.perf_counter",return_value=100):
            self.run_route("Observe.Scene")
        self.assertIsNone(self.owner._desktop_pc_rejoin)
        self.assertEqual(self.owner.state._deadline,180)

    def test_delayed_rejoin_awaits_prep_without_allowing_choices(self):
        self.snap.update(screen="battle")
        self.run_route()
        key=self.owner._desktop_pc_rejoin
        self.snap.update(screen="readyWaiting")
        self.run_route("Observe.Scene")
        self.assertIs(key,self.owner._desktop_pc_rejoin)
        self.snap.update(screen="tacticSelection")
        with self.assertRaises(ValueError):
            self.run_route("Observe.Scene")
        self.snap.update(screen="preparation",round=5)
        self.owner.state._deadline=98
        with patch("desktop_pc_continuity.perf_counter",return_value=101), \
                patch("desktop_recovery.perf_counter",return_value=100):
            self.run_route("Observe.Scene")
        self.assertIsNone(self.owner._desktop_pc_rejoin)

    def test_old_waiting_hud_cannot_roll_back_phase_during_recovery(self):
        for screen in ("battle", "readyWaiting", "settlement", "preparation"):
            with self.subTest(screen=screen):
                self.snap.update(screen=screen,round=3)
                with self.assertRaisesRegex(ValueError,"回合"):
                    self.run_route()
                self.snap.update(round=12)
                self.run_route()
                key=self.owner._desktop_pc_rejoin
                self.assertEqual(key.floor,12)
                for back in ("preparation", "battle", "readyWaiting", "settlement"):
                    self.snap.update(screen=back,round=4)
                    with self.assertRaisesRegex(ValueError,"回合"):
                        self.run_route("Observe.Scene")
                    self.assertIs(self.owner._desktop_pc_rejoin,key)
                self.owner._desktop_pc_rejoin=None

    def test_intervening_hud_increases_minimum_even_on_second_disconnect(self):
        self.snap.update(screen="battle")
        self.run_route()
        self.snap.update(screen="readyWaiting",round=9)
        self.run_route("Observe.Scene")
        self.snap.update(screen="disconnect",round=None)
        self.run_route("Observe.Scene")
        self.assertEqual(self.owner._desktop_pc_rejoin.floor,9)
        self.snap.update(screen="battle",round=4)
        with self.assertRaisesRegex(ValueError,"回合"):
            self.run_route()
        self.assertEqual(self.owner._desktop_pc_rejoin.floor,9)

    def test_unusable_clocks_and_time_spent_do_not_clear_pending_review(self):
        w=self.owner
        key=w._desktop_pc_rejoin=pc.binding(w)
        for seconds in (None,False,5,5.0,101,6):
            with patch.dict(self.snap,{"prepSeconds":seconds}), patch.object(pc,"perf_counter",return_value=101), \
                    self.assertRaises(ValueError):
                pc.finish_rejoin(w,key,self.snap,100)
        for previous in (106,float("nan"),False):
            with patch.object(w.state,"_deadline",previous), patch.object(pc,"perf_counter",return_value=101), \
                    self.assertRaises(ValueError):
                pc.finish_rejoin(w,key,self.snap,100)
        w.state._deadline=None
        w.state.prep_expires_at=401
        with patch.object(pc,"time",return_value=400), patch.object(pc,"perf_counter",return_value=101), \
                self.assertRaises(ValueError):
            pc.finish_rejoin(w,key,self.snap,100)
        self.assertIs(w._desktop_pc_rejoin,key)

    def test_observe_uses_unhinted_stage_and_keeps_original_observation(self):
        self.hit.detail["stageId"]=stage.M06
        with self.assertRaisesRegex(ValueError,"地图"):
            self.run_route("Observe.Scene")
        self.assertTrue(self.stopped)
        self.frame.stage_id.assert_not_called()
        self.assertEqual(self.owner.report.doc["pcMapChecks"]["observe"]["conflict"],1)
        self.assertEqual(self.hit.detail["stageId"],stage.M06)

    def test_ordinary_hud_requires_confirmation_of_cheap_conflicting_cue(self):
        self.frame.image=object()
        self.hit.detail["stageId"]=None
        with patch.object(stage,"landmarks",return_value=stage.M06), \
                patch.object(stage,"supplement",return_value=None) as verify:
            self.run_route("Observe.Scene")
            verify.assert_called_once()
            self.assertEqual(self.owner.report.doc["pcMapChecks"]["observe"]["unconfirmed"],1)
            verify.return_value=stage.M06
            with self.assertRaisesRegex(ValueError,"地图"):
                self.run_route("Observe.Scene")
        self.assertEqual(self.owner.state.stage_id,stage.M02)


if __name__=="__main__":
    unittest.main()
