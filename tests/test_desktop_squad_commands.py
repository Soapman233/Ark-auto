"""No device imports. Exercise the extracted AlphaArk decoder and layout planner."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import squad_commands as commands


def roster():
    return {
        "hand": [11] + [None] * 9, "temp": [None] * 5, "cap": 2,
        "board": [{"uid": 12, "row": 10, "col": 5, "dir": "RIGHT"},
                  {"uid": 13, "row": 11, "col": 6, "dir": "UP"}],
        "pieces": [{"uid": 11, "kind": "chess", "id": "chess_char_5_06_a"},
                   {"uid": 12, "kind": "chess", "id": "chess_char_5_16_a"},
                   {"uid": 13, "kind": "chess", "id": "chess_char_6_20_a"}],
        "tiles": {"10,5": "melee", "11,6": "melee", "10,6": "melee", "11,7": "ranged"},
    }


def clear():
    return {"kind": "clear", "uid": 11, "out": 12, "free": 9, "row": 10, "col": 5, "dir": "DOWN"}


def fixture(take):
    x = [0] * len(commands.desktop_specialist.SQUAD_FEATURES)
    x[0], x[4], x[5], x[11], x[26] = 12, 9, 2, 1, 1
    pair = {"base": {"kind": "end"}, "candidate": clear(), "own": roster()}
    first = {"kind": "clear", "x": x, "name": "佩佩", "r": 12, "command": pair}
    base = {"first": None, "changes": [], "opening": {"stage": "act3autochess_m01"}}
    changes = [{**clear(), "step": 25, "r": 12, "name": "佩佩"},
               {"kind": "field", "afterClear": True, "uid": 11, "step": 26, "r": 12}]
    full = {**base, "first": first, "changes": changes}
    selected = deepcopy(full if take else {**base, "first": first})
    return {"seed": 1, "id": "court", "out": {"full": full, "base": base, "learned": selected}}


def decide(take):
    class Session:
        def probe(self, style, x):
            return {"take": take, "score": 1.0 if take else -1.0}
    return Session()


class CommandTests(unittest.TestCase):
    def test_right_boss_uses_shared_geometry(self):
        shared = commands.geometry('board.m02.bossRight.json')
        stage = commands.geometry('board.m10.bossRight.json')
        self.assertEqual(stage['stageId'], 'act3autochess_m10')
        self.assertEqual(stage['views']['drag']['groundCenters'], shared['views']['drag']['groundCenters'])

    def run_command(self, action, own=None, rnd=12):
        return commands.command(action, own or roster(), "act3autochess_m01", rnd)

    def test_two_moves_and_no_mutation(self):
        own = roster()
        result = self.run_command(clear(), own)
        self.assertEqual([s["uid"] for s in result["steps"]], [12, 11])
        self.assertEqual([s["hand_slot"] for s in result["steps"]], [9, 0])
        self.assertEqual(result["steps"][1]["direction"], "DOWN")
        self.assertEqual(own, roster())

    def test_failed_withdrawal(self):
        for patch in ({"free": 1}, {"free": 0}, {"out": 13}, {"uid": 13}, {"uid": 1}, {"dir": None}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.run_command({**clear(), **patch})
        own = roster()
        own["temp"].append(999)
        with self.assertRaisesRegex(ValueError, "overflow"):
            self.run_command(clear(), own)

    def test_diy_profile_must_be_known_and_local_to_the_ledger(self):
        own = roster()
        slot = own["pieces"][2]
        slot["id"] = "chess_char_5_diy1_a"
        with self.assertRaisesRegex(ValueError, "unresolved"):
            self.run_command(clear(), own)
        slot["resolved"] = {"name": "测试干员", "position": "MELEE"}
        self.assertEqual(self.run_command(clear(), own)["name"], "clear")
        self.assertIsNone(commands.catalog().chess(slot["id"])["position"])

    def test_boss_rotation_and_relocation(self):
        aim = {"kind": "aim", "uid": 12, "row": 10, "col": 5, "dir": "UP"}
        rotate = self.run_command(aim, rnd=15)["steps"]
        self.assertEqual(len(rotate), 2)
        self.assertEqual(rotate[0]["source"], rotate[-1]["target"])
        shift = self.run_command({**aim, "col": 6}, rnd=14)["steps"]
        self.assertEqual(len(shift), 1)
        self.assertEqual(shift[0]["target"], (10, 6))
        for row, col in [(11, 6), (11, 7), (10, 2)]:
            with self.subTest(tile=(row, col)), self.assertRaises(ValueError):
                self.run_command({**aim, "row": row, "col": col})

    def test_economic_commands(self):
        self.assertEqual(self.run_command({"kind": "offer", "idx": 1})["name"], "reward")
        self.assertEqual(self.run_command({"kind": "buy", "idx": 0})["slot"], 0)
        # SELL starts at 14, then 10 hand slots and 5 equipment slots.
        self.assertEqual(self.run_command({"kind": "sell", "uid": 13})["actionId"], 29)
        self.assertEqual(self.run_command({"kind": "bench", "uid": 12})["to"]["idx"], 9)
        for invalid in ({"kind": "link"}, {"kind": "buy", "idx": -1}, {"kind": "sell", "uid": 345}):
            with self.subTest(action=invalid), self.assertRaises(ValueError):
                self.run_command(invalid)

    def test_field_needs_capacity_and_legal_empty_tile(self):
        place = {"kind": "field", "uid": 11, "to": {"area": "board", "row": 10, "col": 6}}
        with self.assertRaises(ValueError):
            self.run_command(place)
        own = {**roster(), "cap": 3}
        self.assertEqual(self.run_command(place, own)["name"], "move")
        for dest in (None, {"area": "board", "row": 10, "col": 5}, {"area": "board", "row": 11, "col": 7}):
            with self.subTest(dest=dest), self.assertRaises(ValueError):
                self.run_command({**place, "to": dest}, own)

    def test_selected_command_and_rejection(self):
        self.assertEqual(commands.review(fixture(True), decide(True))["command"]["name"], "clear")
        self.assertEqual(commands.review(fixture(False), decide(False))["command"]["name"], "end")
        with self.assertRaisesRegex(ValueError, "selected path"):
            commands.review(fixture(True), decide(False))
        with self.assertRaisesRegex(ValueError, "selected path"):
            commands.review(fixture(False), commands.desktop_specialist.OfflineSpecialist())

    def test_resolved_supplement_cannot_change_first_choice(self):
        row = fixture(True)
        for k in ("full", "learned"):
            row["out"][k]["first"]["command"]["own"]["pieces"][2]["id"] = "chess_char_5_diy1_a"
        extra = {"originalSha256": "sum", "first": deepcopy(row["out"]["full"]["first"])}
        extra["first"]["command"]["own"]["pieces"][2]["resolved"] = {"name": "测试干员", "position": "RANGED"}
        with self.assertRaisesRegex(ValueError, "digest"):
            commands.review(row, decide(True), extra, "other")
        self.assertTrue(commands.review(row, decide(True), extra, "sum")["take"])
        extra["first"]["x"][0] += 1
        with self.assertRaisesRegex(ValueError, "changes"):
            commands.review(row, decide(True), extra, "sum")

    def test_malformed_trajectory(self):
        row = fixture(False)
        row["out"]["full"]["changes"][1]["uid"] = 12
        with self.assertRaisesRegex(ValueError, "followup"):
            commands.review(row, decide(False))
        row = fixture(False)
        for k in ("full", "learned"):
            del row["out"][k]["first"]["command"]
        with self.assertRaisesRegex(ValueError, "first.command"):
            commands.review(row, decide(False))


if __name__ == "__main__":
    unittest.main()
