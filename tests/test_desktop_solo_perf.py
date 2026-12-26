"""Offline worker tests. --replay reads an existing trial and its rotated logs."""
from copy import deepcopy
from datetime import datetime
import gzip
import json
import os
from pathlib import Path
import re
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".runtime/ark-full/ArkHarness"
sys.path.insert(0, str(ROOT / "tools"))
import desktop_solo_perf as perf


def pipeline(name):
    return json.loads((KIT / "resource/pipeline" / f"{name}.json").read_text(encoding="utf-8-sig"))


class WaitTests(unittest.TestCase):
    def setUp(self):
        self.run, self.analyze = Mock(), Mock()
        self.frame = Mock()
        self.hud = {"Battle.BadgeTop", "Battle.BadgeBottom"}
        self.frame.hit.side_effect = self.hud.__contains__
        self.flow = NS(run_task=self.run, Frame=Mock(return_value=self.frame),
                       NavigationRecognition=NS(analyze=self.analyze))
        self.plan = perf._battle_plan(pipeline("BATTLE"), pipeline("SCENE"))
        self.assertTrue(perf._install_wait(self.flow, self.plan))

    def test_no_solo_pc_boss_or_unrelated_override(self):
        for mode, device in (("joint", "other"), ("other", "adb"), ("solo", "pc")):
            self.assertFalse(perf.install(dict(device=device, mode=mode), None))
        self.assertFalse(perf._install_wait(self.flow, self.plan))
        for entry, opts in (("Battle.WaitBattle", {"Battle.BossTiming": {"enabled": True}}),
                            ("Battle.WaitBattle", {"Battle.Wave": {"rate_limit": 500}}),
                            ("Battle.StartBattle", {}), ("Panel.InspectEnemies", {})):
            self.flow.run_task(None, entry, opts)
            self.assertIs(self.run.call_args.args[2], opts)

    def test_solo_gates_only_results_and_retains_recovery_at_original_rate(self):
        options = {"Battle.WaitBattle": {"timeout": 56789}}
        self.flow.run_task(None, "Battle.WaitBattle", options)
        got = self.run.call_args.args[2]
        self.assertEqual(got["Battle.WaitBattle"]["timeout"], 56789)
        self.assertEqual(set(got["Battle.Wave"]), {"next"})
        routes = got["Battle.Wave"]["next"]
        self.assertEqual(routes[0], "Live.StopRequested")
        self.assertNotIn("Battle.JointDefense", routes)
        self.assertIn("[JumpBack]Scene.CloseOperator", routes)
        self.assertIn("Battle.BossTiming", routes)
        self.assertEqual(got[perf.EXIT]["any_of"], ["Battle.RestAfterBattle", {
            "recognition": "And", "all_of": [perf.PROBE, {
                "recognition": "Or", "any_of": ["Battle.BountyAfterBattle", "Battle.MatchEnded"]}]},
            "Battle.Disconnected"])
        self.assertNotIn("Battle.Wave", options)
        changed = pipeline("SCENE")
        changed["Scene.BattleExit"]["any_of"].append("Extra.Recovery")
        self.assertEqual(perf._battle_plan(pipeline("BATTLE"), changed), {})

    def test_full_check_on_hud_loss_heartbeat_and_unknown_geometry(self):
        rec = NS(action="wait-battle", boss_timing=None)
        arg = NS(custom_recognition_param=json.dumps(perf.PROBE), image=NS(shape=(720, 1280, 3)))
        check = self.flow.NavigationRecognition.analyze
        with patch.object(perf, "monotonic", side_effect=[1, 1.65, 2.3, 3, 3.65, 8.1]):
            self.assertTrue(check(rec, None, arg))
            self.assertIsNone(check(rec, None, arg))
            self.hud.clear()
            self.assertTrue(check(rec, None, arg))
            self.hud.update(["Battle.BadgeTop", "Battle.BadgeBottom"])
            self.assertTrue(check(rec, None, arg))
            self.assertIsNone(check(rec, None, arg))
            self.assertTrue(check(rec, None, arg))
        arg.image.shape = (1080, 1920, 3)
        self.assertTrue(check(rec, None, arg))
        arg.custom_recognition_param = '"snapshot"'
        self.assertIs(check(rec, None, arg), self.analyze.return_value)


