"""Offline Ready acceptance. No game connection, no screenshot capture."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch
from time import perf_counter
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", str(ROOT))).resolve()
KIT = APP / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(APP / "tools"))
import desktop_ready as ready
from desktop_worker import DesktopLive, Report


class ReadyTests(unittest.TestCase):
    def test_blurred_dialog_requires_current_click_and_all_vetoes(self):
        def check(fault):
            task = NS(task_id=42, nodes=[NS(completed=True), NS(completed=True, name="Battle.ClickReady",
                      action=NS(action_id=91), recognition=NS(reco_id=80))])
            record = dict(taskId=42, actionId=91, recognitionId=80)
            dispatch = NS(nested=False, pending=None, matched=None, presses=1, error=None, task=42,
                          records=[record])
            if fault in record:
                record[fault] -= 1
            if fault == "nested":
                dispatch.nested = True
            if fault == "duplicate":
                dispatch.records.append(record)
            if fault == "notPressed":
                dispatch.presses = 0
            def ocr(text, score=.99):
                return NS(text=text, score=score)
            def node(key):
                if key in ("Round.Number", "Screen.Mode"):
                    text = "回合5" if fault == key == "Round.Number" else (
                        "标准模拟" if fault == key == "Screen.Mode" else "1")
                    return NS(algorithm="OCR", all_results=[ocr(text, .7 if fault == "uncertain" else .1)])
                if key == "Battle.ReadyPrompt":
                    labels = ("确认准备吗？", "确认" if fault != "wrongButton" else "购买")
                    children = [NS(hit=True, filtered_results=[ocr(text)]) for text in labels]
                    return NS(hit=True, algorithm="And", best_result=NS(sub_results=children))
                return None if fault == "failed" else NS(hit=key == fault)
            def rows(key, *, roi, **kw):
                label = "取消" if roi[0] == 300 else "剩余资金将在离开休整期时清空"
                return [ocr("其他" if fault == label else label)]
            image = Mock()
            image.__getitem__ = Mock(return_value=NS(mean=lambda **kw:(30, 40, 50 if fault=="grey" else 150)))
            frame = NS(image=image, node=node, rows=rows)
            with patch.object(ready,"backdrop",return_value=None), \
                 patch.object(ready,"_same_backdrop",return_value=fault!="background"):
                return ready.blurred_prompt(frame, [], task, dispatch)
        self.assertTrue(check("ok"))
        for fault in ("taskId", "actionId", "recognitionId", "nested", "duplicate", "notPressed", "background",
                      "Round.Number", "Screen.Mode", "uncertain", "wrongButton", "grey", "failed", "取消",
                      "剩余资金将在离开休整期时清空", "Recovery.Notice", "Result.EndPanel", *ready.SIGNALS):
            with self.subTest(fault=fault):
                self.assertFalse(check(fault))

    def test_backdrop_rejects_duplicate_and_unrelated_frames(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("NumPy is provided with the desktop image reader")
        a = np.random.default_rng(88).uniform(0,240,(36,64,3))
        b = a + 1
        self.assertTrue(ready._same_backdrop([a,b],a+2))
        self.assertFalse(ready._same_backdrop([a,a.copy()],a+2))
        self.assertFalse(ready._same_backdrop([a,b],np.zeros_like(a)))
        for ys,xs in ((slice(3),slice(4,10)),(slice(3),slice(21,27)),(slice(26,None),slice(25,55))):
            changed = b.copy()
            changed[ys,xs] = 255-changed[ys,xs]
            self.assertFalse(ready._same_backdrop([a,b],changed))

    def battle(self):
        key, signal = "Round.Number", "Battle.InProgress"
        raw = dict(text="回合3", score=.99, box=[443, 21, 74, 24])
        child = NS(name=key, algorithm="OCR", reco_id=32, hit=True, filtered_results=[NS(**raw)],
                   raw_detail=dict(all=[raw], filtered=[raw], best=raw))
        detail = dict(name=key, algorithm="OCR", reco_id=32, detail=child.raw_detail)
        result = NS(name=signal, hit=True, algorithm="And", raw_detail=[{}, detail],
                    best_result=NS(sub_results=[NS(hit=True), child]))
        config = dict(recognition=dict(type="And", param=dict(all_of=[{}, key])))
        ctx = NS(get_node_data=lambda _: config)
        frame = NS(context=ctx, results={signal: result}, hit=lambda name: name == signal,
                   _ladder_vision=NS(matches=lambda f: f is frame))
        return frame, child, config

    def test_native_battle_round_reuses_only_current_child(self):
        frame, child, _ = self.battle()
        frame.text = Mock(side_effect=lambda key: frame.results[key].filtered_results[0].text)
        flow = NS(Frame=lambda *a: frame, integer=lambda text, _: int(text[2:]))
        proof = ready.observe_boundary(flow, frame.context, NS(image=None), 3)
        self.assertEqual(proof, dict(round=3, signal="Battle.InProgress"))
        frame.text.assert_called_once_with("Round.Number")
        self.assertIs(frame.results["Round.Number"], child)
        other, _, _ = self.battle()
        self.assertNotIn("Round.Number", other.results)

    def test_untrusted_battle_falls_back_to_round_read(self):
        for case in ("no-hook", "changed", "config", "inline", "identity", "duplicate", "conflict",
                     "weak", "nan", "wrong", "existing", "incomplete", "detail"):
            with self.subTest(case=case):
                frame, child, config = self.battle()
                parent = frame.results["Battle.InProgress"]
                if case == "no-hook":
                    del frame._ladder_vision
                elif case == "changed":
                    frame._ladder_vision.matches = lambda _: False
                elif case == "config":
                    config.clear()
                elif case == "inline":
                    config["recognition"]["param"]["all_of"][1] = dict(sub_name="Round.Number")
                elif case == "identity":
                    child.reco_id += 1
                elif case == "duplicate":
                    child.filtered_results *= 2
                elif case == "conflict":
                    child.raw_detail["all"] = []
                elif case == "weak":
                    child.filtered_results[0].score = child.raw_detail["best"]["score"] = .94
                elif case == "nan":
                    child.raw_detail["best"]["score"] = float("nan")
                elif case == "wrong":
                    child.filtered_results[0].text = child.raw_detail["best"]["text"] = "回合4"
                elif case == "existing":
                    frame.results["Round.Number"] = object()
                elif case == "incomplete":
                    parent.best_result.sub_results[0].hit = False
                elif case == "detail":
                    parent.raw_detail[-1]["detail"] = {}
                previous = frame.results.copy()
                frame.text = Mock(return_value="回合4")
                flow = NS(Frame=lambda *a: frame, integer=lambda text, _: int(text[2:]))
                with self.assertRaisesRegex(RuntimeError, "回合不一致"):
                    ready.observe_boundary(flow, frame.context, NS(image=None), 3)
                frame.text.assert_called_once_with("Round.Number")
                self.assertEqual(frame.results, previous)

    def test_leader_only_when_recent_and_active(self):
        frame = NS(hit=lambda k:k=="Battle.LeaderActive", text=lambda n:"")
        flow = NS(Frame=lambda *a:frame, integer=lambda *a:None)
        leader = NS(data=dict(round=14, bossId="boss_3"), timer=Mock(return_value=54))
        def read(elapsed, rnd=14):
            return ready.observe_boundary(flow, None, NS(image=None), rnd, leader=leader, elapsed=elapsed)
        self.assertEqual(read(.71)["roundSource"], "leaderTransition")
        self.assertIsNone(read(None))
        for invalid in (0, .0004, False, True, float("nan")):
            self.assertIsNone(read(invalid))
        self.assertIsNone(read(2.6))
        self.assertIsNone(read(.71, 15))
        self.assertIsNone(read(.71, 10))
        leader.timer.return_value = 0
        self.assertIsNone(read(.71))
        leader.timer.return_value = 54
        leader.data.update(endedAt=12)
        self.assertIsNone(read(.71))
        flow.integer = lambda *a:13
        with self.assertRaises(RuntimeError):
            read(.71)

    def test_timing_and_failure_are_reported_separately(self):
        with TemporaryDirectory() as tmp:
            report = Report(Path(tmp), dict(session="offline", mode="joint"))
            for rnd, seconds in enumerate([30, 14.25, None, 19], 1):
                report.observe(dict(round=rnd, decision="starting battle",
                                    readyTiming=dict(beforeSec=seconds, elapsedMs=1100)))
            report.observe(dict(round=5, decision="ready unverified"))
            self.assertEqual(report.doc["readyRounds"], [1, 2, 3, 4])
            self.assertEqual(report.doc["timedReady"], 3)
            self.assertEqual(report.doc["minReadyMarginSec"], 13.15)
            self.assertEqual(report.doc["unverifiedReady"], 1)

    def test_attach_respects_static_exclusions_even_for_secondary_bonds(self):
        class Parent:
            def io_attach_finish(self):
                self.ok = True
        class Worker(DesktopLive, Parent):
            pass
        c = Worker()
        c.req = dict(mode="joint", commander="band_bonus")
        c.state = NS(incomplete_bonds=["skillfulShip"], round=3, band_id="band_bonus")
        c.gd = NS(mode_inactive_bonds=["skillfulShip"], raw={"bonds":{"skillfulShip":{"isCore":False}}})
        c.style = dict(main="skillfulShip")
        with self.assertRaisesRegex(ValueError, "禁用"):
            c.io_attach_finish()
        c.gd.mode_inactive_bonds = []
        c.io_attach_finish()
        self.assertTrue(c.ok)

    def test_strict_boundary(self):
        for signal in ready.SIGNALS:
            for after, valid in (({signal}, True), ({signal, "Recovery.Notice"}, False),
                                 ({"Result.EndPanel", signal}, False), ({"Bounty.Screen"}, False),
                                 ({"Tactic.Screen"}, False), ({"Supply.Screen"}, False)):
                frame = NS(hit=after.__contains__, text=lambda n: "回合3")
                flow = NS(Frame=lambda *a: frame, integer=lambda *a: 3)
                with self.subTest(after=after):
                    if valid:
                        self.assertEqual(ready.observe_boundary(flow, None, NS(image=None), 3),
                                         dict(round=3, signal=signal))
                        with self.assertRaises(RuntimeError):
                            ready.observe_boundary(flow, None, NS(image=None), 2)
                        flow.integer = lambda *a: None
                        self.assertIsNone(ready.observe_boundary(flow, None, NS(image=None), 3))
                    else:
                        with self.assertRaises(RuntimeError):
                            ready.observe_boundary(flow, None, NS(image=None), 3)

    def test_spectator_banner_vetoes_same_round_and_leader_transition(self):
        leader = NS(data=dict(round=14, bossId="boss_3"), timer=Mock(return_value=54))
        for signal in (*ready.SIGNALS, "Battle.ReadyPrompt", None):
            with self.subTest(signal=signal):
                hits = {"Multi.Spectating", signal}
                frame = NS(hit=hits.__contains__, text=Mock(return_value="回合14"))
                flow = NS(Frame=lambda *a: frame, integer=lambda *a: 14)
                with self.assertRaisesRegex(RuntimeError, "观战.*未确认.*勿重复点击"):
                    ready.observe_boundary(flow, None, NS(image=None), 14)
                flow.integer = lambda *a: None
                with self.assertRaisesRegex(RuntimeError, "观战"):
                    ready.observe_boundary(flow, None, NS(image=None), 14, leader=leader, elapsed=.71)
                frame.text.assert_not_called()
                for terminal in ("Recovery.Notice", "Result.EndPanel"):
                    hits.add(terminal)
                    with self.assertRaisesRegex(RuntimeError, "重连或结算"):
                        ready.observe_boundary(flow, None, NS(image=None), 14)
                    hits.remove(terminal)
        leader.timer.assert_not_called()

    def test_joint_ready_screens_missed_boundaries_and_confirmation_before_input(self):
        import json
        import desktop_recovery as recovery

        def trial(scenario):
            now = [100.]
            guard = Mock()
            nav = NS(expected_round=3, analyze=lambda *_: NS(detail=dict(readyRound=3)))
            session = NS(desktop_expected_ready=3, desktop_ready_mode="mode_multi_funny",
                         desktop_ready_deadline=140., resource=NS(get_node_data=lambda _: dict(next=[])),
                         _recognizers={"ArkNavigation": NS(active=nav)})
            strip, clear = object(), object()
            prompt = NS(hit=lambda name: name == "Battle.ReadyPrompt")

            def task(port, entry, options):
                def read(kind, image, task_id=17):
                    return nav.analyze(None, NS(custom_recognition_param=json.dumps(kind),
                                                image=image, task_detail=NS(task_id=task_id, nodes=[])))
                # A miss before this task's Ready click isn't a post-click receipt.
                self.assertIsNone(read(recovery._READY_ABORT, strip))
                for i in range(2):
                    now[0] += .25
                    read("preparation", clear)
                    self.assertIsNotNone(read("rememberRound", clear))
                    if not i:
                        self.assertIsNone(read(recovery._READY_ABORT, strip))
                if scenario == "expired":
                    now[0] += 6
                if scenario == "stop":
                    guard.side_effect = RuntimeError("manual stop")
                if scenario in ("dialog", "changed", "own-dialog"):
                    result = read("rememberRound", clear if scenario == "own-dialog" else strip,
                                  18 if scenario == "changed" else 17)
                    if scenario == "own-dialog":
                        self.assertEqual(result.detail, dict(readyRound=3))
                        return result
                    self.assertIsNone(result)
                if scenario == "transition":
                    self.assertIsNone(read(recovery._READY_ABORT, clear))
                    return None
                self.assertTrue(read(recovery._READY_ABORT, strip))
                # A later clean frame or prompt cannot revive a rejected task.
                self.assertIsNone(read(ready.PROOF, clear))
                self.assertIsNone(read("rememberRound", clear))
                self.assertTrue(read(recovery._READY_ABORT, clear))

            flow = NS(run_task=task, Frame=lambda *_: prompt)
            recovery._install_ready(flow, guard)
            with patch.object(recovery, "perf_counter", side_effect=lambda: now[0]), \
                    patch.object(recovery, "_joint_ready_clock", return_value=(18, 140.)), \
                    patch.object(recovery, "_joint_mode"), \
                    patch("desktop_spectator.narrow_banner", side_effect=lambda im: im is strip) as checked, \
                    patch.object(ready, "receipt", wraps=ready.receipt) as receipt:
                reason = {"stop":"manual stop", "expired":"回执超时", "changed":"任务已变化",
                          "transition":"缺少当前回合", "own-dialog":"缺少当前回合"}.get(scenario, "观战.*未确认")
                with self.assertRaisesRegex(RuntimeError, reason):
                    flow.run_task(NS(screen_recognizers=session), "Battle.ReadyBattle")
                if scenario in ("stop", "expired", "changed"):
                    checked.assert_not_called()
                else:
                    checked.assert_called_once_with(clear if scenario in ("transition", "own-dialog") else strip)
                self.assertEqual(receipt.called, scenario in ("transition", "own-dialog"))

        for scenario in ("poll", "dialog", "expired", "stop", "changed", "own-dialog", "transition"):
            with self.subTest(scenario=scenario):
                trial(scenario)

    def test_only_this_successful_click(self):
        def step(name):
            return NS(name="Battle."+name, completed=True, recognition=[dict(readyRound=3)],
                      action=NS(action="Click", success=True))
        flow = NS(recognition_data=lambda x:x)
        for change in ("ok", "failed", "duplicate", "resume", "other", "no-click", "bad-confirm", "pc"):
            nodes = [step(k) for k in ("ReadyOnce", "ClickReady", "ConfirmReady", "ReadySubmitted")]
            if change == "failed":
                nodes[1].action.success = False
            if change == "duplicate":
                nodes.insert(1, step("ClickReady"))
            if change == "resume":
                nodes.insert(0, step("ResumeReady"))
            if change == "other":
                nodes[0].recognition = [dict(readyRound=2)]
            if change == "no-click":
                nodes.pop(1)
            if change == "bad-confirm":
                nodes[2].action.success = False
            if change == "pc":
                nodes[1].action.action = "LongPress"
            job = NS(nodes=nodes, finished=lambda key: key == nodes[-1].name)
            with self.subTest(change=change):
                proof = dict(round=3, signal="Battle.MultiReadyWaiting")
                if change in ("ok","pc"):
                    self.assertTrue(ready.receipt(flow, job, proof, 3)["confirmedPrompt"])
                else:
                    with self.assertRaises(RuntimeError):
                        ready.receipt(flow, job, proof, 3)

    def test_unverified_or_interrupted_input_never_retried(self):
        class Parent:
            def flow(self, action, **kwargs):
                self.request()
                return dict(startedRound=3, submitted=True)
        class Worker(DesktopLive, Parent):
            pass
        c = Worker()
        c.a = NS(multi=True)
        c.guard = Mock()
        c.tasker = NS(screen_recognizers=NS())
        c.state = NS(game=1, round=3)
        c.request = Mock()
        with self.assertRaisesRegex(RuntimeError, "回执"):
            c.flow("ready-battle", expected_round=3)
        with self.assertRaisesRegex(RuntimeError, "不重复"):
            c.flow("ready-battle", expected_round=3)
        c.request.assert_called_once()
        self.assertIsNone(c.tasker.screen_recognizers.desktop_expected_ready)


def replay():
    sys.path.insert(0, str(KIT))
    os.environ["PATH"] = str(KIT / "runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen import flow
    from harness.screen.native import OfflineController
    from harness.screen.session import SessionRecognizers
    from desktop_recovery import _install_ready

    def frame(name):
        with Image.open(ROOT / ".runtime/trial10" / f"joint034-{name}.png") as im:
            return np.asarray(im.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR))[:,:,::-1].copy()

    class Recorder(OfflineController):
        def touch_down(self, contact, x, y, pressure):
            return self.click(x, y)

        def touch_up(self, *args):
            return True

        def click(self, x, y, *args):
            self.taps.append((x, y))
            self.image = self.after
            return True

    class NativeFlow:
        def flow(self, action, **kw):
            port = kw.pop("screen_tasks", None) or self.tasker
            return flow.execute(port, {"buttons":{}}, action, None, None, 3000, **kw)

    class Worker(DesktopLive, NativeFlow):
        pass

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT / "resource").wait().succeeded
    ctrl = Recorder(frame("mid3"))
    assert ctrl.set_screenshot_use_raw_size(True) and ctrl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, ctrl)
    tasker.screen_recognizers = SessionRecognizers(resource)
    _install_ready(flow, lambda:None)
    # Despite the archive name, r4a shows a teammate fighting in round 3.
    # Both images have the same native combat signal and round number.
    for after, valid in (("r3end", True), ("r4a", False), ("r4mid", False), ("r1b", False), ("9check", False)):
        # Baseline is the 0.3.6 round guard without the new terminal.
        ctrl.image, ctrl.after, ctrl.taps = frame("mid3"), frame(after), []
        baseline = flow.execute(tasker, {"buttons":{}}, "ready-battle", None, None, 3000, expected_round=3)
        assert baseline == dict(startedRound=3, submitted=True) and len(ctrl.taps) == 1
        print("baseline", after, baseline)
        ctrl.image, ctrl.after, ctrl.taps = frame("mid3"), frame(after), []
        c = Worker()
        c.state, c.a, c.tasker, c.guard = NS(game=0,round=3,mode_id="mode_multi_funny"), NS(multi=True), tasker, Mock()
        start = perf_counter()
        try:
            result = c.flow("ready-battle", expected_round=3)
        except RuntimeError as exc:
            assert not valid, (after, str(exc), ctrl.taps)
            if after == "r4a":
                assert "观战" in str(exc), str(exc)
            print(after, str(exc), ctrl.taps, round(perf_counter()-start,3))
        else:
            print(after, result, ctrl.taps, round(perf_counter()-start,3))
            assert valid and result["startedRound"] == 3 and result["readyProof"]["signal"] == "Battle.InProgress"
        assert len(ctrl.taps) == 1 and 1100 < ctrl.taps[0][0] < 1270 and 80 <= ctrl.taps[0][1] <= 145
        try:
            c.flow("ready-battle", expected_round=3)
        except RuntimeError as exc:
            assert "不重复" in str(exc)
        else:
            raise AssertionError("retried")
        assert len(ctrl.taps) == 1
    from harness.screen.session import run_sequence
    ctrl.image, ctrl.after, ctrl.taps = frame("mid3"), frame("r3end"), []
    c = Worker()
    c.state, c.a, c.tasker, c.guard = NS(game=0,round=3,mode_id="mode_multi_funny"), NS(multi=True), tasker, Mock()
    nested = []
    run_sequence(tasker, [lambda port: nested.append(c.flow("ready-battle", screen_tasks=port,
                                                            expected_round=3))], name="Check.Nested")
    assert len(ctrl.taps) == 1 and nested[0]["readyProof"]["round"] == 3
    print("nested", nested)


if __name__ == "__main__":
    replay() if "--frames" in sys.argv else unittest.main()
