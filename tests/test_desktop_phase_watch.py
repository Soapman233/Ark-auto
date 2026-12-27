"""Outer Live.Step through a blank R4 HUD. Only archived frames, no game input."""
from pathlib import Path
import json
import os
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT)]
import desktop_phase_watch as watch

MODE = "mode_multi_funny"


def request():
    return dict(device="adb", token="127.0.0.1:16384", mode="joint", modeId=MODE)


def waiting(rnd):
    return dict(screen="readyWaiting", round=rnd, canReady=False)


def prep(seconds=73, rnd=4):
    return dict(screen="preparation", round=rnd, canReady=True, prepSeconds=seconds)


def owner():
    state = NS(game=7, mode_id=MODE, stage_id="act3autochess_m01", round=3, clock_round=None,
               pending_action=None, reconnecting=False, end_round=None, _deadline=None, check_prep_time=Mock())

    def timer(rnd, started, seconds):
        state.clock_round = rnd
        state._deadline = min(state._deadline or float("inf"), started + seconds)

    return NS(req=request(), facts=dict(screen="readyWaiting", start="current", multi=True),
              _ready_attempt=(7,3), _desktop_verified_ready=(7,MODE,3),
              state=state, a=NS(multi=True), guard=NS(pc=False, check=Mock()), clock=object(),
              gd=NS(mode={"rounds":{"4":{"prepTime":95}}}), start_prep_timer=Mock(side_effect=timer),
              _snapshot_at=perf_counter(), _observation=waiting(4))