class JointWaitTests(unittest.TestCase):
    def setUp(self):
        self.battle, self.scene = pipeline("BATTLE"), pipeline("SCENE")
        self.frame = Mock()
        self.hud = {"Battle.MultiReadyWaiting", "Battle.BadgeTop", "Battle.BadgeBottom"}
        self.frame.hit.side_effect = self.hud.__contains__
        self.flow = NS(run_task=Mock(), Frame=Mock(return_value=self.frame),
                       NavigationRecognition=NS(analyze=Mock()))
        self.plan = perf._joint_plan(self.battle, self.scene)

    def test_preserve_stop_defense_modal_draft_and_disconnect_polling(self):
        for phase, gate, target in (("Battle.WaitingForTeam", perf.TEAM_PROBE, "Battle.RestAfterBattle"),
                                    ("Battle.Wave", perf.WAVE_PROBE, "Battle.MatchEnded")):
            self.assertEqual(set(self.plan[phase]), {"next"})
            keys = self.plan[phase]["next"]
            self.assertEqual(["Scene.BattleExit" if n == gate + "Exit" else n for n in keys],
                             self.battle[phase]["next"])
            self.assertEqual(keys[:3], ["Live.StopRequested", "Multi.Spectating", "Battle.JointDefense"])
            native = self.scene["Scene.BattleExit"]["any_of"]
            routes = self.plan[gate + "Exit"]["any_of"]
            self.assertEqual(routes, [dict(recognition="And", all_of=[gate, target]) if n == target else n
                                      for n in native])
            self.assertIn("Battle.BountyAfterBattle", routes)
            self.assertIn("Battle.Disconnected", routes)
        self.assertNotIn("Battle.JointDefense", self.plan)
        self.assertNotIn("Battle.BossTiming", self.plan)
        self.assertNotIn(perf.PROBE, self.plan)

    def test_no_known_pipeline_assumptions_after_an_update(self):
        for key in ("Battle.Wave", "Battle.WaitingForTeam"):
            changed = deepcopy(self.battle)
            changed[key]["next"].append("Future.RecoveryRoute")
            self.assertEqual(perf._joint_plan(changed, self.scene), {})
            changed = deepcopy(self.battle)
            changed[key]["rate_limit"] = 1200
            self.assertEqual(perf._joint_plan(changed, self.scene), {})
        self.scene["Scene.BattleExit"]["any_of"].remove("Battle.Disconnected")
        self.assertEqual(perf._joint_plan(self.battle, self.scene), {})

    def test_joint_devices_and_passthrough_of_boss_or_other_task(self):
        for device in ("adb", "pc"):
            run = Mock()
            flow = NS(run_task=run, NavigationRecognition=NS(analyze=Mock()))
            with patch.dict(sys.modules, {"harness.screen": NS(flow=flow)}):
                self.assertTrue(perf.install({"mode": "joint", "device": device}, KIT))
            opts = {"Battle.WaitBattle": {"timeout": 20000}}
            flow.run_task(None, "Battle.WaitBattle", opts)
            self.assertEqual(run.call_args.args[2], {**opts, **self.plan})
            for entry, options in (("Battle.WaitBattle", {"Battle.BossTiming": {"enabled": True}}),
                                   ("Battle.WaitBattle", {"Battle.Wave": {"rate_limit": 900}}),
                                   ("Battle.ReadyBattle", {})):
                flow.run_task(None, entry, options)
                self.assertIs(run.call_args.args[2], options)

    def test_single_skip_only_on_matching_same_phase_and_short_interval(self):
        self.assertTrue(perf._install_wait(self.flow, self.plan))
        check = self.flow.NavigationRecognition.analyze
        arg = NS(custom_recognition_param=json.dumps(perf.TEAM_PROBE), image=NS(shape=(720, 1280, 3)))
        rec = NS(action="wait-battle", boss_timing=None)
        with patch.object(perf, "monotonic", side_effect=[1, 1.65, 2.3, 2.95, 3.6, 4.25, 4.9, 5.55, 6.9]):
            self.assertTrue(check(rec, None, arg))
            self.assertIsNone(check(rec, None, arg))
            self.assertTrue(check(rec, None, arg))
            self.hud.remove("Battle.MultiReadyWaiting")
            self.assertTrue(check(rec, None, arg))
            arg.custom_recognition_param = json.dumps(perf.WAVE_PROBE)
            self.assertTrue(check(rec, None, arg))
            self.assertIsNone(check(rec, None, arg))
            self.assertTrue(check(rec, None, arg))
            self.hud.remove("Battle.BadgeTop")
            self.assertTrue(check(rec, None, arg))
            self.hud.add("Battle.BadgeTop")
            self.assertTrue(check(rec, None, arg))
            arg.image.shape = (1080, 1920, 3)
            self.assertTrue(check(rec, None, arg))
            arg.image.shape = (720, 1280, 3)
            rec.boss_timing = object()
            self.assertTrue(check(rec, None, arg))


