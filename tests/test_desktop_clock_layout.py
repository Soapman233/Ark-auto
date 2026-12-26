"""Joint timer and layout tests. --replay uses archived M06 data, never a device."""
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
from desktop_clock import PrepClock, score_short_layouts, start_layout_worker, timed_layout
from desktop_worker import DesktopLive, KIT


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.state = {"pieces": [dict(uid=i, key=f"1,{i}", dir="RIGHT") for i in range(1, 4)]}
        self.full = {"board": [dict(uid=i, to=[2, i], dir="LEFT") for i in range(1, 4)]}
        self.adapter = dict(source="alpha-ark", baseScore=5, score=10,
                            shortMoves=[[[1], 9.8], [[1, 2], 10.5]])

    @staticmethod
    def preflight(layout):
        assert [p["uid"] for p in layout["board"]] == [1, 2, 3]
        return sum(p["to"][0] == 2 for p in layout["board"])

    def select(self, left, boss=False):
        with patch("desktop_clock.time.perf_counter", return_value=0):
            return timed_layout(PrepClock(), self.state, self.full, self.adapter.copy(),
                                self.preflight, left, boss)

    def test_highest_quality_short_route_and_tight_budget(self):
        choice, info = self.select(45)
        self.assertEqual(info["selectedSteps"], 2)
        self.assertEqual(info["selectedScore"], 10.5)
        self.assertEqual(choice["board"][2], dict(uid=3, to=[1, 3], dir="RIGHT"))
        self.assertEqual(self.select(18)[1]["selectedSteps"], 1)
        self.adapter["shortMoves"][0][1] = 9.7
        self.assertIsNone(self.select(18)[0])  # below 95% of the predicted gain
        self.assertIsNone(self.select(15.9)[0])

    def test_unknown_facing_and_failed_preflight_keep_full_formation(self):
        self.state["pieces"][2]["dir"] = None
        self.assertIs(self.select(45)[0], self.full)
        self.state["pieces"][2]["dir"] = "RIGHT"
        self.preflight = Mock(side_effect=[3, ValueError("tile"), ValueError("capacity")])
        self.assertIs(self.select(45)[0], self.full)
        self.preflight = Mock(side_effect=ValueError("initial board"))
        with self.assertRaisesRegex(ValueError, "initial board"):
            self.select(45)

    def test_no_shortcut_for_boss_or_unverified_time(self):
        self.assertIs(self.select(60, boss=True)[0], self.full)
        self.assertIsNone(self.select(35, boss=True)[0])
        for invalid in (None, float("nan"), float("inf"), -1):
            self.assertIsNone(self.select(invalid)[0])

    def test_only_legal_whole_layouts_are_scored(self):
        model = Mock()
        model.online.plan_legal.side_effect = lambda _, plan: len({r[1] for r in plan}) != len(plan)
        model.rate.return_value = [2.0, 3.0, 4.0]
        state = dict(boss=False, pieces=[dict(uid=i, at=f"1,{i}", d="RIGHT") for i in range(1, 4)])
        result = dict(plan=[[1, "1,2", "RIGHT"], [2, "1,1", "RIGHT"], [3, "2,3", "LEFT"]], score=4)
        score_short_layouts(model, None, state, result)
        self.assertEqual(result["shortMoves"], [[(3,), 3.0], [(1, 2), 4.0]])
        self.assertEqual(len(model.rate.call_args.args[-1]), 3)
        for key in ("token", None):
            state["pieces"][0]["kind"] = key
            state["boss"] = not key
            score_short_layouts(model, None, state, result)
        self.assertEqual(model.rate.call_count, 1)


class _OfflineBase:
    def io_decide(self):
        self.command = dict(name="refresh")
        self.action, self.row = 1, dict(action="refresh")

    def start_prep_timer(self, rnd, entered_at, remaining=None):
        self.state._deadline = entered_at + (90 if remaining is None else remaining)


class _OfflineSession(DesktopLive, _OfflineBase):
    def __init__(self):
        self.clock, self.guard, self.track = PrepClock(), Mock(), Mock()
        self.gd = SimpleNamespace(boss_round=14, hidden_round=15, mode={"rounds": {"10": {"prepTime": 90}}})
        self.state = SimpleNamespace(round=10, clock_round=10, _deadline=None)
        self.model_state = {"self": {"canReady": True}}
        self.track.deployed_chess_count.return_value = 5
        self._shop_open = False
        self.facts = {}


class MissingTimeTests(unittest.TestCase):
    def test_unverified_attach_never_assumes_full_round(self):
        session = _OfflineSession()
        session._uncertain_attach_round = 10
        now = time.perf_counter()
        for remaining in (None, 999, float("nan")):
            session.start_prep_timer(10, now, remaining)
            session.io_decide()
            self.assertEqual(session.command["name"], "ready")
            self.assertTrue(session.row["clockUnverified"])
        session.start_prep_timer(10, now, 60)
        session.io_decide()
        self.assertEqual(session.command["name"], "refresh")
        session.state.clock_round = 9
        session.io_decide()
        self.assertEqual(session.command["name"], "ready")

    def test_require_deployment_and_ready_button(self):
        for count, can in [(0, True), (4, False)]:
            session = _OfflineSession()
            session.track.deployed_chess_count.return_value = count
            session.model_state["self"]["canReady"] = can
            session.io_decide()
            self.assertEqual(session.command["name"], "refresh")


