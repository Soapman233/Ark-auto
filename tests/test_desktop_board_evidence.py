"""Offline-only checks for opt-in native board evidence (add --frames for Maa)."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter_ns
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = BUNDLE / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(BUNDLE / "tools"), str(KIT)]
import desktop_board_evidence as evidence
import numpy as np
from PIL import Image

MODE, STAGE = "mode_multi_funny", "act3autochess_m01"
TILE, POINT = (12, 5), (636, 231)
CHESS = "chess_char_1_10_b"


def request(directory):
    req = dict(session=directory.name, token="private-token", mode="joint", device="adb", modeId=MODE,
               stageId=STAGE, round=10, boardEvidence=True)
    guard = NS(token=req["token"], pc=False, event=Event(), markers=(directory/"STOP", directory.parent/"STOP-MUMU"))
    return req, guard


def records(folder):
    return list(map(json.loads, (folder/"manifest.jsonl").read_text("utf-8").splitlines()))


class CollectorTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()/"session"
        self.directory.mkdir()
        self.folder = self.directory/"board-evidence"
        self.req, self.guard = request(self.directory)

        class Native:
            def analyze(self, context, argv):
                if isinstance(context, BaseException):
                    raise context
                return context

        mod = NS(BoardReadRecognition=Native, deployment_tiles=lambda stage, field: stage["legal"],
                 tile_point=lambda board, r, c, view_name: board["points"][r, c])
        modules = {"harness.screen": NS(board_read=mod), "harness.core.modes": NS(MULTI_MODES={MODE})}
        self.enterContext(patch.dict(sys.modules, modules))
        self.old = Native.analyze
        self.rec = rec = Native()
        rec.stage, rec.field = STAGE, "normal"
        rec.hud, rec.deploy_cap, rec.tile = (10, 11, 1), 8, TILE
        rec.points = {TILE: POINT}
        rec.board = dict(stageId=STAGE, points=dict(rec.points))
        rec.facings, rec.saved_facings = {TILE: "UP"}, {TILE: "RIGHT"}
        rec.field_pieces, rec.summons, rec.uncertain_tiles = {}, set(), set()
        rec.reader = NS(mode_id_hint=MODE, stage_hint=STAGE, mode_records={MODE: {"stages": [STAGE]}},
                        stages={STAGE: {"legal": {TILE}}}, field_frame=None,
                        shop_names={"name": [("chess", CHESS, {})]})
        self.frame = np.full((720, 1280, 3), 239, dtype=np.uint8)
        self.frame[123:251, 600:672] = [11, 22, 33]
        self.panel = NS(detail=dict(id=CHESS, candidateIds=[CHESS], name="name", text="sensitive text"))
        self.field, self.pick = (0, 0, 1, 1), (*POINT, 1, 1)

    def start(self):
        cap = evidence.install(self.req, self.directory, self.guard)
        self.addCleanup(cap.close)
        return cap

    def event(self, kind, result, task=7):
        node = {"field": "BoardRead.Anchor", "read": "BoardRead.ReadDetails", "pick": "BoardRead.Pick"}[kind]
        argv = NS(node_name=node, custom_recognition_name="ArkBoardRead", task_detail=NS(task_id=task),
                  custom_recognition_param=json.dumps(dict(kind=kind) if kind == "field" else kind), image=self.frame)
        self.assertIs(self.rec.analyze(result, argv), result)

    def test_session_opt_in_and_stop(self):
        for change in (dict(boardEvidence=1), dict(boardEvidence=False), dict(mode="training"),
                       dict(mode="solo"), dict(token="changed"), dict(device="pc"), dict(session="other")):
            self.assertFalse(evidence.install(dict(self.req, **change), self.directory, self.guard).close()["enabled"])
        self.guard.markers[0].touch()
        self.assertFalse(self.start().close()["enabled"])
        self.assertIs(type(self.rec).analyze, self.old)
        self.assertFalse(self.folder.exists())

    def test_no_bypass_on_existing_folder(self):
        self.folder.mkdir()
        self.assertFalse(self.start().close()["enabled"])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_tiles_and_panel_are_linked_and_private(self):
        cap = self.start()
        self.assertFalse(self.start().close()["enabled"])
        self.event("field", self.field)
        self.event("pick", self.pick)
        self.event("read", self.panel)
        self.event("field", self.field)
        self.frame.fill(99)  # Maa may immediately reuse its complete input buffer.
        stats = cap.close()
        self.assertIs(type(self.rec).analyze, self.old)
        self.assertEqual(stats, cap.close())
        self.assertEqual((stats["tiles"], stats["errors"], stats["dropped"]), (4, 0, 0))
        self.assertEqual(stats["bytes"], sum(f.stat().st_size for f in self.folder.iterdir()))
        rows = records(self.folder)
        self.assertEqual([r["kind"] for r in rows], ["field", "pick", "read", "field"])
        self.assertEqual(rows[2]["id"], CHESS)
        self.assertEqual(rows[2]["pick"], rows[1]["seq"])
        self.assertEqual(rows[3]["afterRead"], rows[2]["seq"])
        self.assertEqual((rows[0]["savedFacing"], rows[0]["facing"]), ("RIGHT", "UP"))
        for secret in ("private-token", "sensitive text", "name", "session"):
            self.assertNotIn(secret, json.dumps(rows))
        for row in rows:
            path = self.folder/row["file"]
            self.assertEqual(row["sha256"], sha256(path.read_bytes()).hexdigest())
            with Image.open(path) as img:
                self.assertEqual(img.size, (72, 128))
                self.assertTrue(np.all(np.asarray(img) == [33, 22, 11]))

    def test_invalid_scope_calibration_shape_or_ocr(self):
        cap = self.start()
        r = self.rec
        for change in (dict(field="bossRight"), dict(stage="wrong"), dict(deploy_cap=None), dict(hud=(9,11,1)),
                       dict(points={TILE: (640, 222)}), dict(summons={TILE}), dict(uncertain_tiles={TILE})):
            with patch.multiple(r, **change):
                self.event("field", self.field)
        with patch.object(r.reader, "mode_id_hint", "mode_single_17"):
            self.event("field", self.field)
        with patch.object(r.reader, "stages", {STAGE: dict(legal=set())}):
            self.event("field", self.field)
        for pt in ((115, 220), (521, 505), (672, 108), (1090, 331)):
            with patch.object(r, "points", {TILE: pt}), patch.dict(r.board, points={TILE: pt}):
                self.event("field", self.field)
        for frame in (self.frame[:719], self.frame.astype(np.uint16)):
            with patch.object(self, "frame", frame):
                self.event("field", self.field)
        self.event("field", None)
        self.event("pick", (600, 231, 1, 1))
        self.event("read", self.panel)
        self.assertEqual(cap.close()["tiles"], 0)

    def test_session_bound_and_unpaired_details_ignored(self):
        cap = self.start()
        self.event("pick", self.pick)
        self.event("read", self.panel)
        self.event("field", self.field)
        self.event("pick", self.pick)
        self.event("read", self.panel, task=8)
        self.event("pick", self.pick)
        self.event("read", NS(detail=dict(self.panel.detail, candidateIds=[CHESS, "other"])))
        self.event("pick", self.pick)
        with patch.object(self.rec, "hud", (10, 12, 1)):
            self.event("read", self.panel)
        with patch.object(self.rec, "reader", NS(**vars(self.rec.reader))):
            self.event("field", self.field)
        with patch.dict(self.req, token="changed"):
            self.event("field", self.field)
        self.assertEqual(cap.close()["tiles"], 4)
        self.assertEqual([r["kind"] for r in records(self.folder)], ["field", "pick", "pick", "pick"])

    def test_waiting_for_briefing_no_output_after_stop(self):
        self.req.pop("modeId")
        self.req["start"] = "jointBriefing"
        cap = self.start()
        self.event("field", self.field)
        self.req["modeId"] = MODE
        self.guard.event.set()
        self.event("field", self.field)
        self.assertEqual(cap.close()["tiles"], 0)

    def test_errors_are_isolated_and_hooks_restored(self):
        cap = self.start()
        with self.assertRaisesRegex(ValueError, "native"):
            self.event("field", ValueError("native"))
        with patch.object(cap, "_observe", side_effect=ValueError("private")):
            self.event("field", self.field)
        self.assertEqual(cap.close()["errors"], 1)
        self.assertIs(type(self.rec).analyze, self.old)

    def test_writer_failure_never_changes_native_result(self):
        cap = self.start()
        with patch.object(Image, "fromarray", side_effect=OSError("full disk")):
            self.event("field", self.field)
            stats = cap.close()
        self.assertEqual((stats["errors"], stats["tiles"], stats["dropped"]), (1, 0, 1))
        self.assertFalse(stats["pending"])

    def test_byte_and_tile_limits(self):
        with patch.object(evidence, "MAX_TILES", 3), patch.object(evidence, "MAX_BYTES", 1):
            cap = self.start()
            for _ in range(10):
                self.event("field", self.field)
            stats = cap.close()
        self.assertEqual((stats["bytes"], stats["tiles"]), (0, 0))
        self.assertTrue(stats["limited"])
        self.assertLessEqual(cap.seq, 3)
        self.assertEqual(records(self.folder), [])

    def test_backpressure_drops_instead_of_blocking_recognition(self):
        entered, resume = Event(), Event()
        encode = Image.fromarray
        def slow(*args):
            entered.set()
            if not resume.wait(2):
                raise TimeoutError()
            return encode(*args)
        with patch.object(Image, "fromarray", side_effect=slow):
            cap = self.start()
            try:
                self.event("field", self.field)
                self.assertTrue(entered.wait(2))
                for _ in range(evidence.QUEUE_SIZE + 5):
                    self.event("field", self.field)
                self.assertEqual(cap.queue.qsize(), evidence.QUEUE_SIZE)
                self.assertEqual(cap.dropped, 5)
            finally:
                resume.set()
            stats = cap.close()
        self.assertEqual((stats["tiles"], stats["dropped"], stats["errors"]), (evidence.QUEUE_SIZE+1, 5, 0))


def replay():
    """Use three separate R10 archival captures. No live sequence is inferred."""
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"], OMP_NUM_THREADS="2",
                      MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
    os.chdir(KIT)
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen import board_read
    from harness.screen.device.hud import read_json
    from harness.screen.deploy import read_board, deployment_tiles
    from harness.screen.native import OfflineController
    from harness.screen.read import CATALOG, Reader, read_screen
    from harness.screen.session import SessionRecognizers, task_recognition, run_sequence
    import desktop_terrain
    import desktop_funds
    import desktop_rank
    import desktop_read_timing
    import desktop_facing

    def image(path):
        with Image.open(path) as src:
            assert src.width*9 == src.height*16
            return np.asarray(src.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR))[:, :, ::-1].copy()

    base = ROOT/"runs/desktop/joint034-live-01-f"
    archived = json.loads((base/"request.json").read_text("utf-8-sig"))
    log = base/"live/alpha-ark"
    terminal = json.loads((log/"game00/decisions.jsonl").read_text("utf-8").splitlines()[-1])
    assert terminal["screen"] == "operatorDetails"
    initial = image(ROOT/".runtime/trial10/joint034-r9late.png")
    panel = image(log/terminal["screenshot"])
    after = image(ROOT/".runtime/trial10/joint034-clear.png")

    class Memory(OfflineController):
        def click(self, x, y, *args):
            self.taps.append((x, y))
            self.image = panel if (x,y) == POINT else after
            return True

        def touch_down(self, contact, x, y, *args):
            return self.click(x, y)

        def touch_up(self, *args):
            return True

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    desktop_terrain.install()
    desktop_funds.install()
    desktop_rank.install()
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    ctl = Memory(initial)
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, ctl)
    tasker.screen_recognizers = SessionRecognizers(resource)
    reader = Reader(CATALOG, read_json(KIT/"calib/slots.json"))
    hud = read_screen(tasker, reader)
    assert hud["match"]["stageId"] == STAGE and hud["match"]["round"] == archived["round"] == 10
    assert hud["config"]["modeId"] == archived["modeId"] == MODE
    reader.mode_id_hint, reader.stage_hint = MODE, STAGE
    board = read_board(KIT/"calib/board.m01.json")
    points = board_read.board_points(board, deployment_tiles(reader.stages[STAGE], "normal"))
    cap = reader.stages[STAGE]["options"]["characterLimit"]

    def cycle():
        ctl.image, ctl.taps = initial, []
        rec = board_read.BoardReadRecognition(reader, STAGE, points, deploy_cap=cap)
        rec.board = board
        ids = []
        def inspect(tasks):
            rec.tile = TILE
            job = board_read.require_terminal(tasks, "BoardRead.Inspect", "BoardRead.ReadDetails")
            ids.append(board_read.completed_data(job.nodes, job.last)["id"])
        with task_recognition(tasker, "ArkBoardRead", rec):
            board_read.require_terminal(tasker, "BoardRead.Anchor", "BoardRead.Anchor")
            run_sequence(tasker, [inspect], name="BoardRead.InspectCandidates")
            board_read.require_terminal(tasker, "BoardRead.Anchor", "BoardRead.Anchor")
        assert ctl.taps == [POINT, (1030, 70)] and ids == [CHESS]
        return dict(hud=rec.hud, taps=ctl.taps, ids=ids, facing=rec.facings[TILE], count=len(rec.facings))

    baseline = cycle()
    timings = []
    original = evidence._Recorder._observe
    def measure(self, rec, argv, result):
        start = perf_counter_ns()
        original(self, rec, argv, result)
        timings.append(dict(node=argv.node_name, ms=round((perf_counter_ns()-start)/1e6, 3)))

    with TemporaryDirectory() as tmp:
        directory = Path(tmp).resolve()/"offline"
        directory.mkdir()
        req, guard = request(directory)
        req["token"] = guard.token = archived["token"]
        guard.check = lambda: None
        live = NS(tasker=tasker, req=req, guard=guard, a=NS(multi=True), report=NS(doc={}),
                  state=NS(mode_id=MODE, stage_id=STAGE, round=10))
        assert desktop_read_timing.install(live)
        hook = evidence.install(req, directory, guard)
        try:
            with patch.object(evidence._Recorder, "_observe", measure):
                observed = cycle()
        finally:
            stats = hook.close()
        assert observed == baseline
        assert stats["enabled"] and not stats["pending"] and not stats["errors"] and not stats["dropped"]
        folder = directory/"board-evidence"
        rows = records(folder)
        assert len(rows) == stats["tiles"] == 2 + 2*observed["count"]
        assert stats["bytes"] == sum(f.stat().st_size for f in folder.iterdir())
        tile = [r for r in rows if r["tile"] == list(TILE)]
        assert [r["kind"] for r in tile] == ["field", "pick", "read", "field"]
        a, p, r, b = tile
        assert r["task"] == p["task"] and r["pick"] == p["seq"] and r["id"] == CHESS and b["afterRead"] == r["seq"]
        assert a["facing"] is b["facing"] is None and a["dir_confidence"] < .8 and b["dir_confidence"] < .8
        conflicts, _ = desktop_facing.review_cells({TILE: (CHESS, 1, "RIGHT")}, {TILE: (CHESS, 1, b["facing"])}, {}, 10)
        assert TILE in conflicts
        model = board_read.recognizer()
        for row in rows:
            path = folder/row["file"]
            assert row["sha256"] == sha256(path.read_bytes()).hexdigest()
            frame = panel if row["kind"] == "read" else after if row["scan"] == 2 else initial
            x, y = row["point"]
            with Image.open(path) as crop:
                assert crop.size == (72, 128)
                assert np.array_equal(np.asarray(crop), frame[y-108:y+20, x-36:x+36, ::-1])
                assert np.array_equal(np.asarray(crop.resize((54, 96), Image.Resampling.BILINEAR)),
                                      model._crop(frame[:, :, ::-1], x, y))
    doc = dict(offline=True, deviceInputs=0, historicalSequence=False, frameCount=3, baseline=baseline,
               sameNativeResult=observed == baseline, stats=stats, modelInputPixelMatches=len(rows),
               timing=live.report.doc["readTiming"], captureCallbackSamples=timings, observations=tile,
               syntheticPriorDirectionBlocked=TILE in conflicts, publishedImages=0)
    out = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment044"))/"evidence"
    out.mkdir(parents=True, exist_ok=True)
    path = out/("source.json" if ROOT == BUNDLE else "bundle.json")
    path.write_text(json.dumps(doc, indent=2)+"\n", encoding="utf-8")
    print(path, stats, timings)


if __name__ == "__main__":
    frames = "--frames" in sys.argv
    if frames:
        sys.argv.remove("--frames")
    passed = unittest.main(exit=False).result.wasSuccessful()
    if not passed:
        raise SystemExit(1)
    if frames:
        replay()