def fixture(mode="joint", device="adb"):
    # Native Reader.read fills the rest of the frame, including prices and
    # multiplayer HUD, before it calls read_bonds. Only the grid may change.
    class Reader:
        def read_bonds(self, frame, scene, *, leader=False):
            if "bond_boxes" in vars(frame):
                frame.history.append(("crops", frame.bond_boxes(leader=leader)))
                return frame.new_bonds
            frame.history.append(("native", scene))
            return frame.native_bonds

    class Native:
        def _refresh(self, action, st):
            return self.receipt

        def read_observation(self, *, screen_tasks=None, entry="ReadScreen"):
            self.reads.append((screen_tasks, entry))
            data = deepcopy(self.current)
            data["self"]["bonds"] = self.reader.read_bonds(self.frame, "preparation")
            return data

        def log(self, row):
            return row

    class Client(perf.SoloPerf, Native):
        pass

    client = Client()
    client.req = dict(mode=mode, device=device)
    client.a = NS(multi=mode == "joint")
    client.guard = Mock()
    client.gd = NS(boss_round=14, hidden_round=15)
    client.track = NS(deployed_chess_count=lambda: 2)
    client.state = NS(game=0, round=5, actions=4, mode_id=mode, stage_id="m11", shop_level=3,
                      dirty_areas=[], shop_level_uncertain=False, pending_action=None, reconnecting=False,
                      layout_before=None, layout_step=None, pending_equipment_reward=None, end_round=None,
                      pending_mimic_recruit=None, pending_upgrade_round=None)
    client._shop_open, client._collapsed = True, None
    client.reader = Reader()
    client.observed = {"config": {"modeId": mode}, "match": {"round": 5, "stageId": "m11"},
                       "self": {"shop": {"level": 3, "slots": [{"id": "old", "price": 2}], "rewardPhase": False},
                                "funds": 9, "deployCount": 2, "canReady": True,
                                "bonds": [dict(bondId="a", layers=2), dict(bondId="b", layers=0)]}}
    client.receipt = dict(action="refresh", clicked=True, before=dict(round=5, level=3, funds=9),
                          after=dict(round=5, level=3, funds=8))
    client.current = deepcopy(client.observed)
    client.current["match"].update(prepSeconds=12, syncId=89)
    client.current["self"].update(funds=8)
    client.current["self"]["shop"].update(slots=[{"id": "fresh", "price": 7}])
    client.reads = []
    pitch = 80 if device == "adb" else 72
    rows = [NS(box=[x, 60, 16, 45], score=.9) for x in (300, 300 + pitch)]
    client.frame = NS(history=[], node=Mock(return_value=NS(hit=True, all_results=rows)),
                      attach=Mock(return_value=dict(box=[60, 16, 45], pitch=pitch)),
                      scene=lambda: "preparation", hit={"Rest.Text", "Shop.Expanded"}.__contains__,
                      new_bonds=[dict(bondId="a", layers=7), dict(bondId="b", layers=0)],
                      native_bonds=[dict(bondId="new", layers=3)])
    return client


