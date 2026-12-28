"""Sale and redeployment budgets, synthetic same-turn choices only."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT",ROOT))/"tools"),str(ROOT/"tests")]
from desktop_resolution import JointClock
from test_desktop_roster_window import roster, Offline, piece


class ReplacementTests(unittest.TestCase):
    def price(self, c, own, uid=2, boss=False):
        return c.reserve(dict(name="sell", uid=uid), 60, rnd=14 if boss else 7, boss=boss, view=dict(self=own))

    def test_sale_uses_one_ready_allowance_on_both_devices(self):
        for pc,normal,boss in ((False,23.7,35.7),(True,25.8,37.8)):
            for is_boss,want in ((False,normal),(True,boss)):
                for cap in (2,3):
                    c = JointClock(pc=pc)
                    view = dict(roster(),deployCap=cap)
                    self.assertEqual(self.price(c,view,boss=is_boss),want)
                    w = c.last_replacement
                    self.assertEqual(w["source"],"sell")
                    self.assertEqual(w["readySec"],26 if is_boss else 12)
                    self.assertAlmostEqual(w["firstSec"]+w["afterSec"],want)
                    self.assertEqual(w["buySec"],0)
                    self.assertEqual(w["count"],2)

    def test_no_substitute_allows_time_to_acquire_a_card(self):
        for pc in (True,False):
            c = JointClock(pc=pc)
            self.assertEqual(self.price(c,dict(roster(),hand=[None]*10)),37.9 if pc else 35.8)
            self.assertFalse(c.last_replacement["spare"])
            self.assertEqual(c.last_replacement["buySec"],12.1)

    def test_bonus_and_equipment_costs_are_preserved(self):
        for pc in (True,False):
            own = roster()
            c = JointClock(pc=pc)
            own["board"][1]["items"] = ["equipment"]
            self.assertEqual(self.price(c,own),39 if pc else 36.9)
            own["board"][1]["id"] = "chess_char_3_17_b"
            self.assertEqual(self.price(c,own),58.4 if pc else 57.7)
            self.assertEqual(c._pending[1],"sell+award")

    def test_hands_and_summons_are_not_deployed_chess(self):
        own = roster()
        own["board"].append(dict(kind="token",uid=8,id="summon",ownerUid=2))
        for pc in (True,False):
            c = JointClock(pc=pc)
            self.assertEqual(self.price(c,own),25.8 if pc else 23.7)
            self.assertEqual(self.price(c,own,uid=3),24.9 if pc else 18.2)
            self.assertIsNone(c.last_replacement)
            self.price(c,own,uid=8)
            self.assertIsNone(c.last_replacement)

    def test_no_inferences_from_ambiguous_cards(self):
        for changes in (dict(deployCount=True),dict(canReady=False),dict(deployCap=1),
                        dict(hand=[piece(2),None]),dict(board=[piece(1),piece(1)]),
                        dict(temp=[piece(2)])):
            c = JointClock()
            self.price(c,dict(roster(),**changes))
            self.assertIsNone(c.last_replacement)

    def test_one_decision_does_not_advance_clock_twice(self):
        c = JointClock()
        with patch("desktop_clock.time.perf_counter",side_effect=(0,8,14)):
            c.reserve(dict(name="move"),68,rnd=7,boss=False)
            self.assertEqual(self.price(c,roster()),27.2)
            self.assertEqual(c.last_replacement["moveSec"],8)
            self.assertEqual(list(c._samples["move"]),[8])
            self.assertEqual(c._pending,(7,"sell",60))
            c.reserve(dict(name="ready"),54,rnd=7,boss=False)
            self.assertIsNone(c.last_replacement)
            self.assertEqual(list(c._samples["sell"]),[6])

    def test_canceled_bench_keeps_old_marks_and_active_chess(self):
        for pc in (False,True):
            live = Offline(pc)
            live.model_state["self"]["deployCap"] = 3
            self.assertEqual(live.choose(19),"ready")
            self.assertEqual(live.row["replacementWindow"]["source"],"bench")
            self.assertEqual(live.backend.benched,{12})
            self.assertEqual(live.track.deployed_chess_count(),2)


if __name__=="__main__":
    unittest.main()
