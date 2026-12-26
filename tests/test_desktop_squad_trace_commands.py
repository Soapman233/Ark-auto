"""Synthetic held-out replays for the native all-intervention preflight."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tools")]
import squad_trace_commands as trace
from test_desktop_specialist import squad_example
from test_desktop_squad_commands import fixture, roster


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return trace.digest(path)


def sample(style, seed):
    row = fixture(True)
    key = f"valid-{style}-0"
    row.update(key=key, id=style, phase="valid", seed=seed)
    full = row["out"]["full"]
    full["first"]["x"][11] = int(style == "court")
    full["counters"] = {"layout": 0}
    clear, after = full["changes"]
    clear["to"] = "bench"
    after["to"] = "field"
    after["name"] = clear["name"]
    buy = {"step": 31, "r": 13, "kind": "buy", "name": "佩佩", "from": "refresh", "to": "buy"}
    full["changes"].append(buy)
    row["out"]["learned"] = deepcopy(full)
    commands = [{"step": 25, "r": 12, "kind": "clear", "name": "佩佩",
                 "command": deepcopy(full["first"]["command"])},
                {"step": 31, "r": 13, "kind": "buy", "name": "佩佩",
                 "command": {"base": {"kind": "refresh"}, "candidate": {"kind": "buy", "idx": 4},
                             "own": roster()}}]
    return row, {"key": key, "seed": seed, "commands": commands}


class TraceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / "rows").mkdir()
        model_sha = save(self.folder / "model.json", squad_example())
        save(self.folder / "valid.json", {"phase": "valid", "id": "squad-8", "deploy": False,
                                          "mode": "mode_single_20", "n": 1, "model": model_sha})
        self.bundle = {"modelSha256": model_sha, "rows": []}
        for i, style in enumerate(("court", "leithanien")):
            row, replay = sample(style, i + 50)
            replay["originalSha256"] = save(self.folder / "rows" / (row["key"] + ".json"), row)
            self.bundle["rows"].append(replay)
        self.first = self.bundle["rows"][0]
        self.file = self.folder / "rows" / (self.first["key"] + ".json")

    def run_replay(self, root=trace.native.ROOT):
        save(self.folder / "valid-trace.json", self.bundle)
        with patch.object(trace.native, "PACKAGE", root):
            return trace.replay(self.folder, "valid")

    def test_end_to_end(self):
        summary = self.run_replay()
        self.assertTrue(summary["complete"])
        self.assertEqual(len(summary["decisions"]), 4)
        self.assertEqual(summary["stats"]["court"]["changes"], 3)
        self.assertEqual(summary["stats"]["court"]["layoutSteps"], 2)
        self.assertEqual(summary["decisions"][1]["command"]["slot"], 4)

    def test_extracted_model_hash(self):
        lab = self.folder / "client/data/lab"
        lab.mkdir(parents=True)
        save(lab / "model.json", squad_example())
        self.assertTrue(self.run_replay(self.folder)["packaged"])
        save(lab / "model.json", {})
        with self.assertRaisesRegex(ValueError, "digest"):
            self.run_replay(self.folder)

    def test_duplicate_and_missing_trace(self):
        self.bundle["rows"].append(self.first)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.run_replay()
        self.bundle["rows"] = [self.first]
        with self.assertRaisesRegex(ValueError, "missing or extra"):
            self.run_replay()

    def test_unmatched_or_changed_record(self):
        self.first["seed"] += 1
        with self.assertRaisesRegex(ValueError, "opening"):
            self.run_replay()
        self.first["seed"] -= 1
        self.first["originalSha256"] = "wrong"
        with self.assertRaisesRegex(ValueError, "SHA"):
            self.run_replay()

    def test_all_commands_must_match_in_order(self):
        self.first["commands"].reverse()
        with self.assertRaisesRegex(ValueError, "trace order"):
            self.run_replay()
        self.first["commands"].pop()
        with self.assertRaisesRegex(ValueError, "missing or extra trace command"):
            self.run_replay()

    def test_wrong_immediate_uid(self):
        changes = trace.native.read(self.file)["out"]["learned"]["changes"]
        changes[1]["uid"] += 1
        with self.assertRaisesRegex(ValueError, "immediately"):
            trace.verify_changes(changes)
        with self.assertRaisesRegex(ValueError, "missing followup"):
            trace.verify_changes(changes[:1])

    def test_decode_failure_in_later_step_is_not_silently_dropped(self):
        self.first["commands"][1]["command"]["candidate"]["idx"] = 20
        summary = self.run_replay()
        self.assertFalse(summary["complete"])
        self.assertEqual(summary["blocked"][0]["step"], 31)
        self.assertEqual(len(summary["decisions"]), 3)

    def test_additional_court_corrections_uncovered(self):
        row = trace.native.read(self.file)
        for k in ("full", "learned"):
            row["out"][k]["counters"]["layout"] = 3
        self.first["originalSha256"] = save(self.file, row)
        summary = self.run_replay()
        self.assertFalse(summary["complete"])
        self.assertEqual(summary["uncovered"][0]["extraCourtMoves"], 3)


if __name__ == "__main__":
    unittest.main()
