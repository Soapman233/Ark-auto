"""Rank-recovery verification. --frames uses a Maa offline controller only."""
from contextlib import nullcontext
from copy import deepcopy
import json
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter, process_time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_desktop_joint import KIT, ROOT, RankClient, joint
import desktop_hud


class HudTests(unittest.TestCase):
    def test_hud_gate_counts_elapsed_time_and_does_not_extend_an_armed_clock(self):
        live = RankClient()
        snap = dict(live._observation)
        for seconds, available, elapsed, proceed in (
            (40, 6, 1, False), (6, 40, 1, False), (7, 7, 1, True),
            (40, 7, 2.1, False), (0, 30, .1, False), (126, 30, .1, False),
            (None, 40, .1, False), (15, 20, -1, False)):
            with self.subTest(seconds=seconds, available=available, elapsed=elapsed):
                snap["prepSeconds"] = seconds
                with patch.object(desktop_hud, "perf_counter", return_value=100+elapsed):
                    self.assertEqual(desktop_hud._in_time(live, snap, 100, available, 5), proceed)

    def test_ineligible_recovery_uses_original_path(self):
        class Reader:
            __module__ = "harness.screen.read"

        live = RankClient()
        live.reader = Reader()
        live.tasker = type("Tasks", (), {"screen_recognizers": True})()
        self.assertTrue(desktop_hud._supported(live))
        for attr, value in (("clock", None), ("_grid_ticket", (1,)), ("_supply_started", 0),
                            ("_desktop_recovery", (live.state.game, live.state.round))):
            with patch.object(live, attr, value, create=True):
                self.assertFalse(desktop_hud._supported(live))
        for attr, value in (("round", 14), ("round", 15), ("dirty_areas", ["hand"]), ("end_round", 10)):
            with patch.object(live.state, attr, value):
                self.assertFalse(desktop_hud._supported(live))
        for flag in ({"multi": False}, {"holdingsApplied": True}):
            with patch.dict(live.facts, flag):
                self.assertFalse(desktop_hud._supported(live))

    def test_contradictory_aligned_evidence_never_retries_or_submits(self):
        for section, name, value in (
                ("snap", "screen", "battle"), ("snap", "canReady", False),
                ("snap", "prepSeconds", 5), ("snap", "round", 11),
                ("snap", "prepSeconds", 126), ("snap", "prepSeconds", None),
                ("self", "canReady", False), ("self", "bandId", "band_bonus"),
                ("self", "deployCount", 5), ("self", "deployCap", 11), ("self", "lp", 26),
                ("self", "funds", 4), ("config", "modeId", "mode_multi_abyss"),
                ("match", "round", 9), ("match", "stageId", "act3autochess_m03"),
                ("shop", "rewardPending", True), ("shop", "rewardOffer", {"slots": [1]}),
                ("shop", "rewardPhase", True), ("shop", "levelPreview", True),
                ("portrait", None, "band_bonus"), ("portrait", None, None)):
            with self.subTest(section=section, key=name):
                live = RankClient()
                first = (live._observation, live.observed, live.state.band_id)
                snap, view, band = deepcopy(first)
                if section == "portrait":
                    band = value
                else:
                    where = {"snap": snap, "shop": view["self"]["shop"], **view}
                    where[section][name] = value
                with patch("desktop_hud.rank_frame", side_effect=[first, (snap, view, band)]):
                    self.assertFalse(joint.unresolved_ready(live, live.calibration))
                live.observe.assert_not_called()
                live.command_band.assert_not_called()
                live.read_observation.assert_not_called()
                self.assertEqual(live.trace, [])

    def _unsent(self):
        class Reader:
            __module__ = "harness.screen.read"

            def read(self, frame):
                raise AssertionError("obstructed capture reached the full state reader")

        live = RankClient(1)
        live.guard.pc = False
        live.state.dirty_areas = ["board", "hand"]
        live.state.mode_id, live.state.stage_id = "mode_multi_abyss", "act3autochess_m12"
        live._desktop_recovery = live.state.game, live.state.round
        live.facts["holdingsApplied"] = True
        live.tasker = NS(screen_recognizers=True)
        live.reader = Reader()
        frame = NS(hit=Mock(side_effect=lambda n:n in ("Scene.BoardVisible","Scene.Obstruction")))
        live.read_observation.side_effect = lambda entry:live.reader.read(frame)
        modules = {"harness.screen.read": NS(integer=int),
                   "harness.screen.state": NS(screen_snapshot=lambda f:live._observation),
                   "desktop_recovery": NS(_joint_mode=Mock(side_effect=AssertionError("blocked frame")))}
        self.enterContext(patch.dict(sys.modules, modules))
        return live,frame

    def test_unsent_reduction_only_on_mumu_m12_otherwise_full_native_block(self):
        live,frame = self._unsent()
        reader = live.reader
        for pc,mode,stage,bind in ((False,"abyss","12",True), (True,"abyss","12",False),
                                    (False,"funny","12",False), (False,"abyss","01",False)):
            with self.subTest(pc=pc,mode=mode,stage=stage), patch("desktop_phase_watch._bind_probe",return_value=None) as start:
                live.guard.pc = pc
                live.state.mode_id, live.state.stage_id = "mode_multi_"+mode, "act3autochess_m"+stage
                frame.hit.reset_mock()
                result = desktop_hud.deployment_frame(live, started=perf_counter(), available=20, minimum=5)
                self.assertEqual(result, ({},None,None))
                self.assertIs(live.reader,reader)
                self.assertEqual([m.args[0] for m in frame.hit.call_args_list],
                                 ["Recovery.Notice","Scene.BoardVisible","Scene.Obstruction"])
                if bind:
                    start.assert_called_once_with(frame,1,unsent=True)
                else:
                    start.assert_not_called()
        self.assertEqual(live.trace,[])

    def test_changed_binding_never_causes_another_capture(self):
        live,frame = self._unsent()
        reader = live.reader
        with patch("desktop_phase_watch._probe_obstruction",side_effect=RuntimeError("frame changed")):
            with self.assertRaisesRegex(RuntimeError,"frame changed"):
                desktop_hud.deployment_frame(live, started=perf_counter(), available=20, minimum=5)
        self.assertIs(live.reader,reader)
        live.read_observation.assert_called_once_with(entry="ReadScreen")
        self.assertEqual(live.trace,[])