class PhaseWatch(unittest.TestCase):
    def test_direct_battle_cannot_advance_or_skip_an_unconfirmed_round(self):
        live = owner()
        live.facts["screen"] = "battle"
        live._observation = dict(screen="battle", round=3, canReady=False)
        watch.before_phase(live)
        for rnd in (None, True, 1, 4, 7, 3.0):
            with self.subTest(rnd=rnd), self.assertRaises(RuntimeError):
                live._observation.update(round=rnd)
                watch.before_phase(live)
            self.assertEqual(live.state.round,3)
        live._observation.update(round=3)
        live.state.pending_mimic_recruit = {"round":3}
        with self.assertRaises(RuntimeError):
            watch.before_phase(live)
        live.state.pending_mimic_recruit = None
        live._desktop_verified_ready = None
        with self.assertRaises(RuntimeError):
            watch.before_phase(live)

    def test_unknown_map_does_not_bypass_phase_check(self):
        for stage in (None, "", "act3autochess_m02"):
            live = owner()
            live.state.stage_id = stage
            live.facts["screen"] = "battle"
            live._observation = dict(screen="battle",round=7,canReady=False)
            with self.subTest(stage=stage), self.assertRaisesRegex(RuntimeError,"地图"):
                watch.before_phase(live)
            self.assertEqual(live.state.round,3)

    def test_break_drops_credit_without_resetting_the_attempt(self):
        for decision in sorted(watch.BREAKS):
            live = owner()
            origin = watch.segment(live)
            watch.interrupt(live,dict(decision=decision))
            self.assertIsNone(live._scan_check)
            self.assertFalse(live.facts["readyBeforeScan"])
            self.assertNotEqual(watch.segment(live),origin)
            self.assertEqual(live._ready_attempt,(7,3))
            for rnd in (3,4):
                live._observation = waiting(rnd)
                with self.subTest(decision=decision,rnd=rnd), self.assertRaises(RuntimeError):
                    watch.verify_waiting(live)
        live = owner()
        watch.interrupt(live,dict(decision="reconnect",round=3,result=dict(after=dict(screen="battle",round=3))))
        live.facts["screen"] = "battle"
        live._observation = dict(screen="battle",round=3,canReady=False)
        watch.before_phase(live)
        self.assertIsNone(live._desktop_verified_ready)
        live.facts["screen"] = "readyWaiting"
        live._observation = waiting(3)
        with self.assertRaises(RuntimeError):
            watch.before_phase(live)

    def test_leader_and_original_settlement_are_still_observable(self):
        live = owner()
        live.state.round = live.gd.boss_round = 14
        live._ready_attempt = (7,14)
        live._desktop_verified_ready = (7,MODE,14)
        live.facts["screen"] = "battle"
        live._observation = dict(screen="battle",round=None,leaderBattle=True,canReady=False)
        watch.before_phase(live)
        live._desktop_verified_ready = None
        with self.assertRaises(RuntimeError):
            watch.before_phase(live)
        live.facts["screen"] = "settlement"
        live._observation = dict(screen="settlement")
        watch.before_phase(live)

    def test_outside_scope(self):
        for change in (lambda o:o.req.update(device="pc"), lambda o:o.req.update(mode="solo"),
                       lambda o:o.req.update(token="other"), lambda o:o.facts.update(start="attach"),
                       lambda o:o.facts.update(screen="battle"), lambda o:setattr(o.guard,"pc",True),
                       lambda o:setattr(o.state,"mode_id","mode_multi_abyss")):
            live = owner()
            change(live)
            with patch.object(watch, "_fresh") as fresh:
                watch.verify_waiting(live)
                fresh.assert_not_called()
            live.start_prep_timer.assert_not_called()

    def test_two_huds_keep_earliest_bound(self):
        for frames in ([prep(), prep(72)], [None, prep(), prep(72)]):
            live = owner()
            live.state.clock_round, live.state._deadline = 4, live._snapshot_at + 35
            with patch.object(watch, "_fresh", side_effect=frames) as fresh:
                watch.verify_waiting(live)
                self.assertEqual(fresh.call_count, len(frames))
            self.assertEqual(live.state.round, 3)
            self.assertEqual(live.state._deadline, live._snapshot_at + 35)
            self.assertEqual(live._desktop_first_prep, (7, MODE, 4, 72))
            self.assertEqual(live._observation, prep(72))

    def test_bad_observations_never_advance(self):
        for frames in ([None,None], [prep(),None], [prep(),prep(74)], [prep(96)], [prep(3)],
                       [prep(None)], [prep(True)], [prep(rnd=5)], [waiting(4)],
                       [dict(prep(),canReady=False)], [dict(waiting(4),screen="battle")]):
            live = owner()
            with patch.object(watch, "_fresh", side_effect=frames), self.assertRaises(RuntimeError):
                watch.verify_waiting(live)
            self.assertEqual(live._observation, waiting(4))
            live.start_prep_timer.assert_not_called()

    def test_current_round_requires_its_own_receipt_and_fresh_signal(self):
        for verified in (None, (7, MODE, 2), (7, MODE, 3)):
            live = owner()
            live._observation = waiting(3)
            live._ready_attempt, live._desktop_verified_ready = (7,3), verified
            with patch.object(watch, "_fresh", return_value=waiting(3)):
                if verified == (7, MODE, 3):
                    watch.verify_waiting(live)
                else:
                    with self.assertRaises(RuntimeError):
                        watch.verify_waiting(live)
            with patch.object(watch, "_fresh", return_value=prep(rnd=3)), self.assertRaises(RuntimeError):
                watch.verify_waiting(live)
            live.start_prep_timer.assert_not_called()

    def test_block_pending_unverified_and_discontinuous(self):
        for change in (lambda o:setattr(o.state,"pending_action",{}), lambda o:setattr(o.state,"round",2),
                       lambda o:setattr(o,"_snapshot_at",o._snapshot_at-6),
                       lambda o:setattr(o,"_ready_attempt",(7,4)), lambda o:setattr(o,"_ready_attempt",None),
                       lambda o:setattr(o,"_desktop_verified_ready",None),
                       lambda o:setattr(o,"_desktop_verified_ready",(6,MODE,3)),
                       lambda o:setattr(o,"_desktop_after_battle",object()),
                       lambda o:setattr(o.state,"reconnecting",True)):
            live = owner()
            change(live)
            with patch.object(watch, "_fresh") as fresh, self.assertRaises(RuntimeError):
                watch.verify_waiting(live)
            fresh.assert_not_called()

    def test_stop_or_switched_match_between_reads(self):
        for stop in (True, False):
            live = owner()
            def read(*_):
                if stop:
                    live.guard.check.side_effect = RuntimeError("STOP")
                else:
                    live.state.game = 8
                return prep()
            with patch.object(watch, "_fresh", side_effect=read), self.assertRaises(RuntimeError):
                watch.verify_waiting(live)
            live.start_prep_timer.assert_not_called()


