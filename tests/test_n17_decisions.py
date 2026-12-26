"""Offline handover and timing tests. Synthetic fixtures never touch a live log."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import n17_decisions as metrics


def row(t, tag, rnd=5, **fields):
    return dict(t=t, decision=tag, round=rnd, **fields)


def prep(t, action="move", rnd=5, infer=40, **fields):
    return row(t, "prep", rnd, command={"name": action}, inferMs=infer, **fields)


def start(t=0, rnd=5, level=17, **payload):
    return row(t, "prep start", rnd, result=dict(modeId=f"mode_single_{level}", **payload))


def ready(t, rnd=5, active=12000, **fields):
    return row(t, "starting battle", rnd, result=dict(activePrepMs=active, **fields))


def lines(rows):
    return b"".join((json.dumps(r, ensure_ascii=False) + "\r\n").encode("utf-8") for r in rows)


class DecisionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        r = metrics.report
        path = self.root / r.FULL / r.CONFIG.relative_to(r.KIT)
        path.parent.mkdir(parents=True)
        table = {"5": {"prepTime": 95}, "6": {"prepTime": 100}, "7": {"prepTime": 105}}
        path.write_text(json.dumps({"modes": {metrics.MODE: {"rounds": table}}}), encoding="utf8")

    def save(self, rows, game="game02"):
        path = self.root / metrics.report.STRONG_LOGS / game / "decisions.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(rows if isinstance(rows, bytes) else lines(rows))

    def analyze(self, offset=0, **options):
        return metrics.analyze(offset=offset, root=self.root, **options)

    def test_split_round_with_crlf_multibyte_content(self):
        prefix = lines([start(), prep(5, infer=999, marker="接管前")])
        tail = lines([start(600), prep(602, "destroy"), prep(605), ready(610),
                      prep(610.1, "ready"), start(900, 6), prep(901, rnd=6), prep(903, rnd=6),
                      ready(910, 6, active=19000), prep(910.1, "ready", 6)])
        self.save(prefix+tail)
        doc = self.analyze(len(prefix))
        self.assertEqual(doc["endOffset"], len(prefix+tail))
        self.assertEqual(doc["level"], 17)
        self.assertEqual(doc["summary"]["comparableRounds"], [6])
        first, second = doc["rounds"]
        self.assertIn("handover", first["excludedReasons"])
        self.assertIsNone(first["activePrepMs"])
        self.assertIsNone(first["remainingMs"])
        self.assertEqual(second["remainingMs"], 81000)
        self.assertEqual(doc["summary"]["inferMs"]["max"], 40)
        self.assertEqual(doc["summary"]["prepGapMs"]["median"], 2500)
        self.assertEqual(doc["summary"]["readyGapMs"]["count"], 2)
        self.assertEqual(doc["summary"]["longGaps"]["count"], 0)
        self.assertEqual(self.analyze(len(prefix+tail))["rounds"], [])

    def test_discontinuities_do_not_create_slow_actions(self):
        for boundary in ("stop", "prep cutoff", "pause", "reconnect", "resume", "ready unverified"):
            with self.subTest(boundary=boundary):
                self.save([start(), prep(2), {"decision": boundary, "t": 3},
                           prep(20), prep(22), ready(23, active=24000)])
                result = self.analyze()
                self.assertIn(boundary, result["rounds"][0]["excludedReasons"])
                self.assertIsNone(result["rounds"][0]["activePrepMs"])
                self.assertEqual(result["summary"]["prepGapMs"]["count"], 1)
                self.assertEqual(result["summary"]["prepGapMs"]["median"], 2000)
                self.assertFalse(result["longGaps"])

    def test_unmarked_pauses_and_timer_resets(self):
        for events, reason in [
            ([start(), prep(1), prep(650), ready(651, active=660000)], "idle"),
            ([start(), prep(1), prep(18), ready(19, active=2000)], "timer_reset"),
            ([start(), prep(2, timeLeftSec=4), prep(10, timeLeftSec=40), ready(11)], "clock_reset"),
            ([start(), prep(5), prep(2), ready(7)], "timestamp"),
            ([start(), prep(2), start(6), prep(9), ready(10)], "repeated_prep"),
            ([start(), prep(1), prep(None), prep(10), ready(11)], "timestamp"),
        ]:
            with self.subTest(reason=reason):
                self.save(events)
                doc = self.analyze()
                self.assertIn(reason, doc["rounds"][0]["excludedReasons"])
                self.assertEqual(doc["summary"]["prepGapMs"]["count"], 0)

    def test_gap_attribution_and_ready_separation(self):
        read = {"incremental": False, "ms": 2020}
        self.save([start(), prep(1, "buy"), row(3, "recruitment reward", inferMs=510),
                   row(4, "shop observation warning"), row(8, "holdings refresh", result={"scanMs": 3280}),
                   prep(9, "destroy", screenTiming=read), row(14.2, "deployment"),
                   prep(15, screenTiming=read), prep(20), ready(26, active=25000), prep(26.1, "ready")])
        doc = self.analyze()
        self.assertEqual(doc["summary"]["inferMs"]["count"], 6)
        self.assertEqual(doc["summary"]["prepInferMs"]["count"], 5)
        self.assertEqual(doc["summary"]["prepGapMs"]["count"], 3)
        self.assertEqual(doc["summary"]["longGaps"]["count"], 2)  # Exactly 5s is outside the tail.
        self.assertEqual(doc["summary"]["longGaps"]["both"], 1)
        reward, deploying = doc["longGaps"]
        self.assertEqual((reward["scanMs"], reward["reward"], reward["shopWarning"]), (3280, 1, 1))
        self.assertEqual((deploying["previous"], deploying["action"]), ("destroy", "move"))
        self.assertEqual(deploying["signals"], ["deployment"])
        self.assertIsNone(deploying["screenMs"])  # no double-count of the same observation
        self.assertEqual(doc["readyLongGaps"][0]["ms"], 6100)

    def test_performance_receipt_and_budget(self):
        perf = dict(profile="lean", sameFrameHits=7, skippedLayoutPng=4, savedLayoutPng=0,
                    modelThreads={"intra": 2, "inter": 1, "extra": "secret"})
        self.save([start(inventory=dict(boardFrame=True, boardHints=4, boardFrameTiles=3, handFrameSlots=6)),
                   prep(2, placementGuard="cycle"), row(3, "holdings refresh",
                        result={"inventory": {"recruitments": 3, "rackFrameSlots": 1}}),
                   prep(4, "ready", decisionSource="clock"),
                   ready(5, active=96000, performance=perf, fastReads=2, fullReads=5),
                   start(50, 6), ready(51, 6, active=98000)])
        doc = self.analyze()
        speed = doc["summary"]["performance"]
        self.assertEqual(speed["modelThreads"], {"intra": [2], "inter": [1]})
        self.assertEqual((speed["sameFrameHits"], speed["rewardBatches"], speed["fills"]), (7, 1, 1))
        self.assertEqual((speed["handSlots"], speed["rackSlots"], speed["boardHints"]), (6, 1, 4))
        self.assertEqual((doc["summary"]["fastReads"], doc["summary"]["fullReads"]), (2, 5))
        self.assertEqual(doc["summary"]["budget"], dict(count=2, minimumMs=-1000,
                                                       medianMs=500, over=1, tight=1))
        self.assertNotIn("secret", json.dumps(doc))

    def test_partial_lines_omit_corrupt_content_and_break_continuity(self):
        prefix = lines([start(), prep(2)])
        self.save(prefix+b'{"broken": "secret"}\n'+lines([prep(9), prep(11), ready(12)])+b'{"raw":')
        doc = self.analyze()
        self.assertEqual(doc["skippedLines"], 2)
        self.assertFalse(doc["longGaps"])
        self.assertEqual(doc["summary"]["prepGapMs"]["count"], 1)
        self.assertIn("invalid_line", doc["rounds"][0]["excludedReasons"])
        self.assertTrue(self.analyze(len(prefix)+4)["droppedBoundaryLine"])

    def test_other_game_and_redacted_projection(self):
        self.save([start(), prep(1, "secret", state={"account": "secret"}), prep(8),
                   ready(9), row(15, "match end", result={
                       "outcome": "interrupted", "passedRounds": 4, "name": "secret"})], "game10")
        doc = self.analyze(game="game10")
        self.assertEqual((doc["outcome"], doc["passedRounds"]), ("interrupted", 4))
        self.assertNotIn("secret", json.dumps(doc))
        self.assertEqual(doc["longGaps"][0]["previous"], "other")
        for name, offset in [("../game10", 0), ("game10", -1), ("game10", 1000000)]:
            with self.assertRaises(ValueError):
                self.analyze(game=name, offset=offset)

    def test_comparison_requires_shared_clean_rounds_and_same_regulation(self):
        self.save([start(), prep(1), ready(2), start(70, 6), prep(72, rnd=6), ready(74, 6)])
        self.save([start(), prep(1), ready(2), start(70, 6), row(71, "stop", 6), ready(74, 6)], "game01")
        matched = self.analyze(baseline="game01")["comparison"]
        self.assertEqual(matched["rounds"], [5])
        self.assertEqual(matched["current"]["actionCount"], 1)
        self.save([start(level=16), prep(1), ready(3)], "game00")
        self.assertIsNone(self.analyze(baseline="game00")["comparison"])


if __name__ == "__main__":
    unittest.main()