def refresh(client):
    receipt = client._refresh(123, client.observed)
    client.state.actions += 1
    return receipt


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.integer = Mock(side_effect=lambda frame, key, *args: 5 if key == "Round.Number" else 8)
        p = patch.dict(sys.modules, {"harness.screen.read": NS(screen_integer=self.integer)})
        p.start()
        self.addCleanup(p.stop)

    def test_only_grid_reused_all_clients_keep_fresh_hud_shop_and_layers(self):
        for mode in ("solo", "joint"):
            for device in ("adb", "pc"):
                c = fixture(mode, device)
                self.assertIs(refresh(c), c.receipt)
                state = c.read_observation(screen_tasks="bound", entry="Screen.ReadPreparation")
                self.assertEqual(c.reads, [("bound", "Screen.ReadPreparation")])
                self.assertEqual(c.frame.history[0][0], "crops")
                self.assertEqual(state["self"]["bonds"], c.frame.new_bonds)
                self.assertEqual(state["self"]["shop"], c.current["self"]["shop"])
                self.assertEqual(state["self"]["funds"], 8)
                self.assertEqual(state["match"], c.current["match"])
                self.assertNotIn("read_bonds", vars(c.reader))
                c.read_observation(entry="Screen.ReadPreparation")
                self.assertEqual(c.frame.history[-1][0], "native")
                self.assertEqual(c.log({"decision": "starting battle"})["refreshGrid"], {"attempts": 1, "hits": 1})
                c.guard.check.assert_called()

    def test_no_shortcut_after_uncertain_or_stale_refresh(self):
        for change in (lambda c: c.state.dirty_areas.append("board"), lambda c: setattr(c.state, "round", 6),
                       lambda c: setattr(c.state, "reconnecting", True), lambda c: setattr(c.state, "actions", 9),
                       lambda c: setattr(c.state, "shop_level_uncertain", True), lambda c: setattr(c, "_shop_open", False),
                       lambda c: setattr(c, "observed", deepcopy(c.observed)),
                       lambda c: setattr(c.frame, "scene", lambda: "battle")):
            c = fixture()
            refresh(c)
            change(c)
            c.read_observation(entry="Screen.ReadPreparation")
            self.assertEqual(c.frame.history, [("native", "preparation")])
        c = fixture()
        c.receipt["clicked"] = False
        refresh(c)
        self.assertIsNone(c._grid_ticket)
        c = fixture()
        refresh(c)
        c.read_observation()
        c.read_observation(entry="Screen.ReadPreparation")
        self.assertEqual([i[0] for i in c.frame.history], ["native", "native"])

    def test_hud_disagreement_modal_and_sync_notice_force_full_read(self):
        for modal in ("Shop.DismissibleDetails", "Shop.ConfirmLevelText", "Recovery.Notice"):
            c = fixture()
            refresh(c)
            c.frame.hit = {"Rest.Text", "Shop.Expanded", modal}.__contains__
            c.read_observation(entry="Screen.ReadPreparation")
            self.assertEqual(c.frame.history[0][0], "native")
        for rnd, funds in ((4, 8), (5, 7), (5, None)):
            c = fixture()
            refresh(c)
            self.integer.side_effect = [rnd, funds]
            c.read_observation(entry="Screen.ReadPreparation")
            self.assertEqual(c.frame.history[0][0], "native")

    def test_grid_identity_or_layer_disagreement_falls_back_on_same_frame(self):
        for change in (dict(bondId="other"), dict(layers=None), dict(layerReadFailed=True)):
            c = fixture()
            refresh(c)
            c.frame.new_bonds[0].update(change)
            state = c.read_observation(entry="Screen.ReadPreparation")
            self.assertEqual([x[0] for x in c.frame.history], ["crops", "native"])
            self.assertEqual(state["self"]["bonds"], c.frame.native_bonds)
            self.assertEqual(len(c.reads), 1)
        c = fixture()
        refresh(c)
        c.frame.node.return_value.all_results[1].box[0] += 8
        c.read_observation(entry="Screen.ReadPreparation")
        self.assertEqual(c.frame.history[0][0], "native")

    def test_stop_or_read_error_never_retries(self):
        c = fixture()
        refresh(c)
        c.guard.check.side_effect = RuntimeError("stop")
        with self.assertRaisesRegex(RuntimeError, "stop"):
            c.read_observation(entry="Screen.ReadPreparation")
        self.assertFalse(c.reads)
        c = fixture()
        refresh(c)
        c.frame.node.side_effect = RuntimeError("lost frame")
        with self.assertRaisesRegex(RuntimeError, "lost frame"):
            c.read_observation(entry="Screen.ReadPreparation")
        self.assertNotIn("read_bonds", vars(c.reader))
        self.assertEqual(len(c.reads), 1)


