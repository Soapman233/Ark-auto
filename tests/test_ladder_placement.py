"""Offline only. Replay recorded prep rows without importing the live worker."""
import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ladder_placement import guard_placement


KIT = Path(__file__).resolve().parents[1] / ".runtime/ark-full/ArkHarness"
N17 = KIT / "logs/live/strong/game01/decisions.jsonl"
DATA = KIT / "engines/newsim-lifted/data/versions/act3autochess-v3_1_1"


def move(uid, col):
    return dict(name="move", uid=uid, to=dict(area="board", row=9, col=col), dir="RIGHT")


def card(uid, name="unit", **props):
    return dict(uid=uid, id=name, kind="chess", **props)


class FakeLive:
    def __init__(self):
        self.backend = NS(capabilities=NS(adapter="strong"))
        self.state = NS(game=1, round=12, dirty_areas=set(), move_history=[])
        self.records = {"unit": dict(name="甲", position="MELEE", tier=1),
                        "ranged": dict(name="乙", position="RANGED", tier=4)}
        self.gd = NS(chess=self.records.get, boss_round=14, hidden_round=15)
        self.stages = {"s": {"deployTiles": {"normal": {
            "melee": [[9, 3], [9, 4], [9, 5]], "rangedOnly": [[9, 6]],
            "changedByDevices": [[9, 7]]}}}}
        self.calibration = {"stageId": "s", "views": {
            name: {"groundCenters": [[9, c, 0, 0] for c in range(3, 8)]}
            for name in ("normal", "drag")}}
        self.own = dict(deployCap=2, deployCount=1, canReady=True,
                        board=[card(1, row=9, col=3, dir="RIGHT")], hand=[None, card(2)])
        self.model_state = {"self": self.own, "match": {"stageId": "s", "round": 12}}
        self.left, self.source = 60, None
        self.proposal = {"name": "ready"}
        self.sync()

    def sync(self):
        board = {f"{p['row']},{p['col']}": NS(**p) for p in self.own["board"]}
        hand = [NS(**p) if p else None for p in self.own["hand"]]
        self.track = NS(board=board, hand=hand, move_position=self.position,
                        deployed_chess_count=lambda: sum(p.kind == "chess" for p in board.values()))

    def position(self):
        return dict(board={k: [p.uid, p.dir] for k, p in self.track.board.items()},
                    hand=[[p.uid, 1] if p else None for p in self.track.hand],
                    temp=[[p["uid"], 1] if p else None for p in self.own.get("temp", [])])

    def remaining_seconds(self):
        return self.left

    def board_calibration(self, stage):
        return self.calibration

    @guard_placement
    def io_decide(self):
        self.command = self.proposal
        verb = self.command["name"]
        self.row = dict(command=self.command, action=verb, actionId=0, decisionSource=self.source)
        self.row["legal"] = getattr(self, "legal", [])
        self.facts = dict(command=verb, moveVisits=0)
        if verb in ("move", "g.move"):
            self.row["actionId"] = 200
            self._move_request = dict(round=self.state.round, position=self.position(),
                                      uid=self.command["uid"], to=self.command["to"],
                                      dir=self.command.get("dir"))
            self.facts["moveVisits"] = self.state.move_history.count(self._move_request)
        else:
            self.state.move_history.clear()

    def apply_fill(self):
        dest = self.command["to"]
        idx = next(i for i, p in enumerate(self.own["hand"]) if p and p["uid"] == self.command["uid"])
        p, self.own["hand"][idx] = self.own["hand"][idx], None
        self.own["board"].append(dict(p, row=dest["row"], col=dest["col"], dir=self.command["dir"]))
        self.own["deployCount"] += 1
        self.state.move_history.append(self._move_request)
        self.sync()


