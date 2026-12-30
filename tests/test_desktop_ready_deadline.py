"""Synthetic MuMu Ready task through the real worker, native adapter and phase gate.

No controller is created. The task runner, clocks and image labels are in memory.
"""
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = APP/".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(APP/"tools"), str(KIT), str(ROOT/"tests")]
import test_desktop_phase_watch as phases
import desktop_clock
import desktop_draft
import desktop_joint
import desktop_operator_details as details
import desktop_phase_watch as watch
import desktop_ready as ready
import desktop_recovery as recovery
import desktop_supply
import desktop_worker as worker
from harness import live
from harness.core import checkpoint
from harness.runtime import end_turn
from harness.screen import flow, session


class Clock:
    ms = 0

    def perf_counter(self):
        return 1000.0 + self.ms/1000

    def time(self):
        return 1_797_863_000 + self.ms/1000


class Frame:
    shape = (720, 1280, 3)

    def __init__(self, rnd, seconds=None):
        self.rnd, self.seconds = rnd, seconds

    def scene(self):
        return "battle" if self.seconds is None else "preparation"

    def hit(self, name):
        if self.seconds is None:
            return name == "Battle.InProgress"
        return name in ("Rest.Text", "Prep.ReadyText")

    def text(self, name, **_):
        return {"Round.Number": f"回合{self.rnd}", "Screen.PrepSeconds": str(self.seconds)}[name]

    def rows(self, name, **_):
        assert name == "Screen.Mode"
        return [NS(text="标准模拟", score=.999)]


class Recognition(list):
    """Nested MAA callbacks expose a node ID and its recognition rows."""
    def __init__(self, index, detail):
        super().__init__([detail])
        self.reco_id = 10 + index


def resource(name):
    if name != "Battle.ClickReady":
        return dict(next=[])
    return dict(next=[], repeat=1, pre_delay=0,
                action=dict(type="Click", param=dict(target="Battle.ReadyOnce", target_offset=[0]*4)))