def replay(directory):
    """Count candidate savings, not measured speedups. Does not load a controller."""
    folder = Path(directory) / "live/alpha-ark"
    logs = folder / "maa"
    frames = []
    joint = set()
    dropped = []
    for path in [*sorted(logs.glob("maafw.bak.*.log.gz")), logs / "maafw.log"]:
        with (gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")) as stream:
            for line in stream:
                if b"TaskBase::run_recognition]" in line:
                    tid = re.search(rb"\[Tx(\d+)\]", line)[1]
                    if b"[cur_node_=Battle.Wave] [data.name=Battle.JointDefense] | enter" in line:
                        joint.add(tid)
                    elif tid in joint and b"| leave," in line:
                        joint.remove(tid)
                        dropped.append(int(re.search(rb"leave, (\d+)ms", line)[1]))
                if b"Screen.Bond" not in line or b"all_results_=" not in line:
                    continue
                if b"Screen.BondNameRow " in line:
                    stamp = datetime.strptime(line[1:24].decode(), "%Y-%m-%d %H:%M:%S.%f").timestamp()
                    frames.append(dict(t=stamp, ms=int(re.search(rb"cost=(\d+)ms", line)[1]), rings=[], labels=[]))
                elif frames and (b"Screen.BondRing " in line or b"Screen.BondName " in line):
                    rows = json.loads(re.search(rb"all_results_=(\[.*?\])\] \[filtered_results_", line)[1])
                    if b"Screen.BondRing " in line:
                        if not frames[-1]["rings"]:
                            frames[-1]["rings"] = [(r["box"], r["score"]) for r in rows]
                    elif len(rows) == 1:
                        frames[-1]["labels"].append((rows[0]["box"][0], rows[0]["text"]))
    layout = pipeline("BOND")
    offset = layout["Screen.BondName"]["roi_offset"][0]
    events = [json.loads(line) for line in (folder / "game00/decisions.jsonl").read_text(encoding="utf-8").splitlines()]
    eligible, matches = [], []
    for e, nxt in zip(events, events[1:]):
        if (e.get("command") or {}).get("name") != "refresh" or not (e.get("result") or {}).get("clicked"):
            continue
        old = next((f for f in reversed(frames) if f["t"] < e["t"]), None)
        new = next((f for f in frames if e["t"] < f["t"] < nxt["t"]), None)
        if not old or not new:
            continue
        eligible.append(new["ms"])
        boxes = perf._grid(new["rings"], layout["Screen.BondRing"]["attach"], len(old["labels"]))
        if (boxes and old["labels"] == new["labels"] and all(name for _, name in new["labels"])
                and [box[0] + offset for box in boxes] == [x for x, _ in new["labels"]]):
            matches.append(new["ms"])
    return dict(refreshWindows=len(eligible), matchingGeometryAndNames=len(matches),
                matchedRowOcrMs=sum(matches), soloJointChecks=len(dropped), soloJointElapsedMs=sum(dropped))


def joint_frames():
    """Time only the native exit recognizers, using an in-memory controller."""
    if Path(sys.executable).resolve().parent != KIT / "runtime":
        raise SystemExit("Run --joint-frames with ArkHarness portable Python")
    sys.path.insert(0, str(KIT))
    os.environ.update(PATH=str(KIT / "runtime") + os.pathsep + os.environ["PATH"],
                      OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1",
                      OMP_WAIT_POLICY="PASSIVE", KMP_BLOCKTIME="0")
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    import numpy as np
    from PIL import Image
    from maa.custom_recognition import CustomRecognition
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen import flow
    from harness.screen.native import OfflineController, recognition_data
    from harness.screen.session import run

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT / "resource").wait().succeeded
    plan = perf._joint_plan(pipeline("BATTLE"), pipeline("SCENE"))
    assert perf.install({"mode": "joint", "device": "adb"}, KIT)
    navigation = flow.NavigationRecognition({}, "wait-battle", None, None)
    ctl = OfflineController(np.zeros((720, 1280, 3), dtype=np.uint8))
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, ctl)

    class Inspect(CustomRecognition):
        def analyze(self, context, argv):
            assert context.override_pipeline(plan)
            if self.screen:
                for gate in (perf.TEAM_PROBE, perf.WAVE_PROBE):
                    navigation._desktop_joint_poll = (gate, perf.monotonic())
                    result = context.run_recognition(gate + "Exit", argv.image)
                    assert next(recognition_data(result))["snapshot"]["screen"] == self.screen
                self.measurement = self.screen
            else:
                navigation._desktop_joint_poll = (None, 0)
                times = {}
                for turn in range(13):
                    for key in ("Scene.BattleExit", self.gate + "Exit"):
                        wall, cpu = time.perf_counter(), time.process_time()
                        assert not context.run_recognition(key, argv.image).hit
                        if turn:
                            values = times.setdefault(key, [0, 0])
                            values[0] += time.perf_counter() - wall
                            values[1] += time.process_time() - cpu
                self.measurement = {key: dict(wallMs=round(w * 1000 / 12, 2), cpuMs=round(c * 1000 / 12, 2))
                                    for key, (w, c) in times.items()}
            return self.AnalyzeResult((0, 0, 1, 1), {})

    probe = Inspect()
    assert resource.register_custom_recognition("ArkReadScreen", probe)
    assert resource.register_custom_recognition("ArkNavigation", navigation)
    for name, gate, rnd, expected in (("r4mid", perf.TEAM_PROBE, 5, None), ("4start", perf.WAVE_PROBE, 3, None),
                                      ("pick", None, 2, "equipmentSelection"), ("9check", None, 8, "tacticSelection")):
        with Image.open(ROOT / f".runtime/trial10/joint034-{name}.png") as im:
            rgb = im.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR)
            ctl.image = np.asarray(rgb)[:, :, ::-1].copy()
        probe.gate, probe.measurement, probe.screen = gate, None, expected
        navigation.started_round = rnd
        run(tasker, "ReadScreen")
        assert probe.measurement is not None, name
        print(name, probe.measurement)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--replay":
        print(json.dumps(replay(sys.argv[2])))
    elif sys.argv[1:] == ["--joint-frames"]:
        joint_frames()
    else:
        unittest.main()
