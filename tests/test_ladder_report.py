"""Read-only report fixtures. No device, running harness or live logs used."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools import ladder_report as report


def event(rnd, kind, **fields):
    return {"decision": kind, "round": rnd, **fields}


def ready(rnd, ms):
    return event(rnd, "starting battle", result={"activePrepMs": ms})


class LadderReport(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        config = self.root/report.CONFIG
        config.parent.mkdir(parents=True)
        modes = {}
        for i, key in enumerate(report.MODES):
            rounds = {"1": {"prepTime": 65}, "8": {"prepTime": 105}}
            if i:
                rounds["15"] = {"prepTime": 195 if i == 1 else 215}
            modes[key] = {"name": "模拟"+str(i), "rounds": rounds}
        config.write_text(json.dumps({"modes": modes}), encoding="utf8")

    def game(self, i, level, rows, tail="", *, model="alpha-ark", started=None):
        folder = self.root/report.SOURCES[model]/f"game{i:02d}"
        folder.mkdir(parents=True)
        start = {"decision": "match start", "t": started, "action": {"mode": f"mode_single_{level}"}}
        text = "".join(json.dumps(r)+"\n" for r in [start, *rows])
        (folder/"decisions.jsonl").write_text(text+tail, encoding="utf8")
        return folder

    def test_operation_intervals_exclude_stops_and_ready(self):
        self.game(0, 17, [
            event(1, "prep start", t=4), event(1, "prep", t=5), event(1, "prep", t=6.5),
            event(1, "prep"), event(1, "prep", t=12), ready(1, 9000), event(1, "prep", t=18),
            event(8, "prep start", t=21), event(8, "prep", t=22), event(8, "stop", t=24),
            event(8, "prep", t=26), ready(8, 6000)])
        result = report.build_report(self.root)
        self.assertEqual(result["summary"]["prepGapMs"], report.stats([1500]))
        self.assertIn("整备操作间隔", report.render(result))

    def test_long_gaps_group_only_intervening_events(self):
        self.game(0, 17, [
            event(1, "prep start", t=1), event(1, "holdings refresh"), event(1, "prep", t=2),
            event(1, "prep", t=7), event(1, "recruitment reward"), event(1, "holdings refresh"),
            event(1, "prep", t=16), event(1, "prep", t=22), ready(1, 23000)])
        result = report.build_report(self.root)["summary"]
        self.assertEqual(result["longGaps"], {"count": 2, "refresh": 1, "both": 1})
        self.assertEqual(result["regularGapMs"], report.stats([5000, 6000]))

    def test_profile_counters_and_legacy_rounds(self):
        self.game(0, 17, [
            event(1, "prep start", result={"inventory":{"handFrameSlots":7}}),
            event(1, "holdings refresh", result={"inventory":{"rackFrameSlots":4,"recruitments":2}}),
            event(1, "prep", placementGuard="cycle", command={"name":"move"}),
            event(1, "starting battle", result={"activePrepMs":8200, "performance":{
                "profile":"lean","sameFrameHits":18,"skippedLayoutPng":3,"savedLayoutPng":1}}),
            event(8, "prep start"), ready(8, 4500)])
        data = report.build_report(self.root)
        one, two = data["games"][0]["rounds"]
        self.assertIsNone(two["profileStats"])
        self.assertEqual(one["profileStats"]["rewardBatches"],1)
        self.assertEqual(one["profileStats"]["fills"],1)
        self.assertIn("| AlphaArk | lean | 1 | 8.20 / 8.20 | 18 | 7 / 4 | 1 | 1 | 3 |", report.render(data))

    def test_settlement_only_and_scope(self):
        victory = event(15, "match end", result={"outcome": "completed", "passedRounds": 15})
        defeat = event(8, "match end", result={"outcome": "interrupted", "passedRounds": 7})
        self.game(0, 15, [victory])
        self.game(1, 16, [event(8, "prep start"), defeat])
        self.game(2, 16, [victory, victory])
        self.game(3, 17, [ready(15, 14000), event(15, "match end", result={"passedRounds": 15})])
        self.game(4, 18, [event(1, "prep start"), {"decision": "stop"}])
        data = report.build_report(self.root)
        self.assertEqual([g["level"] for g in data["games"]], [16, 16, 17, 18])
        self.assertEqual(data["levels"]["16"]["wins"], 1)
        self.assertEqual(data["levels"]["16"]["losses"], 1)
        self.assertEqual(data["games"][0]["passedRounds"], 7)
        self.assertEqual(data["summary"]["unconfirmed"], 2)
        self.assertEqual(data["summary"]["stops"], 1)

    def test_ignore_partial_and_restarted_timer(self):
        self.game(0, 16, [event(1, "prep start", t=1), {"decision": "stop"},
                          event(1, "holdings refresh", t=215), ready(1, 12440),
                          event(2, "prep start", t=3), event(2, "prep", t=35), ready(2, 9000),
                          event(3, "prep cutoff"), ready(4, 34000),
                          event(5, "prep start"), event(5, "reconnect"), ready(5, 25000)])
        game = report.build_report(self.root)["games"][0]
        self.assertEqual(game["activePrepMs"]["count"], 0)
        self.assertEqual(game["rounds"][0]["activePrepMs"], 12440)
        self.assertEqual(game["stops"], 1)
        self.assertEqual(game["cutoffs"], 1)
        for row in game["rounds"]:
            self.assertFalse(row["comparable"])
            self.assertTrue(row["excludedReasons"])
            self.assertTrue(all(x["remainingMs"] is None for x in row["budgets"].values()))

    def test_action_counts_and_per_mode_budgets(self):
        self.game(0, 20, [event(8, "prep start", result={"scanMs": 5000}),
                          event(8, "prep", actionId=1, inferMs=30, alphaArk={"action": {"kind": "refresh"}}),
                          event(8, "deployment"), event(8, "holdings refresh", result={"scanMs": 30}),
                          ready(8, 127337), event(8, "prep", actionId=0, action="end", inferMs=50,
                                                 result={"layout": {"totalMs": 10000}}),
                          event(15, "prep start"), ready(15, 213000)])
        data = report.build_report(self.root)
        group = data["games"][0]
        self.assertEqual(group["inferMs"]["median"], 40)
        self.assertEqual(group["inferMs"]["p95"], 50)
        self.assertEqual(group["actionCount"], 2)
        self.assertEqual(group["rounds"][0]["scanMs"], 5030)
        self.assertEqual(group["rounds"][0]["layoutMs"], 10000)
        self.assertEqual(group["rounds"][0]["actionKinds"]["refresh"], 1)
        budget = data["summary"]["budgets"]
        self.assertEqual(budget["mode_multi_funny"]["count"], 1)
        self.assertEqual(budget["mode_multi_normal"]["over"], 2)
        self.assertEqual(budget["mode_multi_hard"]["tight"], 1)
        self.assertEqual(budget["mode_multi_abyss"]["minimumMs"], -22337)

    def test_duplicate_game_names_do_not_mix_budgets_or_outcomes(self):
        self.game(0, 16, [event(8, "prep start"), ready(8, 127337),
                          event(14, "match end", result={"outcome": "interrupted", "passedRounds": 13})], started=20)
        image = "battle-layout-g00-r08-123456789.png"
        folder = self.game(0, 16, [event(8, "prep start"), event(8, "deployment", screenshot=image),
                                   ready(8, 39300), event(14, "match end", result={"outcome": "completed"})],
                           model="strong", started=30)
        (folder/image).write_bytes(b"png")
        self.game(2, 17, [event(1, "prep start")], model="strong", started=10)
        data = report.write_report(self.root)
        self.assertEqual([g["runId"] for g in data["games"]], ["strong/game02", "alpha-ark/game00", "strong/game00"])
        self.assertIn("/ark-full/ArkHarness/logs/live/strong/game00/", data["games"][2]["rounds"][0]["image"])
        a, b = data["byModel"]["alpha-ark"], data["byModel"]["strong"]
        self.assertEqual(a["losses"], 1)
        self.assertEqual(b["losses"], 0)
        self.assertEqual(b["wins"], 1)
        self.assertEqual(b["unconfirmed"], 1)
        self.assertEqual(a["budgets"]["mode_multi_abyss"]["over"], 1)
        self.assertEqual(b["budgets"]["mode_multi_abyss"]["over"], 0)
        self.assertEqual(b["activePrepMs"]["median"], 39300)
        doc = (self.root/report.OUTPUT/"report.md").read_text(encoding="utf8")
        self.assertLess(doc.index("Strong · game02"), doc.index("AlphaArk · game00"))
        self.assertIn("| Strong | 模拟3 | 1 | 0 |", doc)

    def test_clock_override_and_reused_screen_read_are_counted_separately(self):
        self.game(0, 17, [
            event(1, "prep start"),
            event(1, "prep", actionId=4, inferMs=34, strong={"action": {"t": "g.buy"}}, timeLeftSec=55,
                  screenTiming={"incremental": False, "ms": 1175}),
            event(1, "prep", actionId=200, inferMs=31, command={"name": "move"}, timeLeftSec=31,
                  screenTiming={"incremental": True, "ms": 700}),
            event(1, "starting battle", result={"activePrepMs": 54321, "fastReads": 1, "fullReads": 1}),
            event(1, "prep", proposedActionId=1, decisionSource="clock", inferMs=42, timeLeftSec=-0.2,
                  command={"name": "ready"}, strong={"action": {"t": "g.refresh"}},
                  screenTiming={"incremental": True, "ms": 700}, result={"layout": {"skipped": "clock"}})
        ], model="strong")
        data = report.build_report(self.root)
        row = data["games"][0]["rounds"][0]
        self.assertEqual(row["actionKinds"], {"buy": 1, "move": 1, "ready": 1})
        for item in (row, data["games"][0], data["byModel"]["strong"]):
            self.assertEqual(item["clockActions"], 1)
            self.assertEqual(item["clockLayoutSkips"], 1)
            self.assertEqual(item["screenTiming"]["ms"]["count"], 3)
            self.assertEqual(item["screenTiming"]["incremental"]["count"], 2)
            self.assertEqual(item["screenTiming"]["full"]["median"], 1175)
            self.assertEqual(item["timeLeftSec"]["min"], -0.2)
            self.assertEqual(item["timeLeftSec"]["last"], -0.2)
            self.assertEqual((item["fastReads"], item["fullReads"]), (1, 1))

    def test_only_local_layout_links_no_sensitive_payload_or_input_mutation(self):
        image = "battle-layout-g00-r01-123456789.png"
        folder = self.game(0, 16, [
            event(1, "prep start"), event(1, "deployment", battleLayout={"screenshot": image}),
            event(1, "deployment", screenshot="../../private-id.png"), ready(1, 43000),
            event(8, "prep", actionId=1, inferMs=33, state={"self": {"playerId": "private-id"}},
                  alphaArk={"action": {"kind": "private-id"}}),
            event(8, "stop", error="private-id", screenshot="private-id.png")], tail='{"broken"')
        (folder/image).write_bytes(b"PNG")
        path = folder/"decisions.jsonl"
        before = path.read_bytes()
        data = report.write_report(self.root)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(data["games"][0]["skippedLines"], 1)
        for file in ("report.json", "report.md"):
            text = (self.root/report.OUTPUT/file).read_text(encoding="utf8")
            self.assertNotIn("private-id", text)
            self.assertIn("../../.runtime/", text)
            self.assertIn(image, text)


if __name__ == "__main__":
    unittest.main()
