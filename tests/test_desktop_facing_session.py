"""Offline integration of the actual worker Session, AlphaBackend and Ready flow."""
from contextlib import ExitStack
from copy import deepcopy
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE/"tools"))
import desktop_worker as worker
from desktop_core_guard import _ready_proof
from desktop_facing import FacingGuard
from desktop_joint import JointTiming

sys.path.insert(0, str(worker.KIT))
from harness import live
from harness.adapters.alpha import AlphaBackend
from harness.core.bond_derive import derive_bonds


def worker_session():
    """Capture the class at main() with all launch side effects disabled."""
    req = dict(device="pc", token="1:1", mode="joint", commander="band_amiya", style="leithanien")
    guard = NS(pc=True, check=Mock(), start=Mock(), event=None)
    report = Mock(directory=BUNDLE, doc={})
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ))
        stack.enter_context(patch.object(sys, "argv", [sys.argv[0]]))
        for name in ("os.chdir", "desktop_worker.prepare_config", "harness.launch.parse_launch",
                     "desktop_worker.install_checks", "ladder_performance.install_field_budget",
                     "desktop_solo_perf.install", "desktop_rank.install", "ladder_vision.install"):
            stack.enter_context(patch(name))
        for attr in ("LOGS", "Sidecar"):
            stack.enter_context(patch.object(live, attr))
        stack.enter_context(patch.object(live.Live, "__init__", side_effect=AssertionError("device init")))
        start = stack.enter_context(patch.object(live, "main"))
        worker.launch(req, report, guard)
        start.assert_called_once()
        return start.call_args.kwargs["live_type"]


class SessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session = worker_session()
        cls.gd = live.load(live.NEWSIM_CATALOG).for_mode("mode_multi_funny")

    def decide(self, action, *, conflict=True, seconds=90):
        # Deliberately bypass Live.__init__ and all device/sidecar constructors.
        app = object.__new__(self.session)
        app.a = NS(multi=True, field_check=False, save_battle_layout=False)
        app.clock = worker.JointClock(pc=False)
        app.gd = self.gd
        app.rules = live.Rules(app.gd)
        app.track = live.Track(app.gd, legacy_equip_snapshot=False)
        app.state = live.GameState(game=0, round=7, prep_round=7, holdings_round=6, clock_round=7,
                                   stage_id="act3autochess_m01", mode_id=self.gd.mode_id, band_id="band_amiya")
        app._shop_open = True
        app.events, app.choice_source = live.Events(), None
        app.sc = None
        app.save = Mock()
        app.tasker, app.reader = NS(screen_recognizers=NS()), NS(preparation_frame=(None, None))
        app.facts = dict(screen="preparation")
        # Four core operators and four transit operators. The last one occupies
        # the disputed tile from the archived joint session.
        ids = [next(k for k, data in app.gd.raw["chess"].items()
                    if data["name"] == name and not data["isGolden"]) for name in app.style["core"]]
        ids.extend(("chess_char_1_16_a", "chess_char_2_20_a", "chess_char_2_14_b", "chess_char_1_10_a"))
        cells = [(9, 3), (9, 4), (10, 3), (10, 4), (11, 3), (11, 4), (12, 3), (12, 5)]
        board = [dict(kind="chess", id=cid, row=r, col=c, dir="RIGHT", items=[])
                 for cid, (r, c) in zip(ids, cells)]
        app.track.calibrate({"self": dict(board=board)})
        own = app.track.to_screen()["self"]
        own.update(bandId="band_amiya", lp=8, funds=10, deployCount=8, deployCap=8, canReady=True,
                   deployField="normal", deployTiles={f"{r},{c}": "melee" for r, c in cells},
                   bonds=derive_bonds(own["board"], app.gd, own["hand"]),
                   shop=dict(level=5, rewardPhase=False, rewardOffer=None,
                             slots=[dict(kind="chess", id=ids[-1], price=1, sold=False)]))
        view = dict(self=own, config=dict(modeId=app.state.mode_id),
                    match=dict(round=7, stageId=app.state.stage_id))
        app.observed = deepcopy(view)
        if conflict:
            app.track.board["12,5"].dir = "UP"
        scan = dict(board=[dict(row=p["row"], col=p["col"], id=p["id"], candidateIds=[p["id"]],
                                facing=p["dir"], source="details") for p in board],
                    hand=None, temp=None, unreadTiles=[], boardSource="screen", facingSource="field",
                    round=7, remaining=0, funds=10, totalMs=1)
        with patch("harness.screen.holdings.scan_holdings", return_value=scan):
            app.refresh_holdings(app.observed, dict(stageId=app.state.stage_id),
                                 read_plan=(6, {"board": "round roster"}, 0))
        self.assertEqual(app.facing_pending, conflict)
        app.preparation_view = Mock(return_value=view)
        app.backend = AlphaBackend(Mock())
        app.backend.policy.predict.return_value = dict(action=action, count=5, ok=True, probability=.8)
        app.state._deadline = perf_counter() + seconds
        app.io_decide()
        return app

    def ready(self, app, *, valid):
        self.assertEqual(app.command, {"name": "ready"})
        rows = []
        proof = dict(round=7 if valid else 6, signal="Battle.MultiReadyWaiting", clicks=1,
                     confirmedPrompt=False)

        def reply(action, *, expected_round, **kwargs):
            self.assertEqual((action, expected_round), ("ready-battle", 7))
            session = app.tasker.screen_recognizers
            self.assertEqual(session.desktop_expected_ready, 7)
            session.desktop_ready_proof = proof
            return dict(submitted=True, startedRound=7)

        # Mock only the final I/O and file-sink boundaries. The worker,
        # native transaction, clock, guard and receipt observers remain live.
        with patch.object(live.Live, "flow", side_effect=reply) as send, \
                patch.object(live.Live, "log", side_effect=rows.append):
            if valid:
                app.io_ready()
                self.assertEqual(app.facts["screen"], "battle")
                self.assertEqual([r["decision"] for r in rows], ["starting battle", "prep"])
                self.assertTrue(_ready_proof(rows[-1]["result"], dict(mode=app.state.mode_id, round=7)))
            else:
                with self.assertRaisesRegex(RuntimeError, "回执"):
                    app.io_ready()
                self.assertEqual(app.facts["screen"], "preparation")
                self.assertEqual([r["decision"] for r in rows], ["ready unverified"])
            with self.assertRaisesRegex(RuntimeError, "不重复"):
                app.flow("ready-battle", expected_round=7)
            send.assert_called_once()
        return rows

    def test_real_worker_order_and_blocked_motion_receipt(self):
        order = self.session.__mro__
        self.assertLess(order.index(worker.DesktopLive), order.index(FacingGuard))
        self.assertLess(order.index(FacingGuard), order.index(JointTiming))
        self.assertLess(order.index(JointTiming), order.index(live.Live))
        choice = dict(kind="bench", uid=8, to=dict(area="hand", idx=0))
        for valid in (True, False):
            app = self.decide(choice)
            self.assertEqual(app.row["decisionSource"], "facing-guard")
            self.assertEqual(app.row["proposedCommand"]["uid"], 8)
            self.assertEqual(app.backend.benched, set())
            self.assertIsNone(app.clock._pending)
            self.assertNotIn("result", app.row)
            self.ready(app, valid=valid)

    def test_unrelated_motion_reaches_dispatch_and_clock_still_has_priority(self):
        cases = [(7, True), (8, False)]
        for uid, conflict in cases:
            choice = dict(kind="bench", uid=uid, to=dict(area="hand", idx=0))
            app = self.decide(choice, conflict=conflict)
            self.assertEqual(app.command["name"], "move")
            self.assertNotIn("decisionSource", app.row)
            self.assertEqual(app.backend.benched, {uid})
            with patch.object(live.Live, "io_move") as dispatch:
                app.io_move()
                dispatch.assert_called_once()
            short = self.decide(choice, conflict=conflict, seconds=8)
            self.assertEqual(short.row["decisionSource"], "clock")
            self.assertEqual(short.command["name"], "ready")

    def test_pending_disables_only_optional_early_end(self):
        action = dict(kind="refresh")
        clear = self.decide(action, conflict=False, seconds=28)
        self.assertEqual(clear.command["name"], "end")
        self.assertEqual(clear.row["decisionSource"], "layout-clock")
        self.assertEqual(clear._economy_end["status"], "pending")
        guarded = self.decide(action, seconds=28)
        self.assertEqual(guarded.command["name"], "refresh")
        self.assertEqual(guarded.backend.counts["refreshes"], 1)
        self.assertFalse(getattr(guarded, "_economy_end", None))
        short = self.decide(action, seconds=8)
        self.assertEqual(short.row["decisionSource"], "clock")
        self.assertEqual(short.command["name"], "ready")

    def test_protected_core_sale_requires_direct_ready_proof_during_dispute(self):
        sale = dict(kind="sell", uid=1)
        clear = self.decide(sale, conflict=False)
        self.assertEqual((clear.row["decisionSource"], clear.command["name"]), ("core-guard", "end"))
        for valid in (True, False):
            app = self.decide(sale)
            self.assertEqual(app.row["decisionSource"], "core-guard")
            self.assertEqual(app.backend.counts["sells"], 0)
            self.assertEqual(app._core_guard["status"], "pending")
            rows = self.ready(app, valid=valid)
            self.assertEqual(app._core_guard["status"], "confirmed" if valid else "interrupted")
            if valid:
                self.assertNotIn("layout", rows[-1]["result"])
                self.assertEqual(rows[-1]["coreGuard"]["status"], "confirmed")


if __name__ == "__main__":
    unittest.main()