class PlacementTests(unittest.TestCase):
    def recorded(self, game, rnd, sell=None):
        path=N17.parent.parent/game/"decisions.jsonl"
        if not path.is_file():
            self.skipTest("local recorded game not found")
        rows=[json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
        last=[r for r in rows if r.get("round")==rnd and r["decision"]=="prep"
              and (not sell or r["command"]==dict(name="sell",uid=sell))][-1]
        def read(p):
            return json.loads(p.read_text(encoding="utf-8-sig"))
        live=FakeLive()
        live.state.round=rnd
        live.model_state=last["state"]
        live.own=live.model_state["self"]
        live.proposal, live.legal=last["command"],last["legal"]
        live.sync()
        live.records=read(DATA/"chess.json")
        live.gd.chess=live.records.get
        live.stages=read(DATA/"stages.json")
        stage=live.model_state["match"]["stageId"]
        board=read(KIT/"calib"/f"board.{stage.split('_')[-1]}.json")
        geo=read(KIT/"calib"/board["groundGeometry"])
        for view in ("normal","drag"):
            board["views"][view]["groundCenters"]=geo["views"][view]["groundCenters"]
        live.calibration=board
        return live

    def test_sixth_on_recorded_defeats(self):
        for game,rnd,sell in [('game03',12,None),('game03',13,None),('game04',11,None),('game04',12,36)]:
            with self.subTest(game=game,rnd=rnd):
                live=self.recorded(game,rnd,sell)
                live.io_decide()
                self.assertEqual(live.row.get("placementGuard"),"restore_six")
                target=live.command['to']
                old=live.track.board[f"{target['row']},{target['col']}"]
                self.assertFalse(old.items)
                self.assertFalse(live.records[old.id]['isGolden'])
                self.assertEqual(live.command['dir'],old.dir)
                if sell:
                    self.assertEqual(live.command['uid'],sell)
                live.io_decide()
                self.assertIs(live.command,live.proposal)

    def test_no_replacement_if_risky(self):
        for mode in ("already_six","dirty","short","equipped","illegal","stale"):
            live=self.recorded("game03",12)
            if mode=="already_six":
                for b in live.own['bonds']:
                    if b['bondId']=='lethaniaShip': b['count']=6
            if mode=="dirty": live.state.dirty_areas={'board'}
            if mode=="short": live.left=23
            if mode=="equipped":
                for p in live.own['board']: p['items']=[{}]
            if mode=="illegal": live.legal=[]
            if mode=="stale": live.own['board'][0]['uid']=-1
            live.io_decide()
            self.assertIs(live.command,live.proposal)

    def test_cycle_then_fill_and_ready(self):
        live = FakeLive()
        live.proposal = move(1, 4)
        live.io_decide()
        self.assertIs(live.command, live.proposal)
        live.state.move_history.extend([live._move_request] * 2)
        live.io_decide()
        self.assertEqual(live.command, move(2, 4))
        self.assertEqual(live.row["proposedCommand"], live.proposal)
        self.assertEqual(live.facts, {"command": "move", "moveVisits": 0})
        self.assertEqual((live.row["action"], live.action, live._move_request["uid"]), ("g.move", 200, 2))
        live.apply_fill()
        live.io_decide()
        self.assertEqual((live.command["name"], live.row["placementGuard"]), ("ready", "filled"))

    def test_failed_move_never_repeats_and_resets_next_round(self):
        live = FakeLive()
        live.io_decide()
        self.assertEqual(live.command, move(2, 4))
        live.proposal = move(1, 5)
        for _ in range(3):
            live.io_decide()
            self.assertEqual((live.command["name"], live.row["placementGuard"]), ("ready", "no_progress"))
        live.state.round = live.model_state["match"]["round"] = 13
        live.proposal = {"name": "ready"}
        live.io_decide()
        self.assertEqual(live.command, move(2, 4))

    def test_bounded_two_fills(self):
        live = FakeLive()
        live.own.update(deployCap=4, hand=[card(2), card(3), card(4, "ranged")])
        live.sync()
        for uid in (4, 2):
            live.io_decide()
            self.assertEqual(live.command["uid"], uid)
            live.apply_fill()
        live.io_decide()
        self.assertEqual(live.command["name"], "ready")

    def test_occupied_token_and_unavailable_tiles(self):
        live = FakeLive()
        live.own["board"].append(dict(uid=5, kind="token", id="pet", row=9, col=4, dir="LEFT"))
        live.sync()
        live.calibration["views"]["drag"]["groundCenters"].pop(2)  # 9,5 is uncalibrated.
        live.io_decide()
        self.assertEqual(live.command["name"], "ready")  # 9,6 is high, 9,7 is mutable.
        live.own["hand"][1] = card(2, "ranged")
        live.sync()
        live.io_decide()
        self.assertEqual(live.command, move(2, 6))

    def test_rejects_unknown_cost_multi_tile_and_stale_state(self):
        for change in (
            lambda l: l.records["unit"].update(deployCost=2),
            lambda l: l.own["board"][0].update(occupiedTiles=[[9, 4]]),
            lambda l: l.own["hand"][1].update(deploySlots=2),
            lambda l: l.own["hand"][1].update(uid=44),
            lambda l: l.own.update(deployCount=2, deployCap=3),
            lambda l: l.own.update(canReady=False),
            lambda l: l.calibration.update(stageId="other"),
            lambda l: l.own.update(deployTiles={"9,6": "ranged"}),
            lambda l: l.state.dirty_areas.add("board"),
            lambda l: setattr(l, "observed", {"self": dict(l.own, deployCount=2)}),
            lambda l: setattr(l.state, "pending_action", {"action": "layout"}),
            lambda l: setattr(l.track, "guessed", ["operator"]),
            lambda l: setattr(l, "legal", ["ready"]),
            lambda l: l.records.clear(),
            lambda l: l.records["unit"].update(tokens=["summon"]),
        ):
            with self.subTest(line=change.__code__.co_firstlineno):
                live = FakeLive()
                change(live)
                live.io_decide()
                self.assertIs(live.command, live.proposal)

    def test_clock_and_ordinary_actions(self):
        for name, left, source in [("ready", 14, None), ("ready", 42, "clock"),
                                   ("buy", 45, None), ("end", 80, None)]:
            live = FakeLive()
            live.proposal, live.left, live.source = {"name": name}, left, source
            live.io_decide()
            self.assertIs(live.command, live.proposal)
        live = FakeLive()
        live.remaining_seconds = iter((14.001, 13.999)).__next__
        live.io_decide()
        self.assertIs(live.command, live.proposal)

    def test_alpha_and_leader_mirroring(self):
        live = FakeLive()
        live.backend.capabilities.adapter = "alpha-ark"
        live.left = None
        live.state.round = live.model_state["match"]["round"] = 14
        live.calibration["deployField"] = "bossRight"
        live.stages["s"]["deployTiles"]["bossRight"] = {"melee": [[2, 16]], "rangedOnly": []}
        live.own.update(deployField="bossRight", deployTiles={"9,4": "melee"})
        live.io_decide()
        self.assertEqual(live.command, move(2, 4))
        self.assertEqual(live.row["action"], "move")
        live.proposal = {"name": "end"}
        live.io_decide()
        self.assertIs(live.command, live.proposal)

    def test_empty_board_cannot_start_without_a_legal_move(self):
        live = FakeLive()
        live.own.update(deployCount=0, board=[], hand=[None])
        live.sync()
        with self.assertRaisesRegex(RuntimeError, "空阵容"):
            live.io_decide()

    @unittest.skipUnless(N17.is_file(), "optional local N17 replay")
    def test_n17_recorded_cycle(self):
        def read(path):
            return json.loads(path.read_text(encoding="utf-8-sig"))

        rows = [json.loads(line) for line in N17.read_text(encoding="utf-8-sig").splitlines() if line]
        index = next(i for i, row in enumerate(rows) if row.get("decision") == "move cycle"
                     and row.get("round") == 12)
        sequence = [row for row in rows[:index+1] if row.get("round") == 12 and row.get("command")][-7:]
        stage = sequence[0]["state"]["match"]["stageId"]
        board = read(KIT / "calib" / f"board.{stage.split('_')[-1]}.json")
        geometry = read(KIT / "calib" / board["groundGeometry"])
        for view in ("normal", "drag"):
            board["views"][view]["groundCenters"] = geometry["views"][view]["groundCenters"]
        catalog, stages = read(DATA / "chess.json"), read(DATA / "stages.json")
        # Replay the original six moves in order and compare the first closed
        # loop to the original framework's later moveVisits=2 cut-off.
        history, intercepted = [], []
        for i, row in enumerate(sequence):
            live = FakeLive()
            live.model_state = deepcopy(row["state"])
            live.own = live.model_state["self"]
            live.sync()
            live.gd.chess, live.stages, live.calibration = catalog.get, stages, board
            live.proposal = row.get("proposedCommand", row["command"])
            live.legal = row.get("legal")
            live.observed = {"self": live.own}
            live.left = row["timeLeftSec"]
            live.state.move_history = history.copy()
            history.append(dict(round=12, position=live.position(), uid=live.proposal["uid"],
                                to=live.proposal["to"], dir=live.proposal["dir"]))
            live.io_decide()
            if live.command != live.proposal:
                intercepted.append(i)
                self.assertEqual(live.row["placementGuard"], "cycle")
                self.assertEqual(live.command, dict(name="move", uid=33, dir="RIGHT",
                                                    to=dict(area="board", row=11, col=3)))
                self.assertNotIn("11,3", live.track.board)
                live.apply_fill()
                self.assertEqual(live.track.deployed_chess_count(), 8)
                live.io_decide()
                self.assertEqual(live.command["name"], "ready")
        self.assertEqual((intercepted[0], intercepted[-1]), (3, 6))


if __name__ == "__main__":
    unittest.main()
