"""Decisions only. No engine, frames or input dispatch."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)) / "tools"))
from desktop_resolution import JointClock
from desktop_worker import DesktopLive


def piece(uid):
    return dict(uid=uid, kind="chess", id=f"unit_{uid}", row=7, col=uid)


def bench():
    return dict(name="move", uid=2, to=dict(area="hand", idx=1), dir="RIGHT")


def roster():
    return dict(board=[piece(1), piece(2)], hand=[piece(3), None],
                deployCount=2, deployCap=2, canReady=True)


class Prediction:
    def io_decide(self):
        self.command = cmd = self.proposal
        action = dict(kind=self.kind, uid=self.choice_uid)
        self.action = 15
        self.row = dict(action="proposed", alphaArk=dict(action=action), command=cmd)
        if self.backend.turn != (0, 7):
            self.backend.turn = (0, 7)
            self.backend.fielded, self.backend.benched = set(), set()
        (self.backend.benched if self.kind == "bench" else self.backend.fielded).add(self.choice_uid)


class Offline(DesktopLive, Prediction):
    def __init__(self, pc=False):
        self.clock = JointClock(pc=pc)
        self.backend = NS(turn=(0, 7), fielded={11}, benched={12})
        self.model_state = self.observed = dict(self=roster())
        self.track = NS(deployed_chess_count=lambda: self.model_state["self"]["deployCount"])
        self.state = NS(game=0, round=7, dirty_areas=set())
        self.gd = NS(boss_round=14, hidden_round=15)
        self.a = NS(multi=True)
        self.req, self.facts = dict(mode="joint"), {}
        self.guard = NS(check=lambda: None, pc=pc)
        self._shop_open = False
        self.proposal, self.choice_uid, self.kind = bench(), 2, "bench"

    def choose(self, seconds):
        with patch("desktop_worker.remaining_seconds", return_value=seconds):
            self._desktop_decide()
        return self.command["name"]

    def prep_deadline(self):
        return None


class RosterTests(unittest.TestCase):
    def test_both_devices_hold_at_limit_and_continue_above(self):
        for pc, limit in ((False, 22), (True, 23.4)):
            for seconds in (19, 21.477, 21.977, limit):
                live = Offline(pc)
                self.assertEqual(live.choose(seconds), "ready")
                self.assertEqual(live.row["proposedCommand"], bench())
                self.assertEqual(live.row["decisionSource"], "clock")
                self.assertEqual(live.row["rosterWindow"]["reserveSec"], limit)
                self.assertEqual(live.backend.benched, {12})
                self.assertEqual(live.backend.fielded, {11})
                self.assertIsNone(live.clock._pending)
            for seconds in (limit + .001, 35):
                live = Offline(pc)
                self.assertEqual(live.choose(seconds), "move")
                self.assertEqual(live.backend.benched, {2, 12})
                self.assertEqual(live.clock._pending, (7, "move", seconds))

    def test_old_marks_preserved_only_in_current_turn(self):
        live = Offline()
        live.backend.benched.add(2)
        self.assertEqual(live.choose(19), "ready")
        self.assertEqual(live.backend.benched, {2, 12})
        live.backend.turn = (0, 6)
        self.assertEqual(live.choose(19), "ready")
        self.assertEqual(live.backend.benched, set())

    def test_cancelled_deployment_does_not_mark_unit_as_played(self):
        for left in (None, 16.5):
            live = Offline()
            live.model_state["self"].update(deployCount=1, board=[piece(1)])
            live.proposal = dict(name="move", uid=3, to=dict(area="board", row=7, col=2))
            live.choice_uid, live.kind = 3, "field"
            self.assertEqual(live.choose(left), "ready")
            self.assertEqual(live.backend.fielded, {11})
            self.assertNotIn("rosterWindow", live.row)

    def test_no_rollback_for_another_uid(self):
        live = Offline()
        live.choice_uid = 4
        self.assertEqual(live.choose(19), "ready")
        self.assertEqual(live.backend.benched, {4, 12})

    def test_no_forced_ready_without_permission_or_deployment(self):
        for changes in (dict(canReady=False), dict(deployCount=0, board=[])):
            live = Offline()
            live.model_state["self"].update(changes)
            self.assertEqual(live.choose(8), "move")
            self.assertNotIn("rosterWindow", live.row)

    def test_unmatched_or_incomplete_views_keep_single_step_cost(self):
        for changes in (dict(hand=[None, None]), dict(hand=[dict(kind="token", uid=3), None]),
                        dict(hand=[piece(3), piece(4)]), dict(hand=[piece(2), None]),
                        dict(board=[piece(1), piece(1)]), dict(board=[piece(1), piece(3)]),
                        dict(deployCap=1), dict(deployCount=True), dict(canReady=False)):
            c = JointClock()
            own = dict(roster(), **changes)
            target = c.reserve(bench(), 19, rnd=7, boss=False, view=dict(self=own))
            self.assertEqual(target, 15.5)
            self.assertIsNone(c.last_roster)

        for pc, limit in ((False, 22), (True, 23.4)):
            live = Offline(pc)
            live.model_state["self"]["deployCap"] = 3
            self.assertEqual(live.choose(19), "ready")
            self.assertEqual(live.row["rosterWindow"]["reserveSec"], limit)
            self.assertEqual(live.row["replacementWindow"]["count"], 2)
            self.assertEqual(live.row["replacementWindow"]["cap"], 3)
            self.assertEqual(live.choose(limit+.1), "move")
        for idx in (-1, True, 2):
            cmd = bench()
            cmd["to"]["idx"] = idx
            c = JointClock()
            self.assertEqual(c.reserve(cmd, 19, rnd=7, boss=False, view=dict(self=roster())), 15.5)

    def test_measured_cost_prices_both_legs_and_does_not_leak(self):
        c = JointClock()
        with patch("desktop_clock.time.perf_counter", side_effect=(0, 6, 7)):
            c.reserve(bench(), 36, rnd=7, boss=False)
            self.assertEqual(c.reserve(bench(), 30, rnd=7, boss=False, view=dict(self=roster())), 25)
            self.assertEqual(c.last_roster["legSec"], 6)
            self.assertEqual(c.reserve(dict(name="ready"), 29, rnd=7, boss=False), 12)
            self.assertIsNone(c.last_roster)

    def test_boss_uses_long_floor_once(self):
        for pc, cost in ((False, 33), (True, 34.4)):
            c = JointClock(pc=pc)
            self.assertEqual(c.reserve(bench(), 35, rnd=14, boss=True, view=dict(self=roster())), cost)
            self.assertEqual(c.last_roster["hudSec"], 0)


if __name__ == "__main__":
    unittest.main()
