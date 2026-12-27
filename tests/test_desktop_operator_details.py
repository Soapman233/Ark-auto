"""Read-only joint attach checks. --frames uses only an in-memory Maa controller."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = BUNDLE / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(BUNDLE/"tools"), str(KIT)]
import desktop_operator_details as details
from desktop_worker import DesktopLive


def request():
    return dict(session="offline", token="fixture", device="adb", commander="band_amiya",
                mode="joint", modeId="mode_multi_funny", stageId="act3autochess_m01", round=10)


def session():
    return NS(req=request(), guard=NS(check=Mock(), pc=False), state=NS(), mode="auto", report=Mock(),
              a=NS(start="attach", multi=True), multi_modes={"mode_multi_funny"},
              facts=dict(start="attach", multi=True, screen="operatorDetails"),
              tasker=NS(screen_recognizers=NS(pending_facing=None, resource=Mock())))


class OperatorDetailsTests(unittest.TestCase):
    def test_current_gate_revokes_permission_during_ocr(self):
        for fault in ("valid", "pending", "hud", "local", "task", "stop", "epoch", "round", "ready", "shop"):
            with self.subTest(fault=fault):
                app = session()
                app.facts.update(start="current")
                app.req.update(start="jointBriefing", round=None)
                app.state = NS(mode_id=app.req["modeId"], band_id=app.req["commander"], game=3,
                               stage_id=app.req["stageId"], round=10, clock_round=10)
                tick = [1000]
                app.clock, app.prep_deadline = object(), Mock(return_value=1020)
                app.stop_event = NS(is_set=Mock(return_value=False))

                def evidence(*args, **kwargs):
                    if check.frames:
                        if fault == "pending":
                            app.state.pending_action = dict(command="sell")
                        elif fault == "hud":
                            tick[0] += 1
                        elif fault == "local":
                            app.prep_deadline.return_value = tick[0]+5
                        elif fault == "task":
                            app.req["session"] = "other"
                        elif fault == "stop":
                            app.stop_event.is_set.return_value = True
                        elif fault == "epoch":
                            app._desktop_ready_epoch = 1
                        elif fault == "round":
                            app.state.round = 11
                        elif fault == "ready":
                            app._ready_attempt = (3, 10)
                        elif fault == "shop":
                            app._shop_rescan = ("pending",)
                    return dict(seconds=6 if fault=="hud" else 20, name="sample", life=10, funds=8)

                def call(step):
                    return check.analyze(None, NS(custom_recognition_param=json.dumps(step), image=None))

                with patch.object(details, "perf_counter", side_effect=lambda:tick[0]), \
                        patch("harness.screen.native.Frame"), patch.object(details, "_evidence", side_effect=evidence):
                    expected = details._requested(app)
                    self.assertIsNotNone(expected)
                    check = details._Check(app, expected)
                    self.assertIsNotNone(call(details.BEFORE))
                    self.assertEqual(call(details.GATE) is not None, fault=="valid")
                    if fault != "valid":
                        self.assertIsNone(call(details.GATE))
                        self.assertEqual(len(check.frames), 1)

    def test_joint_attach_needs_prior_read_and_no_pending_input(self):
        self.assertIsNotNone(details._requested(session()))
        for change in (lambda s:s.req.pop("stageId"), lambda s:s.req.pop("commander"),
                       lambda s:s.req.update(round=None), lambda s:s.req.update(modeId="mode_single_20"),
                       lambda s:s.req.update(start="jointBriefing"), lambda s:s.req.update(mode="solo"),
                       lambda s:s.facts.update(hasCheckpoint=True), lambda s:s.facts.update(start="current"),
                       lambda s:s.facts.update(reconnecting=True), lambda s:s.facts.update(screen="matchInfo"),
                       lambda s:setattr(s.state, "pending_action", {}), lambda s:setattr(s.a, "multi", False),
                       lambda s:setattr(s.guard, "pc", True), lambda s:setattr(s, "_briefing_armed", True)):
            live = session()
            change(live)
            self.assertFalse(details.recover(live))
            live.tasker.screen_recognizers.resource.get_node_data.assert_not_called()

    def test_refuse_changed_native_action(self):
        action = dict(type="Click", param=dict(target=[1030,70,1,1], target_offset=[0]*4))
        node = dict(enabled=True, repeat=1, action=action, recognition=dict(
            type="And", param=dict(all_of=["Rest.Text", "Screen.OperatorDetailsVisible"])))
        self.assertTrue(details._native(node))
        for edit in (dict(repeat=2), dict(next=["Scene.FoldShop"]), dict(inverse=True),
                     dict(action=dict(action, type="Swipe")), dict(action=dict(action, param=dict(
                         target=[1031,70,1,1], target_offset=[0]*4))), dict(recognition=dict(type="DirectHit"))):
            self.assertFalse(details._native(dict(node, **edit)))

    @patch.object(details, "_native", return_value=True)
    @patch.object(details, "_run")
    def test_partial_or_duplicate_receipts_never_retry(self, run, _native):
        for count, success, completed, frames in ((1,True,True,2), (0,True,True,3), (2,True,True,3),
                                                  (1,False,True,3), (1,True,False,3)):
            live = session()
            def invoke(live, check):
                check.frames = [dict(seconds=90)] * frames
                click = NS(name=details.CLOSE, completed=completed, action=NS(action="Click", success=success))
                return NS(nodes=[click]*count, names=[details.ENTRY, details.BEFORE, details.CLOSE, details.AFTER],
                          finished=lambda _:True)
            run.side_effect = invoke
            with self.assertRaisesRegex(ValueError, "未重复操作"):
                details.recover(live)
            self.assertFalse(details.recover(live))
            self.assertEqual(run.call_count, 1)
            run.reset_mock()

    def test_manual_close_rereads_once_and_keeps_match_validation(self):
        class Snapshot:
            def io_snapshot(self):
                self.facts["screen"] = next(self.scenes)
                self._observation = dict(round=10, canReady=self.facts["screen"] == "preparation")

        class Worker(DesktopLive, Snapshot):
            pass

        live = Worker()
        vars(live).update(vars(session()))
        live.req.pop("stageId")
        live.scenes = iter(["operatorDetails", "operatorDetails"])
        with self.assertRaisesRegex(ValueError, "手动关闭"):
            live.io_snapshot()
        live.scenes = iter(["operatorDetails", "preparation"])
        live.read_observation = Mock(return_value=dict(config=dict(modeId=live.req["modeId"]), match=dict(round=9)))
        live.command_band = Mock(return_value=live.req["commander"])
        with self.assertRaisesRegex(ValueError, "回合"):
            live.io_snapshot()
        live.scenes = iter(["operatorDetails", "preparation"])
        live.read_observation.return_value["match"]["round"] = 10
        live.io_snapshot()
        live.tasker.screen_recognizers.resource.get_node_data.assert_not_called()


def replay():
    """The stored frames are separate captures, not a historic click receipt."""
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"], OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen import flow
    from harness.screen.device.hud import read_json
    from harness.screen.native import OfflineController
    from harness.screen.read import CATALOG, Reader, read_screen
    from harness.screen.session import SessionRecognizers
    from desktop_portrait import identify_commander
    import desktop_terrain

    def image(path):
        with Image.open(path) as src:
            assert src.width * 9 == src.height * 16
            return np.asarray(src.convert("RGB").resize((1280,720), Image.Resampling.BILINEAR))[:,:,::-1].copy()

    class Recorder(OfflineController):
        def click(self, x, y, *args):
            self.taps.append((x,y))
            self.image = self.after
            return True

        def touch_down(self, contact, x, y, *args):
            return self.click(x,y)

        def touch_up(self, *args):
            return True

    run = ROOT/"runs/desktop/joint034-live-01-f"
    archived = json.loads((run/"request.json").read_text("utf-8-sig"))
    status = json.loads((run/"status.json").read_text("utf-8-sig"))
    terminal = next(row for row in map(json.loads, (run/"live/alpha-ark/game00/decisions.jsonl")
                    .read_text("utf-8").splitlines()) if row["decision"] == "stop")
    assert terminal["screen"] == "operatorDetails" and status["message"] == terminal["error"]
    blocked = image(run/"live/alpha-ark"/terminal["screenshot"])
    before, clear, other, shop = [image(ROOT/".runtime/trial10"/f"joint034-{name}.png")
                                  for name in ("r9late","clear","game5","buy")]
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    desktop_terrain.install()
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    ctl = Recorder(before)
    ctl.taps, ctl.after = [], clear
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, ctl)
    tasker.screen_recognizers = SessionRecognizers(resource)
    reader = Reader(CATALOG, read_json(KIT/"calib/slots.json"))
    previous = read_screen(tasker, reader)
    assert previous["match"]["round"] == archived["round"] == 10
    assert previous["config"]["modeId"] == archived["modeId"]
    assert identify_commander(tasker, False) == archived["commander"]
    assert "stageId" not in archived and previous["match"]["stageId"] == "act3autochess_m01"
    current = dict(archived, stageId=previous["match"]["stageId"])

    class Native:
        def io_snapshot(self):
            self._observation = flow.observe_snapshot(self.tasker)
            self.facts.update(screen=self._observation["screen"])

        def read_observation(self, *, screen_tasks=None, entry="ReadScreen"):
            assert screen_tasks is None
            return read_screen(self.tasker, self.reader, entry=entry)

    class Worker(DesktopLive, Native):
        pass

    def attempt(req, start=blocked, after=clear):
        live = Worker()
        vars(live).update(vars(session()), req=req, reader=reader, tasker=tasker)
        ctl.image, ctl.after, ctl.taps = start, after, []
        try:
            live.io_snapshot()
        except ValueError as error:
            return dict(accepted=False, taps=ctl.taps, message=str(error))
        assert live.facts["screen"] == "preparation" and live._verified_band == current["commander"]
        return dict(accepted=True, taps=ctl.taps, proof=live.report.write.call_args.kwargs["operatorRecovery"])

    samples = dict(archived=attempt(archived), current=attempt(current),
                   wrongRound=attempt(dict(current, round=9)), changedScene=attempt(current, other),
                   expandedShop=attempt(dict(current, round=1), shop), noTransition=attempt(current, after=blocked))
    for key, row in samples.items():
        assert row["accepted"] == (key == "current"), (key, row)
        assert row["taps"] == ([(1030,70)] if key in ("current","noTransition") else []), (key, row)
    print(json.dumps(dict(offline=True, deviceInputs=0, addedRequestField="stageId", samples=samples),
                     ensure_ascii=False))


if __name__ == "__main__":
    replay() if sys.argv[1:] == ["--frames"] else unittest.main()
