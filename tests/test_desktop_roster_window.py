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
    def closing(self, pc=False, *, count=1, rnd=15, sale=False, mode="mode_multi_abyss"):
        from desktop_worker import KIT
        stage="act3autochess_m01"
        base=[dict(kind="chess",id=k,items=[],uid=i+1) for i,k in enumerate(
              ("chess_char_1_06_a","chess_char_6_20_a","chess_char_4_15_a","chess_char_3_09_a"))]
        field=[dict(p,row=9,col=3+i,dir="RIGHT") for i,p in enumerate(base[:2])]
        screen=dict(self=dict(board=field,hand=[None]*(10-count)+base[2:2+count],temp=[None]*5))
        if (KIT/"harness").is_dir():
            sys.path.insert(0,str(KIT))
            try:
                from harness.catalog import NEWSIM_CATALOG, load
                from harness.core.track import Track
                from harness.planning.layout import layout_tiles
            finally:
                sys.path.pop(0)
            gd=load(NEWSIM_CATALOG).for_mode(mode)
            tiles=layout_tiles(gd.stage(stage),"bossLeft")
            t=Track(gd)
            t.calibrate(screen)
        else:
            # Public checkout has no game catalog. Two ground tiles and a
            # separate ledger still exercise the real timing and spare checks.
            from copy import deepcopy
            tiles={"9,3":"ground","9,4":"ground"}
            spec={p["id"]:"ground" for p in base}
            gd=NS(mode_id=mode,boss_round=14,hidden_round=15,chess=spec.get,stage={stage:stage}.__getitem__)
            t=NS(gd=gd,deployed_chess_count=lambda:len(field),to_screen=lambda **kw:deepcopy(screen))
            layout=NS(layout_tiles=lambda key,side:dict(tiles),piece_features=lambda x:x,
                      permits=lambda cells,x,pos:cells.get(f"{pos[0]},{pos[1]}")==x)
            mock=patch.dict(sys.modules, {"harness.planning.layout":layout})
            mock.start()
            self.addCleanup(mock.stop)
        own=t.to_screen(include_overflow=True)["self"]
        own.update(canReady=True,deployCount=2,deployCap=2,deployTiles=tiles,deployField="bossLeft",
                   shop=dict(slots=[],level=5),funds=5)
        uid=own["board"][0]["uid"]
        cmd=dict(name="sell",uid=uid) if sale else dict(name="move",uid=uid,dir="RIGHT",to=dict(area="hand",idx=0))
        view=dict(config=dict(modeId=mode),match=dict(round=rnd,stageId=stage),self=own)
        return JointClock(pc=pc),cmd,dict(track=t,view=view,boss=True,rnd=rnd)

    def test_closing_single_legal_refill_short_window(self):
        for pc,sale,threshold in ((False,True,40.1),(True,True,42.0),(False,False,41.8),(True,False,42.8)):
            for left in (39,threshold,threshold+.01,100):
                c,cmd,args=self.closing(pc,sale=sale)
                cost=c.reserve(cmd,left,**args)
                w=c.last_replacement
                self.assertEqual(left<=cost,left<=threshold)
                self.assertEqual("closing" in w,left<=threshold)
                if left<=threshold:
                    self.assertEqual(w["closing"]["source"],"onlySpare")
                    self.assertEqual(cost,threshold)
                    self.assertEqual(w["afterSec"],round(26+w["moveSec"],1))
                    if not sale:
                        self.assertEqual(w["firstSec"],w["moveSec"])

    def test_closing_measured_excess_uses_monotonic_clock_once(self):
        for pc,base in ((False,33.0),(True,34.4)):
            for wall,observed,previous,expected in (
                    (7,7,15,5.0),(1,7,15,0),(7,4,15,0),(7,7,14,0),(4.5,4.5,15,0)):
                c,cmd,args=self.closing(pc,count=2)
                with patch("desktop_clock.time.perf_counter",side_effect=(0,wall)):
                    c.reserve(dict(name="refresh"),base+1+observed,rnd=previous,boss=True)
                    cost=c.reserve(cmd,base+1,**args)
                self.assertEqual(cost,round(base+expected,1))
                self.assertEqual(len(c._samples["refresh"]),int(previous==15))
                self.assertEqual(c._pending,(15,"move",base+1))

    def test_closing_does_not_add_twice_or_charge_sale_delay_to_field(self):
        for pc,base in ((False,35.7),(True,37.8)):
            c,cmd,args=self.closing(pc,count=2,sale=True)
            with patch("desktop_clock.time.perf_counter",side_effect=(0,7)):
                c.reserve(dict(name="refresh"),base+8,rnd=15,boss=True)
                self.assertEqual(c.reserve(cmd,base+1,**args),round(base+2.5,1))
            self.assertEqual(c.last_replacement["moveSec"],4.2 if pc else 3.5)
            c,cmd,args=self.closing(pc)
            with patch("desktop_clock.time.perf_counter",side_effect=(0,10)):
                c.reserve(cmd,49,**args)
                self.assertEqual(c.reserve(cmd,39,**args),46)
                self.assertNotIn("closing",c.last_replacement)

    def test_closing_needs_matching_roster_and_confirmed_scene(self):
        for case in ("standard","empty","duplicate","normal","waiting","wrongRound","stale",
                     "wrongSide","unknownMap","unavailable","spares","uncertain","wrongTile"):
            with self.subTest(case=case):
                c,cmd,args=self.closing(count=0 if case=="empty" else 2 if case=="spares" else 1,
                                        mode="mode_multi_funny" if case=="standard" else "mode_multi_abyss")
                own=args["view"]["self"]
                if case=="normal":args["boss"]=False
                if case=="waiting":own["shop"]["rewardPhase"]=True
                if case=="wrongRound":args["rnd"]=14
                if case=="stale":own["hand"][-1]["id"]="different"
                if case=="duplicate":own["hand"][-1]["uid"]=cmd["uid"]
                if case=="wrongSide":own["deployField"]="normal"
                if case=="unknownMap":args["view"]["match"]["stageId"]="unknown"
                if case=="unavailable":args["unavailable"]={own["hand"][-1]["uid"]}
                if case=="uncertain":own["deployCap"]=3
                if case=="wrongTile":own["deployTiles"]={}
                c.reserve(cmd,36,**args)
                self.assertNotIn("closing", c.last_replacement or {})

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
