"""Synthetic fixtures only, independent of device, game assets and native code."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
from ark_summon_bridge import bridge


OWNER = "chess_char_3_14_a"
WOLF = "token_10028_vigil_wolf"
CLEAR = {(11, 4), (9, 5), (10, 6), (11, 6), (12, 6), (9, 3), (10, 3)}
PREFIX = [[1, "11,6", "DOWN"], [2, "10,6", "RIGHT"], [1, "11,4", "RIGHT"]]


def fixture():
    item = dict(u=5, k="item", id="chess_item_2_04_e_a")
    board = [["11,4", dict(u=1, k="chess", id=OWNER, d="DOWN", it=[item])],
             ["9,5", dict(u=2, k="token", id=WOLF, n=1, o=1, d="RIGHT")],
             ["9,3", dict(u=3, k="chess", id="chess_char_5_06_a", d="RIGHT")],
             ["10,3", dict(u=4, k="chess", id="chess_char_5_15_a", d="UP")]]
    state = dict(stage="act3autochess_m02", round=12, boss=False, hidden=False,
                 tempDue=[], commandMarks=[], board=board, uidSeq=20, cap=3,
                 hand=[dict(u=i, k="chess", id="chess_char_1_01_a") for i in range(11, 21)],
                 temp=[None]*4+[dict(item, u=6)], econLinks=[[3, 4]])
    plan = [[1, "11,4", "RIGHT"], [2, "10,6", "RIGHT"], [3, "10,3", "LEFT"], [4, "9,3", "UP"]]
    return state, plan


def legal(rows):
    # Forward range 0..3, sideways one tile. Reject missing pieces and overlap.
    if len(rows) != 4 or len({p[1] for p in rows}) != 4:
        return False
    current = {u:(tuple(map(int, pos.split(","))), d) for u, pos, d, *_ in rows}
    (r, c), facing = current[1]
    (i, j), _ = current[2]
    dr, dc = i-r, j-c
    side, front = {"UP":(-dc, dr), "DOWN":(dc, -dr),
                   "RIGHT":(dr, dc), "LEFT":(-dr, -dc)}[facing]
    return abs(side) <= 1 and 0 <= front <= 3


def solve(state, plan, clear=CLEAR, check=legal):
    return bridge(state, plan, clear_tiles=clear, legal=check)


class SummonBridgeTests(unittest.TestCase):
    def test_three_steps_only_preserve_inventory_and_other_moves(self):
        state, plan = fixture()
        copy = deepcopy((state, plan))
        seen = []
        def inspect(rows):
            self.assertIs(type(rows), tuple)
            self.assertTrue(all(type(p) is tuple and len(p) == 6 for p in rows))
            self.assertEqual({p[0] for p in rows}, {1, 2, 3, 4})
            self.assertEqual(rows[1][3:], ("token", WOLF, 1))
            seen.append(rows)
            return legal(rows)
        route = solve(state, plan, check=inspect)
        self.assertEqual(route, PREFIX)
        self.assertEqual((state, plan), copy)
        self.assertFalse(legal(seen[2]))  # in-place rotation first
        self.assertFalse(legal(seen[3]))  # direct summon move first
        board = {p[0]:p for p in seen[0]}
        for uid, dst, direction in route:
            self.assertNotIn(dst, {p[1] for p in board.values()})
            board[uid] = (uid, dst, direction, *board[uid][3:])
            self.assertTrue(legal(tuple(board.values())))
        self.assertEqual(tuple(board.values()), seen[-1])
        self.assertEqual(board[3][1], "9,3")  # independent swap not executed
        self.assertEqual(board[4][1], "10,3")
        route[0][0] = 999
        self.assertEqual((state, plan), copy)
        self.assertEqual(solve(state, list(reversed(plan))), PREFIX)

    def test_occupied_blind_or_unavailable_spare(self):
        state, plan = fixture()
        alt = solve(state, plan, CLEAR-{(11, 6)})
        self.assertEqual(alt[0], [1, "12,6", "DOWN"])
        self.assertEqual(solve(state, plan, CLEAR-{(11, 6), (12, 6)}), [])
        for cell in ((9, 5), (11, 4), (10, 6), (9, 3)):
            self.assertEqual(solve(state, plan, CLEAR-{cell}), [])
        self.assertEqual(solve(state, plan, CLEAR | {(True, 5)}), [])
        state["board"][2][0] = "11,6"
        self.assertEqual(solve(state, plan)[0][1], "12,6")
        state, plan = fixture()
        plan[2][1] = "11,6"
        self.assertEqual(solve(state, plan)[0][1], "12,6")

    def test_undefined_or_faulty_checker_cannot_enable_a_move(self):
        state, plan = fixture()
        for answer in (True, False, None, 0, 1, "yes"):
            self.assertEqual(solve(state, plan, check=lambda _:answer), [])
        def corrupt(rows):
            rows[0][1] = "10,6"
        self.assertEqual(solve(state, plan, check=corrupt), [])
        def unavailable(rows):
            raise OSError("missing map")
        self.assertEqual(solve(state, plan, check=unavailable), [])
        for fail in range(1, 8):
            calls = []
            def missing(rows):
                calls.append(rows)
                return None if len(calls) == fail else legal(rows)
            self.assertEqual(solve(state, plan, check=missing), [])
        self.assertEqual((state, plan), fixture())

    def test_each_intermediate_and_original_goal_must_be_legal(self):
        args = fixture()
        for kind in ("initial", "full", "both", "second", "final"):
            def reject(rows):
                u, w, other = rows[:3]
                return legal(rows) and not {
                    "initial": u[1:3] == ("11,4", "DOWN") and w[1] == "9,5",
                    "full": other[1] == "10,3",
                    "both": u[1] != "11,4",
                    "second": u[1] != "11,4" and w[1] == "10,6",
                    "final": u[1:3] == ("11,4", "RIGHT") and w[1] == "10,6" and other[1] == "9,3",
                }[kind]
            self.assertEqual(solve(*args, check=reject), [])
        for direct in ("owner", "summon"):
            def simple(rows):
                owner, token = rows[:2]
                return legal(rows) or (owner[2] == "RIGHT" if direct == "owner" else token[1] == "10,6")
            self.assertEqual(solve(*args, check=simple), [])

    def test_only_unambiguous_single_owner_and_token(self):
        for key, value in (("o", True), ("o", 3), ("u", 1), ("id", "token_other"),
                           ("k", "item"), ("d", None), ("n", 2), ("n", True), ("it", [{}])):
            state, plan = fixture()
            state["board"][1][1][key] = value
            self.assertEqual(solve(state, plan), [])
        state, plan = fixture()
        state["board"].append(["12,6", dict(state["board"][1][1], u=7)])
        plan.append([7, "12,6", "RIGHT"])
        self.assertEqual(solve(state, plan), [])

    def test_no_free_slot_hidden_round_alias_or_pending_inventory(self):
        for key, val in (("commandMarks", [{}]), ("tempDue", [2]), ("round", 14),
                         ("boss", True), ("hidden", True), ("uidSeq", 19), ("cap", 2),
                         ("stage", "act3autochess_m07"),
                         ("econLinks", [[1, 4]]), ("econLinks", [[3, 99]]),
                         ("hand", [None]*10), ("temp", [None]*4)):
            state, plan = fixture()
            state[key] = val
            self.assertEqual(solve(state, plan), [])
        for zone, index in (("hand", 0), ("temp", 4)):
            state, plan = fixture()
            state[zone][index]["u"] = 5  # alias with owner's equipped item
            self.assertEqual(solve(state, plan), [])
        state, plan = fixture()
        state["board"][0][1]["it"][0]["u"] = True
        self.assertEqual(solve(state, plan), [])

    def test_malformed_or_unrelated_plan_cannot_trigger(self):
        for i, j, value in ((0, 0, True), (0, 1, "12,6"), (0, 2, "DOWN"), (1, 1, "9,3"),
                            (1, 1, "9,5"), (1, 2, "UNKNOWN"), (2, 0, 9), (2, 1, "11,4")):
            state, plan = fixture()
            plan[i][j] = value
            self.assertEqual(solve(state, plan), [])
        state, plan = fixture()
        for broken in (None, plan[:-1], plan+[plan[0]], plan[:-1]+[None]):
            self.assertEqual(solve(state, broken), [])
        for key in state:
            self.assertEqual(solve({k:v for k,v in state.items() if k != key}, plan), [])


if __name__ == "__main__":
    unittest.main()
