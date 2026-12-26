"""Offline checks with real ArkHarness data, no device or game."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(Path(__file__).parent), str(BUNDLE / "tools")]
from test_desktop_economy import sample, example
from desktop_resolution import JointClock, ensure_clear
from desktop_worker import KIT, Report


def view(pairs=0, level=1, rnd=3):
    state = example(rnd)
    state["config"]["modeId"] = "mode_multi_normal"
    own = state["self"]
    own["bandId"] = "band_bonus"
    own["shop"]["level"] = level
    own["board"] = own["board"][:1]
    own["deployCount"] = 1
    for i in range(pairs):
        cid = ("chess_char_5_15_a", "chess_char_5_07_a")[i]
        for j in (0, 1):
            pos = 2*i+j+1
            own["hand"][pos] = dict(uid=9+pos, kind="chess", id=cid, items=[])
    return state


def replay(s, left=41.077):
    live = sample(left, index=1, view=s)
    live.clock = JointClock()
    return live


class ResolutionTests(unittest.TestCase):
    def test_two_copies_and_same_price(self):
        live = replay(view())
        self.assertEqual(live.select(), "ready")
        self.assertEqual(live.row["mergeWindow"]["reason"], "twoCopies")
        self.assertEqual(live.row["reserveSec"], 44.9)
        self.assertEqual(live.clock.buy_reserve(1,live.model_state,boss=True,track=live.track),58.9)
        self.assertEqual(live.clock.buy_reserve(0,live.model_state,boss=False,track=live.track),24.1)
        self.assertIsNone(live.clock.buy_reserve(-1,live.model_state,boss=False,track=live.track))
        self.assertEqual(replay(view(), 44.9).select(), "ready")
        self.assertEqual(replay(view(), 44.91).select(), "buy")

    def test_not_eligible(self):
        for i in range(3):
            s = view()
            if i == 0:
                s["match"]["disabledBonds"] = ["miraShip"]
            if i == 1:
                s["self"]["bandId"] = "band_amiya"
            if i == 2:
                s["self"]["shop"]["level"] = 2
            live = replay(s)
            self.assertEqual(live.select(), "buy")
            self.assertNotIn("mergeWindow", live.row)
            self.assertEqual(live.row["reserveSec"], 39)

    def test_distinct_eligible_pairs(self):
        for pairs, level, expected in ((1,4,64.8),(2,3,64.8),(2,4,70.7)):
            live = replay(view(pairs, level, 15), left=67)
            self.assertEqual(live.select(), "ready" if expected>67 else "buy")
            self.assertEqual(live.row["reserveSec"], expected)
            self.assertEqual(live.clock.buy_reserve(1,live.model_state,boss=True,track=live.track),expected)
            self.assertEqual("mergeWindow" in live.row, expected==70.7)

    def test_observed_slowdown_and_missing_time(self):
        live = replay(view())
        clock=live.clock
        clock._samples["buy+merge"].append(40)
        self.assertEqual(live.select(),"ready")
        self.assertEqual(live.row["mergeWindow"]["reserveSec"],52)
        self.assertEqual(clock.reserve(dict(name="buy",slot=1),None,rnd=3,boss=False,
                                       view=live.model_state,track=live.track),12)
        self.assertIsNone(clock.last_window)

    def test_draft_stops_before_inference_and_before_ready(self):
        for source in ("observed", "model_state", "facts", "pending"):
            live = replay(view())
            if source == "facts":
                live.facts["rewardKind"] = "command"
            elif source == "pending":
                live.state.pending_equipment_reward = dict(kind="command")
            else:
                getattr(live,source)["self"]["commandDrafts"] = [{"id":"pending"}]
            with self.assertRaisesRegex(RuntimeError,"指令"):
                live.select()
            live.backend.policy.predict.assert_not_called()
            with self.assertRaisesRegex(RuntimeError,"指令"):
                live.flow("ready-battle",expected_round=3)
            self.assertFalse(hasattr(live,"_ready_attempt"))
            with self.assertRaisesRegex(RuntimeError,"指令"):
                live.io_command_options()

    def test_stale_view(self):
        live = replay(view())
        live.observed["self"]["commandDrafts"] = [{}]
        live.observed["match"]["round"] = 2
        ensure_clear(live)
        live.observed["match"]["round"] = 3
        live.observed["config"]["modeId"] = "mode_multi_funny"
        ensure_clear(live)

    def test_r15_production_replay(self):
        from harness.catalog import NEWSIM_VERSION
        from harness.config import settings
        from harness.decision import checkpoint_backend
        from desktop_candidates import DesktopSidecar
        folder = ROOT / "runs/desktop/assessment042/dice"
        state = json.loads((folder/"screen.json").read_text(encoding="utf8"))
        expected = json.loads((folder/"evidence.json").read_text(encoding="utf8"))
        self.assertEqual((expected["seed"],state["match"]["round"]),(286513502,15))
        backend = checkpoint_backend(KIT/"models/alpha-ark/econ-v0.3.0")
        sc = DesktopSidecar(str(settings("paths").newsim_engine), version=NEWSIM_VERSION, **backend.engine_options)
        try:
            for entry in expected["results"].values():
                actual = backend.policy.predict(sc,state,"econ",**entry["options"])
                self.assertEqual(actual["action"],entry["guarded"]["action"])
                self.assertEqual(actual["candidateGuard"]["original"],entry["stock"]["action"])
                self.assertEqual(actual["candidateGuard"]["blocked"],15)
                self.assertEqual(actual["count"],103)
                self.assertAlmostEqual(actual["probability"],entry["guarded"]["probability"],places=6)
        finally:
            sc.close()
            sc.p.wait(timeout=10)
            sc.p.stdin.close()
            sc.p.stdout.close()

    def test_reporting(self):
        with TemporaryDirectory() as d:
            report=Report(Path(d),dict(session="offline",mode="joint"))
            self.assertEqual(report.doc["candidateChanges"],0)
            for kind in ("prep","starting battle"):
                report.observe(dict(round=3,decision=kind,alphaArk=dict(candidateGuard=dict(blocked=15)),
                                    mergeWindow=dict(price=32.9)))
            self.assertEqual(report.doc["candidateChanges"],1)
            self.assertEqual(report.doc["mergeWindows"],1)


if __name__ == "__main__":
    unittest.main()
