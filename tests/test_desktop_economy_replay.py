"""Exercise the simulator's Python preflight without starting an ONNX or device worker."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
# The simulator can live in the checkout while ArkHarness comes from a release.
sys.path[:0] = [str(BUNDLE/"tools"), str(ROOT/"tools")]
import desktop_economy_replay as replay


def packet(seconds=60, boss=False):
    pieces = [dict(uid=1, id="chess_char_1_06_a", at="9,1", d="RIGHT"),
              dict(uid=2, id="chess_char_1_10_a", at="9,2", d="RIGHT")]
    state = dict(pieces=pieces, cap=2, boss=boss, deployMap={"9,1":"melee", "9,2":"melee"})
    return dict(state=state, seconds=seconds, classes={"1":"melee", "2":"melee"}, hand=[None]*10)


def choose(request, plan, **scores):
    # Match the JSON shape consumed by executePlan in lib/joint-economy.mjs.
    result = replay.choose(request, dict(plan=plan, **scores))
    return json.loads(json.dumps(result, allow_nan=False))


class EconomyReplayTests(unittest.TestCase):
    def test_same_tile_facing_requires_withdrawal_and_redeployment(self):
        req = packet(19.1)
        req["hand"][-2:] = [37, 38]
        plan = [[1, "9,1", "LEFT"], [2, "9,2", "RIGHT"]]
        original = deepcopy((req, plan))
        answer = choose(req, plan)
        self.assertEqual(answer["kind"], "full")
        self.assertEqual(answer["plan"], plan)
        self.assertEqual(answer["info"]["selectedSteps"], 2)
        self.assertEqual(answer["steps"], [
            dict(uid=1, source=[9,1], target=None, hand_slot=7, direction=None),
            dict(uid=1, source=None, target=[9,1], hand_slot=7, direction="LEFT")])
        self.assertEqual(choose(req, plan), answer)
        self.assertEqual((req, plan), original)

    def test_two_step_deadlines_and_clock_restoration(self):
        plan = [[1, "9,1", "UP"], [2, "9,2", "RIGHT"]]
        real_clock = replay.clocks.remaining_seconds
        for boss, limit in ((False, 19.1), (True, 33.1)):
            for left in (None, -1, 0, limit-.001, limit, limit+.001):
                with self.subTest(boss=boss, left=left):
                    answer = choose(packet(left, boss), plan)
                    self.assertEqual(answer["info"]["fullReserveSec"], limit)
                    self.assertIs(replay.clocks.remaining_seconds, real_clock)
                    if left is None or left < limit:
                        self.assertEqual(answer["kind"], "skip")
                        self.assertEqual(answer["info"]["selectedSteps"], 0)
                        self.assertNotIn("steps", answer)
                        self.assertNotIn("plan", answer)
                    else:
                        self.assertEqual(answer["kind"], "full")
                        self.assertEqual(len(answer["steps"]), 2)

    def test_same_plan_is_zero_steps(self):
        answer = choose(packet(12), [[1, "9,1", "RIGHT"], [2, "9,2", "RIGHT"]])
        self.assertEqual(answer["steps"], [])
        self.assertEqual(answer["info"]["selectedSteps"], 0)
        self.assertEqual(answer["info"]["reserveSec"], 12)

    def test_swap_needs_an_empty_hand_slot_or_legal_temporary_tile(self):
        req = packet(22.2)
        plan = [[1, "9,2", "LEFT"], [2, "9,1", "RIGHT"]]
        self.assertEqual([s["hand_slot"] for s in choose(req, plan)["steps"]], [9, None, 9])
        req["hand"] = list(range(31, 41))
        req["state"]["deployMap"]["9,3"] = "ranged"
        with self.assertRaises(ValueError):
            choose(req, plan)
        req["state"]["deployMap"]["9,3"] = "melee"
        answer = choose(req, plan)
        self.assertEqual([s["target"] for s in answer["steps"]], [[9,3], [9,1], [9,2]])
        self.assertTrue(all(s["hand_slot"] is None for s in answer["steps"]))
        req["seconds"] = 22.19
        # A one-piece subset would move onto an occupied tile.
        answer = choose(req, plan, score=10, baseScore=5, shortMoves=[[[1], 11]])
        self.assertEqual(answer["kind"], "skip")

    def test_short_plan_counts_physical_steps_and_preserves_other_facing(self):
        req = packet(16)
        req["state"]["deployMap"]["9,3"] = "melee"
        plan = [[1, "9,1", "LEFT"], [2, "9,3", "UP"]]
        scores = dict(score=10, baseScore=5, shortMoves=[[[2], 9.75]])
        answer = choose(req, plan, **scores)
        self.assertEqual(answer["kind"], "short")
        self.assertEqual(answer["info"]["fullSteps"], 3)
        self.assertEqual(answer["plan"], [[1, "9,1", "RIGHT"], [2, "9,3", "UP"]])
        self.assertEqual(answer["steps"], [
            dict(uid=2, source=[9,2], target=[9,3], hand_slot=None, direction="UP")])
        req["seconds"] = 15.999
        self.assertEqual(choose(req, plan, **scores)["kind"], "skip")
        req["seconds"] = 22.2
        self.assertEqual(choose(req, plan, **scores)["kind"], "full")
        req.update(seconds=35)
        req["state"]["boss"] = True
        self.assertEqual(choose(req, plan, **scores)["kind"], "skip")

    def test_invalid_boards_and_targets_fail_preflight_and_restore_clock(self):
        real_clock = replay.clocks.remaining_seconds
        for change in (
                lambda p, t: p["state"]["pieces"].clear(),
                lambda p, t: p["state"]["pieces"][0].update(kind="token"),
                lambda p, t: p["state"]["pieces"][0].update(uid=2),
                lambda p, t: p["state"]["pieces"][0].update(at="9,2"),
                lambda p, t: p["classes"].update({"1":"high"}),
                lambda p, t: t.pop(),
                lambda p, t: t.append([1, "9,2", "LEFT"]),
                lambda p, t: t[0].__setitem__(1, "9,2"),
                lambda p, t: t[0].__setitem__(1, "9,9"),
                lambda p, t: t[0].__setitem__(2, "UNKNOWN")):
            req = packet()
            plan = [[1, "9,1", "UP"], [2, "9,2", "RIGHT"]]
            change(req, plan)
            with self.subTest(packet=req, plan=plan):
                with self.assertRaises(ValueError):
                    choose(req, plan)
                self.assertIs(replay.clocks.remaining_seconds, real_clock)

    def test_recorded_round_six_matches_five_individual_receipts(self):
        archive = ROOT/"runs/desktop/joint034-live-01-c/live/alpha-ark/game00/decisions.jsonl"
        if not archive.exists():
            self.skipTest("Joint 034 R6 archive unavailable")
        row = next(r for r in map(json.loads, archive.read_text("utf8").splitlines())
                   if r.get("round") == 6 and r.get("action") == "end")
        own, layout = row["state"]["self"], row["result"]["layout"]
        pieces = [dict(uid=p["uid"], id=p["id"], at=f"{p['row']},{p['col']}", d=p["dir"]) for p in own["board"]]
        classes = {str(p["uid"]): "ranged" if p["id"] in ("chess_char_3_09_a", "chess_char_2_20_a")
                   else "melee" for p in pieces}
        state = dict(pieces=pieces, boss=False, deployMap=own["deployTiles"], cap=own["deployCap"])
        req = dict(state=state, hand=[p and p["uid"] for p in own["hand"]], classes=classes,
                   seconds=row["result"]["layoutTiming"]["leftSec"])
        # Replay only the selected target. The unselected full plan is not in the log.
        plan = [[p["uid"], ",".join(map(str, p["to"])), p["dir"]] for p in layout["board"]]
        expected = []
        for action in layout["actions"]:
            op, receipt = action["op"], action["receipt"]
            tile = [receipt["row"], receipt["col"]]
            source = tile if op == "bench" else None
            if op == "move":
                source = [receipt["fromRow"], receipt["fromCol"]]
            expected.append(dict(uid=action["uid"], source=source, target=None if op == "bench" else tile,
                                 hand_slot=receipt.get("handSlot"), direction=receipt.get("facing")))
        self.assertEqual(len(expected), 5)
        self.assertEqual(choose(req, plan)["steps"], expected)


if __name__ == "__main__":
    unittest.main()