class Bridge(live.Live):
    """Inject the job at the Maa boundary. Keep run_navigation and receipt intact."""
    def __init__(self, clock, hud, terminal, rnd, task, completed):
        src = phases.owner()
        self.guard, self.req, self.facts, self.gd = src.guard, src.req, src.facts, src.gd
        self.gd.mode["rounds"]["3"] = dict(prepTime=65)
        self.a = NS(multi=True, save_battle_layout=False, field_check=False)
        self.state = checkpoint.GameState(game=7, round=3, mode_id=watch.MODE, stage_id=watch.STAGE)
        self.save, self.publish, self.boss_clock = Mock(), Mock(), Mock(return_value=None)
        self.report = worker.Report(None, dict(self.req, session="SYNTHETIC"))
        self.report.write = Mock()
        self.clock, self.track = Mock(), NS(deployed_chess_count=lambda: 1)
        self.calls, self.clicks, self.confirms, self.events = 0, 0, 0, []
        self.fault = None
        self.now, self.hud, self.terminal = clock, hud, terminal
        self.end_round, self.end_task, self.completed = rnd, task, completed
        self.slots, self.catalog_dir = {"buttons": {}}, None
        self.nav = NS(active=None)
        self.tasker = NS(screen_recognizers=NS(_recognizers={"ArkNavigation": self.nav},
                         bind=self.bind, resource=NS(get_node_data=resource)))

    @contextmanager
    def bind(self, key, recognition):
        assert key == "ArkNavigation" and self.nav.active is None
        self.nav.active = recognition
        try:
            yield
        finally:
            self.nav.active = None

    def log(self, row):
        self.events.append(row)

    def flow(self, action, *, screen_tasks=None, **kwargs):
        assert action == "ready-battle" and screen_tasks is None and kwargs["expected_round"] == 3
        with patch.object(flow, "run_task", self.job), patch.object(flow, "Frame", lambda _, image: image), \
                patch.object(flow, "recognition_data", lambda data: data):
            recovery._install_ready(flow, self.guard.check)
            return super().flow(action, screen_tasks=screen_tasks, **kwargs)

    def job(self, tasker, entry, options):
        assert entry == "Battle.ReadyBattle" and tasker is self.tasker
        self.calls += 1
        nodes = []
        nested = isinstance(tasker, session._NestedTasks)
        context = NS(get_hit_count=lambda name:sum(n.name==name for n in nodes), get_node_data=resource,
                     tasker=NS(get_latest_node=lambda name:next(n for n in reversed(nodes) if n.name==name)))

        def invoke(kind, frame, ms, task=77):
            self.now.ms = ms
            detail = NS(task_id=task, nodes=[] if nested else list(nodes))
            argv = NS(custom_recognition_param=json.dumps(kind), image=frame, task_detail=detail)
            return self.nav.active.analyze(context, argv)

        for i, name in enumerate(("Battle.ReadyOnce", "Battle.ClickReady")):
            frame = Frame(3, self.hud[i])
            invoke("preparation", frame, i*250)
            if i and self.fault == "disconnect":
                watch.interrupt(self, dict(decision="disconnect"))
            if i and self.fault == "changeClock":
                self.state.clock_round = 4
            if i and self.fault == "shorten":
                self.state._deadline = self.now.perf_counter()+.2
            if i and self.fault == "stop":
                self.guard.check.side_effect = RuntimeError("stop")
            press = 1125 if self.fault == "expiredClick" else 500
            observed = invoke("rememberRound", frame, press if i else 125)
            if not observed:
                return None
            nodes.append(NS(name=name, completed=True, node_id=i+1, recognition=Recognition(i, observed.detail),
                            action=NS(name=name, action_id=20+i, action="Click" if i else "DoNothing", success=True)))
        self.clicks += 1
        assert options["Battle.ClickReady"]["timeout"] == 5500
        if self.fault and self.fault.startswith("prompt"):
            class Prompt(Frame):
                hits = 0

                def hit(frame, name):
                    frame.hits += 1
                    if self.fault == "promptDimSlow" and frame.hits == 2:
                        self.now.ms += 330
                    return name == "Battle.ReadyPrompt"

                def text(frame, name, **kwargs):
                    return "" if "Dim" in self.fault else super().text(name, **kwargs)

                def rows(frame, name, **kwargs):
                    if self.fault == "promptSlow":
                        self.now.ms += 330
                    if self.fault == "promptStop":
                        self.guard.check.side_effect = RuntimeError("stop")
                    if self.fault == "promptShorten":
                        self.state._deadline = self.now.perf_counter()+.2
                    return super().rows(name, **kwargs)

            times = (1300, 1800) if self.fault=="promptRepeat" else (2500 if self.fault=="promptBoundary" else 2400,)
            for ms in times:
                answer = invoke("rememberRound", Prompt(3), ms)
                if not answer:
                    return None
                self.confirms += 1
                nodes.append(NS(name="Battle.ConfirmReady", completed=True, recognition=[],
                                action=NS(action="Click", success=True)))
        # Explicitly permit a delayed callback in the fake port. The worker must
        # enforce its own time bound even if Maa reports the terminal as complete.
        after = Frame(self.end_round)
        if invoke(recovery._READY_ABORT, after, self.terminal-10, self.end_task):
            return None
        if invoke(ready.PROOF, after, self.terminal, self.end_task):
            nodes.append(NS(name=ready.TERMINAL, completed=True, recognition=[],
                            action=NS(action="DoNothing", success=True)))
        if self.completed is not None:
            self.now.ms = self.completed
        return session.RunResult(True, tuple(nodes))


class Worker(worker.DesktopLive, desktop_draft.JointDraftMixin, desktop_supply.JointSupply, Bridge):
    multi_modes = live.MULTI_MODES


