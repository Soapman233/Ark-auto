"""Replay actual R5–R7 board changes. No capture, controller or game input."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path[:0] = [str(BUNDLE/"tools"), str(ROOT/"tools")]
from desktop_clock import PrepClock
from desktop_facing import FacingGuard, review_cells
from desktop_worker import DesktopLive, KIT
import desktop_joint_cell as archive

sys.path.insert(0, str(KIT))
from harness.adapters.alpha import AlphaBackend
from harness.catalog import NEWSIM_CATALOG, load
from harness.core.track import Track
from harness.planning.layout import build_layout_state, calibrated_layout_tiles, plan_layout
from harness.runtime.ledger import LiveLedgerMixin
from harness.screen.deploy import read_board


ROWS = [json.loads(line) for line in (archive.BASE/"game00/decisions.jsonl").read_bytes().splitlines()
        if line.strip()]
BOARD = read_board(KIT/"calib/board.m01.json")
GD = load(NEWSIM_CATALOG).for_mode(archive.MODE)
REPORT = dict(offline=True, deviceInputs=0, openingEvidence=False)


def prep(rnd):
    return [r for r in ROWS if r.get("round") == rnd and r["decision"] == "prep"]


class _DryRun(LiveLedgerMixin):
    """Only model proposals and the device boundary are replaced."""

    def io_decide(self):
        if hasattr(self, "backend"):
            prediction = self.backend.decide(self.model_state, "prep", ctx=NS(actions=0, freezes=0),
                                             sc=None, state=self.state)
            self.action, self.row = prediction
            self.command = prediction.command
            self.row["command"] = self.command
        else:
            self.action, self.command = 12, self.proposal
            self.row = dict(decision="prep", round=self.state.round, command=self.command, action="proposal")
        self.facts.update(command=self.command["name"])

    def io_move(self):
        self.moves += 1

    def execute_end_layout(self, st, board, final, state, layout, receipts):
        self.plans.append(plan_layout(self.track, state, layout, calibrated_layout_tiles(board)))
        receipts["layout"] = dict(board=layout["board"], dryRun=True)

    def log(self, row):
        pass

    def save(self):
        pass


class Replay(DesktopLive, FacingGuard, _DryRun):
    def __init__(self, rnd):
        self.a = NS(multi=True)
        self.req = dict(mode="joint")
        self.style = dict(status="fixture")
        self.gd, self.track = GD, Track(GD, legacy_equip_snapshot=False)
        self.state = NS(game=0, round=rnd, holdings_round=rnd-1, clock_round=rnd, band_id="band_amiya",
                        mode_id=archive.MODE, stage_id=archive.STAGE, dirty_areas=[], dirty_rack_slot=None,
                        shop_level_uncertain=False, sold_bases=[], _deadline=perf_counter()+100)
        self._shop_open, self._biased_round = True, None
        self.facts = dict(screen="preparation")
        self.tasker, self.reader = None, NS(preparation_frame=(None, None))
        self.guard, self.clock = Mock(), PrepClock()
        self.moves, self.plans = 0, []
        self.calibrate(prep(rnd)[0]["state"])
        # Reconstruct the last committed ledger from the previous layout.
        prior = prep(rnd-1)[-1]["result"]["layout"]["board"]
        for entry in prior:
            piece = self.track.board["%s,%s" % tuple(entry["to"])]
            assert piece.uid == entry["uid"]
            piece.dir = entry["dir"]

    def calibrate(self, state):
        self.model_state, self.observed = deepcopy(state), deepcopy(state)
        self.track.calibrate(state)
        for p in state["self"]["board"]:
            self.track.board[f'{p["row"]},{p["col"]}'].uid = p["uid"]
        for p, prior in zip(self.track.hand, state["self"]["hand"]):
            if p:
                p.uid = prior["uid"]

    def scan(self, invalid=False, force=False):
        own = self.observed["self"]
        rnd = self.state.round
        scan = dict(round=rnd, funds=own["funds"], remaining=own["deployCap"] - own["deployCount"],
                    board=[dict(row=p["row"], col=p["col"], id=p["id"], candidateIds=[p["id"]],
                                facing=p["dir"], source="details") for p in own["board"]],
                    hand=None, temp=None, unreadTiles=[[1, 2]] if invalid else [], boardSource="screen",
                    facingSource="field", fieldIdentities=0, totalMs=1)
        with patch("harness.screen.holdings.scan_holdings", return_value=scan) as scanner:
            result = self.refresh_holdings(self.observed, BOARD, force=force,
                                           read_plan=(self.state.holdings_round, {"board": "round roster"}, 0))
        scanner.assert_called_once()
        self.last_saved_ids = scanner.call_args.kwargs["saved_ids"]
        return result

    def layout(self, candidate):
        selected = [p["uid"] for p in candidate["board"]]
        state = build_layout_state(self.track, self.observed, selected, require_bonds=False)
        receipts = dict(rosterUids=selected)
        self.execute_end_layout(self.observed, BOARD, [], state, candidate, receipts)
        return receipts


class FacingTests(unittest.TestCase):
    def test_archive_and_live_ledger(self):
        reference = archive.check_archive()
        reviews = {}
        for section in reference["rounds"]:
            live = Replay(section["round"])
            review = live.scan()["facingReview"]
            self.assertEqual(live.last_saved_ids, {})
            self.assertEqual(review["compared"], len(section["cells"]))
            self.assertEqual([tuple(c[k] for k in ("tile", "priorFacing", "currentRead"))
                              for c in review["pending"]],
                             [tuple(c[k] for k in ("tile", "priorFacing", "currentRead"))
                              for c in section["cells"] if c["issues"]])
            self.assertEqual(live.facing_pending, section["round"] in (6, 7))
            reviews[section["round"]] = review
        self.assertEqual(sum(r["compared"] for r in reviews.values()), 21)
        self.assertEqual(sum(r["changed"] for r in reviews.values()), 2)
        REPORT.update(decisionHash=reference["hash"], reviews=reviews)

    def test_two_raw_frames_are_not_direction_proof(self):
        controls = archive.adverse_frames()
        first, second = controls["samples"]
        self.assertFalse(controls["stageValidated"] or first["occupied"])
        self.assertEqual(second["predictedDirection"], "RIGHT")
        self.assertLess(second["directionScore"], .8)
        self.assertFalse(first["validOpening"] or second["validOpening"])
        REPORT["negativeControls"] = controls

    def test_same_round_preserves_native_read_and_does_not_clear_on_self_agreement(self):
        live = Replay(7)
        original = live.scan()["facingReview"]["pending"]
        second = live.scan()["facingReview"]
        self.assertEqual(second["changed"], 0)
        self.assertEqual(second["pending"], original)
        self.assertEqual(len(live.last_saved_ids), 8)
        self.assertEqual(live.scan(force=True)["facingReview"]["pending"], original)
        self.assertEqual(live.last_saved_ids, {})
        self.assertEqual(live.track.board["12,5"].dir, "RIGHT")
        with patch.object(live, "log"):
            self.assertFalse(live.scan(invalid=True)["applied"])
        self.assertTrue(live.facing_pending)
        live.state.game += 1
        self.assertFalse(live.facing_pending)
        self.assertFalse(live.scan()["facingReview"]["pending"])

    def test_identity_change_and_unknown_read(self):
        old = {(12, 5): ("a", 1, "UP")}
        missing = {(12, 5): ("a", 1, None)}
        pending, review = review_cells(old, missing, {}, 6)
        self.assertEqual(review["pending"][0]["reason"], "unknownDirection")
        for after in ({}, {(12, 6): ("a", 1, "LEFT")}, {(12, 5): ("b", 1, "DOWN")},
                      {(12, 5): ("a", 2, "RIGHT")}):
            self.assertEqual(review_cells(missing, after, pending, 6)[0], {})
        live = Replay(7)
        live.a.multi = False
        self.assertNotIn("facingReview", live.scan())
        self.assertFalse(live.facing_pending)

    def test_historical_moves_and_untouched_layout(self):
        moves = 0
        for rnd in (6, 7):
            live = Replay(rnd)
            live.scan()
            for row in prep(rnd):
                if row["command"]["name"] != "move":
                    continue
                live.calibrate(row["state"])
                live.proposal = row["command"]
                live.io_decide()
                self.assertEqual(live.command, live.proposal)
                live.io_move()
                moves += 1
            self.assertEqual(live.moves, 2)
        live = Replay(6)
        live.scan()
        row = prep(6)[-1]
        live.calibrate(row["state"])
        candidate = dict(board=deepcopy(row["result"]["layout"]["board"]))
        result = live.layout(candidate)
        self.assertEqual([step.uid for step in live.plans[0]],
                         [op["uid"] for op in row["result"]["layout"]["actions"]])
        self.assertEqual(len(live.plans[0]), 5)
        self.assertIsNone(next(p["dir"] for p in result["layout"]["board"] if p["uid"] == 8))
        self.assertEqual(next(p["dir"] for p in candidate["board"] if p["uid"] == 8), "UP")
        REPORT.update(historicalMovesRetained=moves, retainedLayoutSteps=len(live.plans[0]))

    def test_changed_direction_stops_entire_layout_and_does_not_fake_receipt(self):
        live = Replay(6)
        live.scan()
        row = prep(6)[-1]
        live.calibrate(row["state"])
        candidate = dict(board=deepcopy(row["result"]["layout"]["board"]))
        next(p for p in candidate["board"] if p["uid"] == 8)["dir"] = "RIGHT"
        result = live.layout(candidate)
        self.assertEqual(live.plans, [])
        self.assertEqual(result["layout"]["actions"], [])
        self.assertEqual(result["layout"]["skipped"], "facing")
        self.assertNotIn("rosterUids", result)
        self.assertNotIn("board", result["layout"])
        self.assertEqual(result["layoutTiming"]["selectedSteps"], 0)
        self.assertGreater(result["layout"]["moves"], 5)
        REPORT["counterfactualLayout"] = result
        live.state._deadline = perf_counter()+1
        self.assertEqual(live.layout(candidate)["layout"]["skipped"], "clock")

    def test_block_source_swap_target_or_unverified_ready(self):
        live = Replay(7)
        live.scan()
        for command in (dict(name="move", uid=8, to=dict(area="hand", idx=0)),
                        dict(name="move", uid=6, to=dict(area="board", row=12, col=5)),
                        dict(name="g.move", uid=8, to=dict(area="board", row=12, col=3))):
            live.proposal = command
            live.io_decide()
            self.assertEqual(live.command, {"name": "ready"})
            self.assertEqual(live.row["decisionSource"], "facing-guard")
            self.assertEqual(live.row["proposedCommand"], command)
            self.assertNotIn("result", live.row)
            live.command = command
            with self.assertRaises(RuntimeError):
                live.io_move()
        live.observed["self"]["canReady"] = False
        with self.assertRaises(RuntimeError):
            live.io_decide()
        self.assertEqual(live.moves, 0)

    def test_guard_rolls_back_only_new_alpha_move_records(self):
        live = Replay(7)
        live.scan()
        live.backend = AlphaBackend(Mock())
        for kind, to, attr in (("bench", dict(area="hand", idx=0), "benched"),
                               ("field", dict(area="board", row=12, col=5), "fielded")):
            live.backend.policy.predict.return_value = dict(action=dict(kind=kind, uid=8, to=to))
            live.io_decide()
            self.assertEqual(live.command, {"name": "ready"})
            self.assertEqual(getattr(live.backend, attr), set())
            getattr(live.backend, attr).update([6, 8])
            live.io_decide()
            self.assertEqual(getattr(live.backend, attr), {6, 8})


if __name__ == "__main__":
    report = "--report" in sys.argv
    if report:
        sys.argv.remove("--report")
    result = unittest.main(exit=False).result
    if not result.wasSuccessful():
        sys.exit(1)
    if report and "reviews" in REPORT and "counterfactualLayout" in REPORT:
        directory = Path(os.environ.get("ARK_REPLAY_OUTPUT", ROOT/"runs/desktop/assessment044"))/"facing"
        directory.mkdir(parents=True, exist_ok=True)
        (directory/"replay.json").write_text(json.dumps(REPORT, indent=2)+"\n", encoding="utf8")