def benchmark(rejections=False):
    """Time complete, alternating two-frame rank checks after OCR warmup."""
    if Path(sys.executable).resolve().parent != KIT / "runtime":
        raise SystemExit("Use ArkHarness runtime/python.exe")
    sys.path.insert(0, str(KIT))
    os.environ["PATH"] = str(KIT / "runtime") + os.pathsep + os.environ["PATH"]
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness import catalog
    from harness.screen import flow
    from harness.screen.device.hud import read_json
    from harness.screen.native import OfflineController
    from harness.screen.read import Reader, CATALOG, read_screen
    from harness.screen.session import SessionRecognizers
    from desktop_portrait import identify_commander
    import desktop_terrain

    class RecordingController(OfflineController):
        def screencap(self):
            self.count += 1
            if self.count == 2 and self.second is not None:
                self.image = self.second
            return self.image

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    desktop_terrain.install()
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT / "resource").wait().succeeded
    ctl = RecordingController(np.zeros((720, 1280, 3), dtype=np.uint8))
    ctl.count, ctl.second = 0, None
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, ctl)
    tasker.screen_recognizers = SessionRecognizers(resource)
    images = {}
    clients = {}
    for rnd, name in ((8, "err7"), (9, "9mid"), (10, "clear")):
        with Image.open(ROOT / f".runtime/trial10/joint034-{name}.png") as image:
            ctl.image = images[rnd] = np.asarray(image.convert("RGB").resize(
                (1280, 720), Image.Resampling.BILINEAR))[:, :, ::-1].copy()
        c = clients[rnd] = RankClient(rnd)
        c.guard.pc = False
        c.gd = catalog.load().for_mode(c.state.mode_id)
        c.reader = Reader(CATALOG, read_json(KIT / "calib/slots.json"))
        c.tasker = tasker
        c.observed = read_screen(tasker, c.reader)
        c.reader.mode_id_hint, c.reader.stage_hint = "mode_multi_abyss", "act3autochess_m06"
        c.command_band = lambda: identify_commander(tasker, False)

    def measure(rnd, aligned, changed=False, previous=None):
        c = clients[rnd]
        original = c.reader
        c._fallback_key = None
        c.trace = []
        c.facts.update(screen="preparation", holdingsApplied=False)
        ctl.image, ctl.count = images[rnd], 0
        ctl.second = images[9] if changed else None
        seen = []

        def observe():
            c._observation = flow.observe_snapshot(tasker)
            return c._observation["screen"]

        def read(entry):
            assert c.reader.mode_id_hint is c.reader.stage_hint is None
            view = read_screen(tasker, c.reader, entry=entry)
            seen.append(view)
            return view

        c.observe, c.read_observation = observe, read
        ctx = nullcontext() if aligned else patch("desktop_hud._supported", return_value=False)
        if previous:
            ctx = patch("desktop_hud.rank_frame", lambda live, **kw: previous(live))
        with ctx:
            begin, cpu = perf_counter(), process_time()
            ok = joint.unresolved_ready(c, c.calibration)
            sec, cpu_sec = perf_counter() - begin, process_time() - cpu
        assert c.reader is original and c.reader.mode_id_hint == "mode_multi_abyss"
        assert c.reader.stage_hint == "act3autochess_m06"
        assert len(seen) == 2 and (ctl.count == 2 if aligned else ctl.count >= 6), (len(seen), ctl.count)
        if changed:
            assert not ok and c.trace == [] and c._observation["round"] == 9
            assert seen[1]["match"]["round"] == 9 if previous else not seen[1]
            return dict(seconds=round(sec, 4), cpuSec=round(cpu_sec, 4), captures=ctl.count,
                        fullReads=sum(bool(v) for v in seen), submissions=len(c.trace))
        assert ok and c.trace == ["ready", "battle"]
        return dict(seconds=round(sec, 4), cpuSec=round(cpu_sec, 4), captures=ctl.count,
                    evidence=c.rows[-1]["result"]["verifiedBoard"],
                    prepSeconds=c._observation["prepSeconds"], shop=seen[1]["self"]["shop"])

    timings = []
    out = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment039"))/"clock"
    out.mkdir(parents=True, exist_ok=True)
    if rejections:
        # Compare the same two archived images in one warmed OCR process.
        from hashlib import sha256
        from importlib.util import spec_from_file_location, module_from_spec
        path = ROOT / "dist/ArkAuto-Joint038-win-x64/tools/desktop_hud.py"
        if sha256(path.read_bytes()).hexdigest() != "5eba378d9ca7f7232cdd60f30b887ee4957f5dcf4e6ab9657f8047ac1796f667":
            raise ValueError("Missing the frozen v0.3.8 HUD reader")
        spec = spec_from_file_location("previous_hud", path)
        prior = module_from_spec(spec)
        spec.loader.exec_module(prior)
        for order in (("previous", "current"), ("current", "previous")) * 2:
            pair = {k: measure(10, True, True, prior.rank_frame if k == "previous" else None)
                    for k in order}
            timings.append(pair)
            print(pair, flush=True)
        report = dict(offline=True, sourceRounds=[10, 9], cases=timings,
                      medianSec={k: median(row[k]["seconds"] for row in timings) for k in order})
        (out / "rank-round-changed.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
        print(report["medianSec"])
        return
    for rnd in (8, 9, 10):
        for order in ((False, True), (True, False)):
            runs = {aligned: measure(rnd, aligned) for aligned in order}
            for field in ("evidence", "prepSeconds", "shop"):
                assert runs[False][field] == runs[True][field], (field, runs)
            for result in runs.values():
                del result["shop"]
            timings.append(dict(round=rnd, first="aligned" if order[0] else "baseline",
                                baseline=runs[False], aligned=runs[True]))
            print(rnd, runs[False]["seconds"], runs[True]["seconds"], flush=True)
    measure(10, True, changed=True)
    report = dict(offline=True, cases=timings, rejectedRoundChange=True, medianSec={})
    for key in ("baseline", "aligned"):
        report["medianSec"][key] = median(r[key]["seconds"] for r in timings)
    (out / "paired.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print(report["medianSec"])


if __name__ == "__main__":
    if sys.argv[1:] in (["--frames"], ["--reject-frames"]):
        benchmark(sys.argv[1] == "--reject-frames")
    else:
        unittest.main()
