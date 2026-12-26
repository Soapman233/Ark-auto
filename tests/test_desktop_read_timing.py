"""Offline tests only. --frames drives native Maa against an archived, scripted panel."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = BUNDLE / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(BUNDLE/"tools"), str(KIT)]
import desktop_read_timing as timing

MODE, STAGE, TILE = "mode_multi_funny", "act3autochess_m01", (12, 5)
READ, PICK = "BoardRead.ReadDetails", "BoardRead.Pick"


def session():
    req = dict(mode="joint", modeId=MODE, device="adb", token="127.0.0.1:16384")
    return NS(req=req, guard=NS(pc=False, check=Mock()), a=NS(multi=True),
              state=NS(mode_id=MODE, stage_id=STAGE, round=10), report=NS(doc={}))


def recognition():
    return NS(hud=(10, 11, 1), deploy_cap=8, allow_missing=False, field="normal", tile=TILE,
              points={TILE: (636, 231)}, facings={TILE: None}, stage=STAGE,
              board=dict(stageId=STAGE), summons=set(), uncertain_tiles=set())


class TimingTests(unittest.TestCase):
    def test_wait_for_match_start(self):
        live = session()
        live.req.pop("modeId")
        live.req["start"] = "jointBriefing"
        self.assertTrue(timing._scope(live, registering=True))
        self.assertFalse(timing._eligible(live, NS(pending_facing=None), recognition()))
        live.req["modeId"] = MODE
        self.assertTrue(timing._eligible(live, NS(pending_facing=None), recognition()))
        for key, value in [("mode", "solo"), ("device", "pc"), ("token", "other"), ("modeId", "other")]:
            with patch.dict(live.req, {key: value}):
                self.assertFalse(timing._scope(live, registering=True))

    def test_no_uncertain_or_recovery_tiles(self):
        live = session()
        s = NS(pending_facing=None)
        for change in (dict(allow_missing=True), dict(tile=None), dict(field="bossLeft"),
                       dict(summons={TILE}), dict(uncertain_tiles={TILE}), dict(hud=None),
                       dict(deploy_cap=None), dict(hud=(9, 11, 1)), dict(hud=(10, None, 1)),
                       dict(stage="act3autochess_m02"), dict(points={}), dict(facings={})):
            rec = recognition()
            vars(rec).update(change)
            self.assertFalse(timing._eligible(live, s, rec), change)
        live._facing_issues = {TILE: {}}
        self.assertFalse(timing._eligible(live, s, recognition()))
        live._facing_issues = {}
        s.pending_facing = ("prior", "right")
        self.assertFalse(timing._eligible(live, s, recognition()))

    def test_only_successful_frame_counts(self):
        original, guard = Mock(), Mock()
        timer = timing._TimedRecognition(original, guard)
        good = NS(detail={"candidateIds": ["id"]})
        original.analyze.side_effect = [(636, 231, 1, 1), None, good, NS(detail={"kind": "token"})]
        with patch.object(timing, "sleep") as sleep, patch.object(
                timing, "perf_counter", side_effect=[0., 1., 4., 4.06, 10., 10.13]):
            timer.analyze(None, NS(node_name=PICK))
            self.assertIsNone(timer.analyze(None, NS(node_name=READ)))
            sleep.assert_not_called()
            self.assertIs(timer.analyze(None, NS(node_name=READ)), good)
            self.assertAlmostEqual(sleep.call_args.args[0], .14)
            timer.analyze(None, NS(node_name=READ))
            self.assertEqual(sleep.call_args.args, (.2,))

    def test_no_retry_on_errors(self):
        class Nested:
            def __init__(self, context, session):
                self.context, self.screen_recognizers = context, session

        live, rec = session(), recognition()
        stats = dict(enabled=True, attempts=0)
        s = NS(pending_facing=None, _recognizers={"ArkBoardRead": NS(active=rec)},
               _desktop_read_timing=(live, stats))
        tasks = Nested(Mock(), s)
        original = Mock(side_effect=RuntimeError("action failed"))
        original._desktop_read_timing = False
        board = NS(BoardReadRecognition=NS, run_task=original)
        timing._wrap(board, Nested)
        with patch.object(timing, "_native", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "action failed"):
                board.run_task(tasks, "BoardRead.Inspect")
        self.assertIs(s._recognizers["ArkBoardRead"].active, rec)
        self.assertFalse(stats["enabled"])
        original.assert_called_once()

    def test_stop_during_recognition(self):
        guard = Mock()
        guard.check.side_effect = RuntimeError("stop")
        original = Mock()
        timer = timing._TimedRecognition(original, guard)
        self.assertIsNone(timer.analyze(None, NS(node_name=PICK)))
        self.assertIsNone(timer.analyze(None, NS(node_name=PICK)))
        self.assertEqual(str(timer.error), "stop")
        original.analyze.assert_called_once()


def replay(directory):
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],
                      OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
    os.chdir(KIT)
    sys.argv = sys.argv[:1]
    import numpy as np
    from PIL import Image
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker
    from harness.screen import board_read
    from harness.screen.device.hud import read_json
    from harness.screen.native import OfflineController, completed_data
    from harness.screen.read import CATALOG, Reader, read_screen
    from harness.screen.session import SessionRecognizers, task_recognition, run_sequence
    from desktop_worker import DesktopLive
    from desktop_facing import FacingGuard
    from ladder_performance import install_field_budget
    import desktop_board_evidence
    import desktop_rank
    import desktop_terrain

    def image(path):
        with Image.open(path) as src:
            assert src.width * 9 == src.height * 16
            return np.asarray(src.convert("RGB").resize((1280, 720), Image.Resampling.BILINEAR))[:, :, ::-1].copy()

    archive = ROOT/"runs/desktop/joint034-live-01-f"
    req = json.loads((archive/"request.json").read_text("utf-8-sig"))
    terminal = next(row for row in map(json.loads, (archive/"live/alpha-ark/game00/decisions.jsonl")
                    .read_text("utf-8").splitlines()) if row["decision"] == "stop")
    assert terminal["screen"] == "operatorDetails"
    panel = image(archive/"live/alpha-ark"/terminal["screenshot"])
    before, after, wrong = [image(ROOT/".runtime/trial10"/f"joint034-{name}.png")
                            for name in ("r9late", "clear", "game5")]

    class Recorder(OfflineController):
        def click(self, x, y, *args):
            self.taps.append((x, y, perf_counter()))
            self.image = after if (x, y) == (1030, 70) else self.panel
            return True

        def touch_down(self, contact, x, y, *args):
            return self.click(x, y)

        def touch_up(self, *args):
            return True

    class Measured(board_read.BoardReadRecognition):
        def analyze(self, context, argv):
            start = perf_counter()
            result = super().analyze(context, argv)
            if argv.node_name == READ and result is not None:
                self.read_times = start, perf_counter()
            return result

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    install_field_budget(2)
    desktop_terrain.install()
    desktop_rank.install()
    resource = Resource()
    assert resource.use_cpu() and resource.post_bundle(KIT/"resource").wait().succeeded
    ctl = Recorder(before)
    ctl.taps = []
    assert ctl.set_screenshot_use_raw_size(True) and ctl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(resource, ctl)
    callbacks = tasker.screen_recognizers = SessionRecognizers(resource)
    reader = Reader(CATALOG, read_json(KIT/"calib/slots.json"))
    state = read_screen(tasker, reader)
    assert state["match"]["round"] == req["round"] == 10 and state["match"]["stageId"] == STAGE
    assert state["config"]["modeId"] == req["modeId"] == MODE
    reader.stage_hint, reader.mode_id_hint = STAGE, MODE
    board = read_json(KIT/"calib/board.m01.json")
    board["views"]["normal"]["groundCenters"] = read_json(KIT/"calib/board.json")["views"]["normal"]["groundCenters"]
    points = board_read.board_points(board, board_read.deployment_tiles(reader.stages[STAGE], "normal"))
    rec = Measured(reader, STAGE, points, deploy_cap=state["self"]["deployCap"])
    rec.board = board

    class Offline:
        def _connect(self):
            self.tasker = tasker
            self.reader = reader

        def refresh_holdings(self, s, board, **kwargs):
            self.track.board["12,5"].dir = rec.facings[TILE]
            return dict(applied=True, boardSource="screen", reads=dict(board=True))

    class Worker(DesktopLive, FacingGuard, Offline):
        pass

    worker = Worker()
    vars(worker).update(vars(session()))
    worker.a.use_mumu = True
    worker.report.write = Mock()
    worker.req = dict(req, boardEvidence=True, session=directory.name)
    worker.guard = NS(event=Event(), pc=False, token=req["token"], check=Mock(),
                      markers=(directory/"STOP", directory.parent/"STOP-MUMU"))
    vars(worker.state).update(game=0, band_id=req["commander"], holdings_round=10)
    worker.track = NS(board={"12,5": NS(id="chess_char_1_10_b", uid="fixture", kind="chess", dir="RIGHT")})
    evidence = desktop_board_evidence.install(worker.req, directory, worker.guard)
    try:
        worker._connect()
        if "shopWarm" in worker.report.doc:
            assert worker.report.doc["shopWarm"]
            if "nativeTextWarm" in worker.report.doc:
                assert worker.report.doc["nativeTextWarm"] and "bondText" not in worker.report.doc
                assert not hasattr(tasker,"desktop_text")
                assert not getattr(worker.reader.read_bonds,"_desktop_text",False)
            else:
                assert worker.report.doc["bondText"] is tasker.desktop_text.stats
                assert worker.reader.read_bonds._desktop_text
    except BaseException:
        evidence.close()
        raise
    stats = worker.report.doc["readTiming"]
    assert worker.report.doc["scanBudget"] and stats["enabled"]
    assert timing._native(resource)

    def inspect(nested):
        assert timing._native(nested.context)
        try:
            job = board_read.require_terminal(nested, "BoardRead.Inspect", READ)
            assert job.names == ["BoardRead.Inspect", PICK, READ]
            identities.append(completed_data(job.nodes, job.last))
        finally:
            assert timing._native(nested.context) and callbacks._recognizers["ArkBoardRead"].active is rec

    def sample(enabled, selected=panel):
        ctl.taps, ctl.panel, ctl.image = [], selected, before
        rec.read_times = None
        with nullcontext() if enabled else patch.object(callbacks, "_desktop_read_timing", None):
            start = perf_counter()
            run_sequence(tasker, [inspect], name="BoardRead.InspectCandidates")
            end = perf_counter()
        assert [(x, y) for x, y, _ in ctl.taps] == [points[TILE], (1030, 70)]
        assert ctl.image is after and timing._native(resource)
        opened, closed = [t for _, _, t in ctl.taps]
        read_start, read_end = rec.read_times
        assert read_start - opened >= .345 and end - closed >= .345
        assert closed - read_start >= .195 and closed >= read_end
        if not enabled:
            assert closed - read_end >= .195
        return dict(totalMs=round((end-start)*1000, 2), recognitionMs=round((read_end-read_start)*1000, 2),
                    afterRecognitionMs=round((closed-read_end)*1000, 2),
                    clickIntervalMs=round((closed-opened)*1000, 2), postCloseMs=round((end-closed)*1000, 2))

    identities, stock, timed = [], [], []
    try:
        with task_recognition(tasker, "ArkBoardRead", rec):
            board_read.require_terminal(tasker, "BoardRead.Scan", "BoardRead.Anchor")
            assert not ctl.taps and rec.hud == (10, 11, 1) and TILE in rec.facings
            rec.tile = TILE
            for pair in range(4):
                for enabled in ((False, True) if pair % 2 == 0 else (True, False)):
                    (timed if enabled else stock).append(sample(enabled))
            assert stats["completed"] == stats["attempts"] == len(timed)
            # Exercise the facing guard separately with a scripted prior ledger direction.
            review = worker.refresh_holdings(state, board)["facingReview"]
            assert review["pending"] and worker.facing_pending
            skipped = sample(True)
            assert skipped["afterRecognitionMs"] >= 195 and stats["skipped"] == 1
            worker._facing_issues = {}
            try:
                sample(True, wrong)
            except RuntimeError as error:
                assert "did not reach BoardRead.ReadDetails" in str(error), str(error)
            else:
                raise AssertionError("A different round must not cause the panel-close click")
            assert [(x, y) for x, y, _ in ctl.taps] == [points[TILE]]
            assert not stats["enabled"] and stats["attempts"] == stats["completed"] + 1
    finally:
        recorded = evidence.close()
    assert len(identities) == 9 and all(item == identities[0] for item in identities)
    assert identities[0]["id"] == "chess_char_1_10_b" and identities[0]["name"] == "摆渡人"
    assert recorded["enabled"] and not recorded["dropped"] and not recorded["errors"]
    events = [json.loads(line) for line in (directory/recorded["path"]).read_text("utf-8").splitlines()]
    assert sum(row["kind"] == "read" and row["id"] == identities[0]["id"] for row in events) == len(identities)
    def med(rows, key="totalMs"):
        return round(median(row[key] for row in rows), 2)
    assert med(timed, "afterRecognitionMs") < med(stock, "afterRecognitionMs")
    print(json.dumps(dict(offline=True, deviceInputs=0, archive=archive.name, scriptedTransitions=True,
                          distinctPanels=1, round=10, tile=TILE, identity=identities[0], taps=[points[TILE], [1030,70]],
                          original=stock, optimized=timed, originalMedianMs=med(stock), optimizedMedianMs=med(timed),
                          facingConflict=skipped, mismatchedRoundTaps=[points[TILE]], stats=stats,
                          evidenceReads=len(identities), evidenceErrors=recorded["errors"]), ensure_ascii=False))


if __name__ == "__main__":
    if "--frames" in sys.argv:
        with TemporaryDirectory() as temp:
            path = Path(temp).resolve()/"trial"
            path.mkdir()
            replay(path)
    else:
        unittest.main()