def _project_ms(archive, original, reduced):
    """Match exact historical drags, retain overhead and charge the original first-step premium."""
    steps = archive["actions"]
    assert len(original) == len(steps)
    for plan, receipt in zip(original, steps):
        data = receipt["receipt"]
        tile = (data["row"], data["col"])
        source = tile if receipt["op"] == "bench" else (
            (data["fromRow"], data["fromCol"]) if receipt["op"] == "move" else None)
        target = None if receipt["op"] == "bench" else tile
        assert (plan.uid, plan.source, plan.target, plan.direction) == (
            receipt["uid"], source, target, data.get("facing"))
    remaining = iter(zip(original, steps))
    retained = [next(r["ms"] for s, r in remaining if s == step) for step in reduced]
    overhead = archive["totalMs"] - sum(r["ms"] for r in steps)
    return overhead + sum(retained) + max(0, steps[0]["ms"] - retained[0])


def replay():
    """Recreate the four end decisions, then replan without executing any mouse action."""
    logs = ROOT / ".runtime/ark-full/ArkHarness/logs/live/alpha-ark"
    os.chdir(KIT)
    os.environ["PATH"] = str(KIT / "runtime") + os.pathsep + os.environ["PATH"]
    sys.path.insert(0, str(KIT))
    sys.argv = sys.argv[:1]
    from harness.adapters.alpha import SOURCE
    from harness.catalog import NEWSIM_CATALOG, NEWSIM_VERSION, load
    from harness.config import settings
    from harness.core.track import Piece, Track
    from harness.decision import checkpoint_backend
    from harness.planning.layout import build_layout_state, calibrated_layout_tiles, plan_layout
    from harness.screen.deploy import read_board
    from harness.sidecar import Sidecar

    backend = checkpoint_backend(KIT / "models/alpha-ark/econ-v0.3.0")
    gd = load(NEWSIM_CATALOG).for_mode("mode_multi_abyss")
    board = read_board(KIT / "calib/board.m06.json")
    tiles = calibrated_layout_tiles(board)
    engine = settings("paths").newsim_engine
    sc = Sidecar(str(engine), version=NEWSIM_VERSION, **backend.engine_options)
    reports = []
    try:
        backend.worker = start_layout_worker(engine, SOURCE, backend.policy.checkpoint.parent)
        for path in sorted(logs.glob("game0[0-5]/decisions.jsonl")):
            clock = PrepClock()
            for line in path.read_text(encoding="utf8").splitlines():
                row = json.loads(line)
                if row.get("decision") != "prep" or row["command"]["name"] != "end":
                    continue
                st = row["state"]
                if st["config"]["modeId"] != "mode_multi_abyss" or st["match"]["stageId"] != board["stageId"]:
                    continue
                old = row["result"]
                track = Track(gd)
                for p in st["self"]["board"]:
                    if p:
                        track.board[f"{p['row']},{p['col']}"] = Piece(p["uid"], p["kind"], p["id"], dir=p["dir"])
                for i, p in enumerate(st["self"]["hand"]):
                    if p:
                        track.hand[i] = Piece(p["uid"], p["kind"], p["id"])
                proposed = backend.plan_end(sc, st)
                adapter = proposed["adapterLayout"]
                assert abs(adapter["score"] - old["adapterLayout"]["score"]) < 1e-4
                final = proposed["board"]
                state = build_layout_state(track, st, [p["uid"] for p in final], require_bonds=False)
                layout = {"board": [dict(uid=p["uid"], to=[p["row"], p["col"]], dir=p["dir"]) for p in final]}
                assert layout["board"] == old["layout"]["board"]
                original = plan_layout(track, state, layout, tiles)

                def preflight(plan):
                    return len(plan_layout(track, state, plan, tiles))

                report = dict(round=row["round"], measuredLayoutMs=old["layout"]["totalMs"],
                              fullScore=adapter["score"], baseScore=adapter.get("baseScore"),
                              extraScoringMs=adapter.get("shortMs", 0))
                for seconds in (60, 36):  # historical logs lack true layout-entry timestamps
                    start = time.perf_counter()
                    choice, info = timed_layout(clock, state, layout, adapter.copy(), preflight, start + seconds, False)
                    info["planningMs"] = round(1000 * (time.perf_counter() - start), 2)
                    assert info["fullSteps"] == len(old["layout"]["actions"])
                    assert choice is not None and preflight(choice) == info["selectedSteps"]
                    reduced = plan_layout(track, state, choice, tiles)
                    info["projectedLayoutMs"] = _project_ms(old["layout"], original, reduced)
                    info["moveUids"] = [step.uid for step in reduced]
                    if seconds == 60:
                        assert info["selectedScore"] >= adapter["score"]
                    report[f"assuming{seconds}s"] = info
                reports.append(report)
                clock.observe(row)
    finally:
        backend.close()
        sc.close()
    assert [r["round"] for r in reports] == [6, 7, 8, 11]
    return dict(mode="mode_multi_abyss", stage="act3autochess_m06", offline=True,
                caveat="Entry time assumed. Projected durations reuse matching moves and first-step overhead. "
                       "No live operations, outcome forecasts or win-rate measurements.",
                rounds=reports)


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        print(json.dumps(replay(), ensure_ascii=False, indent=2))
    else:
        unittest.main()