class ReadyDeadline(unittest.TestCase):
    @contextmanager
    def operator_worker(self):
        class Timed(worker.DesktopLive, desktop_draft.JointDraftMixin, desktop_supply.JointSupply,
                    desktop_joint.JointTiming, Bridge):
            multi_modes = live.MULTI_MODES

        now = Clock()
        with ExitStack() as stack:
            for mod in (worker, live, checkpoint, end_turn, desktop_clock):
                stack.enter_context(patch.object(mod, "time", now))
            for mod in (watch, recovery, details):
                stack.enter_context(patch.object(mod, "perf_counter", now.perf_counter))
            app = Timed(now, (14, 14), 1250, 3, 77, None)
            app.a.start, app.mode = "attach", "auto"
            app.state.band_id = app._verified_band = "band_amiya"
            app.gd.boss_round, app.gd.hidden_round = 14, 15
            app.req.update(round=3, stageId=watch.STAGE, commander=app.state.band_id, session="fixture")
            app.reader, app._match_start_owed = NS(), False
            app.tasker.screen_recognizers.pending_facing = None
            app.clock.layout_reserve.return_value = 12
            yield app, now

    def test_late_attach_never_opens_info(self):
        for seconds, delay, panel, ok in ((7, 8100, None, False), (7, 2000, None, False),
                                          (31, 8100, 1011, False), (31, 8100, 1016, True),
                                          (None, 0, None, False), (66, 0, None, False), (31, 8100, None, True)):
            with self.subTest(seconds=seconds, delay=delay, panel=panel), self.operator_worker() as (app, now):
                app._snapshot_at = now.perf_counter()
                app._observation = phases.prep(seconds, 3)
                app.observe = Mock(return_value="preparation")
                app._operator_deadline = panel
                app.facts.update(start="attach", screen="preparation")
                app._attach_observation = dict(config=dict(modeId=watch.MODE), match=dict(round=3, stageId=watch.STAGE))
                app.use_mode = app.apply_observation = Mock()
                app.flow = Mock(return_value=dict(inspection=dict(match={})))
                app.io_attach_state()
                now.ms = delay
                if ok:
                    app.io_attach_info()
                    app.flow.assert_called_once()
                    self.assertEqual(app.prep_deadline(), panel or 1031)
                else:
                    with self.assertRaises(ValueError):
                        app.io_attach_info()
                    app.flow.assert_not_called()
                self.assertEqual(app.observe.call_count, int(seconds is None))

    def test_missing_attach_digits_rechecked_once_without_reset(self):
        for rnd in (3, 4):
            with self.subTest(rnd=rnd), self.operator_worker() as (app, now):
                app._snapshot_at = now.perf_counter()
                app._observation = phases.prep(None, 3)
                app.facts.update(start="attach", screen="preparation")
                app.flow = Mock(return_value=dict(inspection=dict(match={})))
                now.ms = 6000

                def reread():
                    app._observation = phases.prep(22, rnd)
                    return "preparation"

                app.observe = Mock(side_effect=reread)
                if rnd == 3:
                    app.io_attach_info()
                    app.flow.assert_called_once()
                    self.assertEqual(app.prep_deadline(), 1022)
                else:
                    with self.assertRaises(ValueError):
                        app.io_attach_info()
                    app.flow.assert_not_called()
                app.observe.assert_called_once()

    def test_current_details_tighten_clock_and_ready_before_scan(self):
        with self.operator_worker() as (app, now):
            app.start_prep_timer(3, now.perf_counter(), 60)
            app.req.update(round=1)

            def run(live, check):
                check.frames = [dict(seconds=14)] * 3
                check.deadline = now.perf_counter() + 14
                click = NS(name=details.CLOSE, completed=True, action=NS(action="Click", success=True))
                return NS(nodes=[click], names=[details.ENTRY, details.BEFORE, details.CLOSE, details.AFTER],
                          finished=lambda _:True)

            app.observe = Mock(side_effect=["operatorDetails", "preparation", "operatorDetails"])
            app._observation = phases.prep(36, 3)
            with patch.object(details, "_native", return_value=True), patch.object(details, "_run", side_effect=run) as job:
                app.io_snapshot()
                self.assertEqual(app.prep_deadline(), 1014)
                app.observed = dict(config=dict(modeId=watch.MODE), match=dict(stageId=watch.STAGE, round=3),
                                    self=dict(deployCount=8, deployCap=8, funds=2, canReady=True,
                                              shop=dict(rewardPhase=False)))
                app.io_ledger()
                self.assertTrue(app.facts["readyBeforeScan"])
                app.io_budget_ready()
                self.assertEqual(app._desktop_verified_ready, (7, watch.MODE, 3))
                self.assertEqual(app.clicks, 1)
                with self.assertRaisesRegex(ValueError, "手动关闭"):
                    app.io_snapshot()
                job.assert_called_once()

    def run_case(self, *, before=4, hud=(4, 4), terminal=1250, rnd=3, task=77, completed=None,
                 accepted=False, clicks=1, attached=False, nested=False, fault=None, confirms=0):
        clock = Clock()
        with ExitStack() as stack:
            for mod in (worker, live, checkpoint, end_turn, desktop_clock):
                stack.enter_context(patch.object(mod, "time", clock))
            for mod in (watch, recovery):
                stack.enter_context(patch.object(mod, "perf_counter", clock.perf_counter))
            w = Worker(clock, hud, terminal, rnd, task, completed)
            w.fault = fault
            if nested:
                w.tasker = session._NestedTasks(NS(), w.tasker.screen_recognizers)
            if attached:
                # Mid-round attach with no trusted observation yet. The nominal
                # clock has already run down while obtaining the first view.
                w._uncertain_attach_round = 3
                w.start_prep_timer(3, clock.perf_counter()-65+before)
                self.assertIsNone(w.prep_deadline())
            else:
                w.start_prep_timer(3, clock.perf_counter(), before)
            view = dict(config=dict(modeId=watch.MODE), match=dict(stageId=watch.STAGE, round=3),
                        self=dict(deployCount=1, deployCap=8, board=[dict(kind="chess", uid=2)], canReady=True))
            report = w.report.doc
            if accepted:
                result = w.ready_battle(view)
                budget_ms = min(round(before*1000), hud[0]*1000, 250+hud[1]*1000)
                self.assertEqual(result["readyProof"]["clickBudgetMs"], budget_ms-500)
                self.assertEqual(result["readyProof"]["hudGapMs"], 250)
                self.assertEqual(w._desktop_verified_ready, (7, watch.MODE, 3))
                self.assertEqual(report["readyRounds"], [3])
                self.assertEqual(report["timedReady"], 1)
                self.assertEqual(report.get("unverifiedReady", 0), 0)
                self.assertEqual([r["decision"] for r in w.events], ["starting battle"])
            else:
                with self.assertRaises(RuntimeError):
                    w.ready_battle(view)
                self.assertIsNone(getattr(w, "_desktop_verified_ready", None))
                self.assertEqual(report.get("readyRounds", []), [])
                self.assertEqual(report.get("timedReady", 0), 0)
                self.assertNotIn("minReadyMarginSec", report)
                self.assertEqual(report["unverifiedReady"], 1)
                self.assertEqual([r["decision"] for r in w.events], ["ready unverified"])
            self.assertEqual(w._ready_attempt, (7, 3))
            self.assertIsNone(w.tasker.screen_recognizers.desktop_ready_proof)
            self.assertIsNone(w.tasker.screen_recognizers.desktop_ready_limit)
            self.assertIsNone(w.tasker.screen_recognizers.desktop_ready_check)
            self.assertEqual(w.confirms, confirms)
            # A cleared stop must not re-arm the original request.
            w.guard.check.side_effect = None
            with self.assertRaisesRegex(RuntimeError, "不重复"):
                w.flow("ready-battle", expected_round=3)
            self.assertEqual((w.calls, w.clicks), (1, clicks))

            # Independently present a blank R4 waiting HUD. A failed attempt
            # cannot bootstrap the real next-preparation handoff.
            clock.ms += 60000
            w.state.disarm_prep_clock()
            w.facts["screen"] = "readyWaiting"
            w._snapshot_at, w._observation = clock.perf_counter(), phases.waiting(4)
            with patch.object(watch, "_fresh", side_effect=[phases.prep(), phases.prep(72)]) as fresh:
                if accepted:
                    watch.verify_waiting(w)
                    self.assertEqual(w._desktop_first_prep, (7, watch.MODE, 4, 72))
                    self.assertEqual(fresh.call_count, 2)
                else:
                    with self.assertRaises(RuntimeError):
                        watch.verify_waiting(w)
                    fresh.assert_not_called()
                    self.assertIsNone(w._desktop_first_prep)
            self.assertEqual(w.state.round, 3)
            return w

    def test_ready_063_click_rechecks_after_recognition(self):
        for nested in (False, True):
            for fault in ("expiredClick", "changeClock", "shorten", "disconnect", "stop"):
                with self.subTest(nested=nested, fault=fault):
                    self.run_case(before=21, hud=(21, 21), clicks=0, nested=nested, fault=fault)

    def test_ready_063_prompt_ocr_and_reentry(self):
        for nested in (False, True):
            for fault in ("promptBoundary", "promptDim", "promptSlow", "promptDimSlow",
                          "promptRepeat", "promptStop", "promptShorten"):
                with self.subTest(nested=nested, fault=fault):
                    ok = fault in ("promptBoundary", "promptDim")
                    self.run_case(before=21, hud=(21, 21), terminal=3200, accepted=ok,
                                  confirms=int(ok or fault=="promptRepeat"), nested=nested, fault=fault)

    def test_attached_ready_keeps_original_ceiling(self):
        # R3's two fresh reads cannot revive the older 4.5 s deadline.
        self.run_case(attached=True, before=4.5, hud=(21, 21), terminal=5200)
        self.run_case(attached=True, before=4.5, hud=(21, 21), terminal=4500)
        self.run_case(attached=True, before=3.5, hud=(21, 21), clicks=0)
        for before, hud, expected in ((4.5, (21, 21), 4.5), (50, (4, 4), 4), (65, (9, 8), 8.25)):
            with self.subTest(before=before, hud=hud):
                w = self.run_case(attached=True, before=before, hud=hud, accepted=True)
                timing = w.events[0]["readyTiming"]
                self.assertEqual(timing["beforeSec"], expected)
                self.assertEqual(timing.get("initialBeforeSec", expected), before)
                self.assertEqual(w.report.doc["minReadyMarginSec"], expected-1.25)
                self.assertEqual(w._uncertain_attach_round, 3)

    def test_large_drop_rejected_even_with_shorter_local_deadline(self):
        for nested in (False, True):
            for before,hud in ((65,(65,8)),(8,(32,8)),(9,(21,18)),(18,(8,4)),(12,(12,13))):
                with self.subTest(before=before, hud=hud, nested=nested):
                    w=self.run_case(before=before, hud=hud, clicks=0, nested=nested, attached=True)
                    self.assertEqual(w.events[0]["rejectedHud"], dict(hudSeconds=list(hud), hudGapMs=250))
                    self.assertNotIn("readyProof",w.events[0])

    def test_ready_hud_respects_round_limit(self):
        self.run_case(before=65, hud=(65, 65), accepted=True)
        for hud in ((66, 21), (215, 215), (65, 66)):
            with self.subTest(hud=hud):
                self.run_case(before=21, hud=hud, clicks=0)

    def test_missing_or_cross_round_ready_clock_is_not_rearmed(self):
        view = dict(config=dict(modeId=watch.MODE), match=dict(stageId=watch.STAGE, round=3),
                    self=dict(deployCount=1, deployCap=8, canReady=True))
        for wrong_round, deadline, armed in ((None, None, True), (3, None, True), (2, 1021, True),
                                             (3., 1021, True), (3, float("nan"), True),
                                             (3, float("inf"), True), (3, 1066, True), (3, 1021, False)):
            with self.subTest(rnd=wrong_round, deadline=deadline, armed=armed), patch.object(worker, "time", Clock()):
                w = Worker(Clock(), (21, 21), 1250, 3, 77, None)
                w.state.clock_round, w.state._deadline = wrong_round, deadline
                if not armed:
                    w.clock = None
                with self.assertRaisesRegex(RuntimeError, "未提交多人就绪"):
                    w.ready_battle(view)
                self.assertIsNone(w.state.pending_action)
                self.assertIsNone(w._ready_started)
                self.assertIsNone(getattr(w, "_ready_attempt", None))
                with self.assertRaisesRegex(RuntimeError, "未提交多人就绪"):
                    w.flow("ready-battle", expected_round=3)
                self.assertFalse(w.events)
                self.assertIsNone(getattr(w, "_desktop_verified_ready", None))
                self.assertEqual((w.calls, w.clicks), (0, 0))

    def test_071_verification_time_precedes_delayed_log(self):
        original = Worker.log
        logged = []

        def delayed(w, row):
            if row.get("decision") == "starting battle":
                w.now.ms += 20
                logged.append(w.now.time())
            return original(w, row)

        with patch.object(Worker, "log", delayed):
            w = self.run_case(before=4, accepted=True)
        timing = w.events[0]["readyTiming"]
        self.assertEqual(timing["elapsedMs"], 1250)
        self.assertEqual(logged, [1_797_863_001.270])
        self.assertEqual(timing["verifiedAt"], 1_797_863_001.250)

    def test_positive_receipt_uses_earliest_hud_bound(self):
        for before in (4, 18):
            with self.subTest(before=before):
                w = self.run_case(before=before, accepted=True)
                self.assertEqual(w.report.doc["minReadyMarginSec"], 2.75)
                timing = w.events[0]["readyTiming"]
                self.assertEqual((timing["beforeSec"], timing["elapsedMs"]), (4, 1250))
                if before == 18:
                    self.assertEqual(timing["initialBeforeSec"], 18)

    def test_original_and_both_hud_deadlines(self):
        for before, hud, limit in ((4, (21, 21), 4000), (4, (4, 4), 4000),
                                   (18, (4, 4), 4000), (18, (5, 4), 4250)):
            for offset in (-1, -.25, 0, 250, 500):
                with self.subTest(before=before, hud=hud, offset=offset):
                    w = self.run_case(before=before, hud=hud, terminal=limit+offset, accepted=offset == -1)
                    if offset == -1:
                        self.assertEqual(w.report.doc["minReadyMarginSec"], .001)

    def test_click_cutoff_cross_round_and_cross_task(self):
        for fault in (dict(before=3.5, clicks=0), dict(rnd=4), dict(task=78)):
            with self.subTest(fault=fault):
                self.run_case(**fault)

    def test_overlong_task_and_late_completion_do_not_count(self):
        # ClickReady starts 500 ms after the first HUD, leaving a separate
        # 5500 ms native timeout even when the HUD gives us 21 seconds.
        for end in (5999, 5999.75, 6000, 16865):
            with self.subTest(terminal=end):
                self.run_case(before=21, hud=(21, 21), terminal=end, accepted=end == 5999)
        with self.subTest(completed=4500):
            self.run_case(before=18, terminal=1250, completed=4500)


if __name__ == "__main__":
    unittest.main()