def frames():
    if not __debug__:
        raise RuntimeError("Run without -O")
    output = Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment059")).resolve()/"mumu-phase"
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"], OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", OMP_WAIT_POLICY="PASSIVE",
                      KMP_BLOCKTIME="0", OPENCV_FOR_THREADS_NUM="1")
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    from harness.catalog import load
    from harness.core.checkpoint import GameState
    from harness.live import Live
    from harness.screen import live_bridge
    from harness.screen.device.hud import read_json
    from harness.screen.native import OfflineController
    from harness.screen.read import CATALOG, Reader
    from harness.screen.session import SessionRecognizers
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from desktop_draft import JointDraftMixin
    from desktop_supply import JointSupply
    from desktop_worker import DesktopLive
    from desktop_probe import decode_frame
    import desktop_recovery
    import ladder_vision

    assert Path(watch.__file__).resolve().is_relative_to(APP)
    samples = ("r3end", "r4b", "r4c", "r4mid", "mid3")
    images = {k:decode_frame(ROOT/".runtime/trial10"/f"joint034-{k}.png") for k in samples}
    slots, gd = read_json(KIT/"calib/slots.json"), load().for_mode(MODE)

    class Replay(OfflineController):
        def screencap(self):
            label = self.queue[0]
            self.captures.append(label)
            if len(self.queue) > 1:
                self.queue.pop(0)
            return images[label]

        def click(self,*_):
            self.inputs += 1
            return False

        touch_down = touch_up = click

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    ladder_vision.install()
    desktop_recovery.install(lambda:None)
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    # Stop at the preparation route before the engine could open a shop.
    assert resource.override_pipeline({"Live.Preparation":dict(next=["Live.Yield"])})
    ctl = Replay(images["r3end"])
    ctl.inputs = 0
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource,ctl)
    tasker.screen_recognizers = SessionRecognizers(resource)

    class Worker(DesktopLive,JointDraftMixin,JointSupply,Live):
        def __init__(self, rnd):
            self.state = GameState(game=7, round=rnd, mode_id=MODE, stage_id=watch.STAGE)
            self.slots,self.catalog_dir,self.gd = slots,CATALOG,gd
            self.save,self.log,self.publish = Mock(),Mock(),Mock()
            self.reader = Reader(CATALOG,slots)
            self.tasker,self.guard,self.clock = tasker,NS(check=Mock(),pc=False),object()
            self.req,self.a = request(),NS(multi=True)
            self.facts = dict(screen="unknown", start="current", hasCheckpoint=False, loop=False,
                              multi=True, confirm=False, previous="Live.Yield", limit=False,
                              collected=False, fullScan=False, rewardKind=None, rewardEffect=None)
            # Observe the exact entry to battle wait without waiting out a game.
            self.io_battle = Mock()

    cases = {}
    def replay(name, sequence, *, rnd=3, previous=False):
        live = Worker(rnd)
        live._ready_attempt = (7,rnd)
        live._desktop_verified_ready = (7,MODE,rnd)
        ctl.queue, ctl.captures = list(sequence), []
        # The historical control predates both waiting and pre-mutation checks.
        with patch.object(watch, "before_phase", wraps=None if previous else watch.before_phase), \
             patch.object(watch, "verify_waiting", wraps=None if previous else watch.verify_waiting) as probe:
            assert live_bridge.dispatch(live,"Live.Step",live.facts) == "Live.Yield"
            probe.assert_called_once_with(live)
        assert ctl.inputs == 0
        row = cases[name] = dict(before=rnd, after=live.state.round, captures=ctl.captures,
                                 snapshot=live._observation, waitCalls=live.io_battle.call_count)
        if live.state._deadline is not None:
            row["budgetSec"] = round(live.state._deadline - perf_counter(),3)
        return live

    old = replay("previous", ["r4b","r4c"], previous=True)
    assert old.io_battle.called and old.state.round==4 and old._observation==waiting(4)
    for case, sequence in (("next", ["r4b","r4c"]), ("delayed", ["r4b","r4b","r4c"])):
        live = replay(case,sequence)
        assert not live.io_battle.called and live.state.round==3 and live.state.clock_round==4
        assert live._observation == prep() and live._desktop_first_prep == (7,MODE,4,73)
        assert 3 < cases[case]["budgetSec"] <= 73
        assert ctl.captures == [*sequence, "r4c"]
    true_wait = replay("verified", ["r4mid"], rnd=5)
    assert true_wait.io_battle.called and true_wait._observation == waiting(5)
    direct = replay("direct", ["r4c"])
    assert direct._observation == prep() and not direct.io_battle.called
    battle = replay("battle", ["r3end"])
    assert battle.io_battle.called and battle.state.round == 3
    output.mkdir(parents=True,exist_ok=True)
    summary = dict(offline=True,verifiedLive=False,deviceInputs=0,virtualInputs=ctl.inputs,
                   simulated=["frame order","prior ready receipt","battle wait entry","shop boundary"], cases=cases)
    target = output/("source.json" if APP==ROOT else "bundle.json")
    target.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(target, "6 cases", cases["next"])


if __name__ == "__main__":
    frames() if sys.argv[1:]==["--frames"] else unittest.main()
