import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve() / "tools"
sys.path.insert(0, str(TOOLS))
import desktop_specialist as specialist


def vector(value=0, court=True):
    x = [0] * 28
    x[0], x[13] = value, int(court)
    return x


def example(bias=.25):
    return {
        "format": "bond-ranker-v1", "specialist": "keepers-v1", "deployed": False,
        "supportedStyles": ["court", "leithanien"], "threshold": .25,
        "features": list(specialist.FEATURES),
        "training": {"rule": "relay-sequence-v1", "seeds": [1], "sourceSeeds": [1, 2],
                     "rows": 1, "members": 1, "hidden": 2,
                     "goal": {"cap": 999, "highAbove": 500, "lowBelow": 200}},
        "mean": vector(4, False), "scale": [2] * 28,
        "w1": [vector(1, False), vector(-1, False)], "b1": [0, 0],
        "w2": [1, -1], "b2": bias,
        "checks": [{"x": vector(6), "score": bias + 2 * math.tanh(1)}],
    }


def squad_vector(value=0, court=True):
    x = [0] * 50
    x[0], x[11] = value, int(court)
    return x


def squad_example():
    return example() | {
        "specialist": "squad-onnx-v1", "features": list(specialist.SQUAD_FEATURES),
        "mean": squad_vector(4, False), "scale": [2] * 50,
        "w1": [squad_vector(1, False), squad_vector(-1, False)],
        "checks": [{"x": squad_vector(6), "score": .25 + 2 * math.tanh(1)}],
    }


class SpecialistTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "专项 评分.json"
        self.session = specialist.OfflineSpecialist()

    def write(self, model):
        self.path.write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")

    def load(self, model):
        self.write(model)
        self.session.select(self.path)

    def test_disabled_switch_and_rollback_to_disabled(self):
        probe = lambda: self.session.probe("court", vector(4))
        off = {"score": None, "take": False}
        self.assertEqual(probe(), off)
        self.load(example())
        self.assertEqual(probe(), {"score": .25, "take": False})
        self.load(example(.5))
        self.assertEqual(probe(), {"score": .5, "take": True})
        self.session.select()
        self.assertEqual(probe(), off)
        self.load(example(.5))
        with self.assertRaises(ValueError):
            self.load(example() | {"deployed": True})
        self.assertEqual(probe(), off)

    def test_switch_between_squad_and_keepers(self):
        self.load(example())
        reference = self.session.probe("court", vector(6))
        self.load(squad_example())
        x = squad_vector(6)
        x[13:16] = [5, 2, -3]  # Elite, HP lost, score gap are not style bits.
        self.assertEqual(self.session.probe("court", x), reference)
        self.assertTrue(reference["take"])
        self.assertEqual(self.session.probe("leithanien", squad_vector(4, False)),
                         {"score": .25, "take": False})
        for style, values in [("court", vector(6)), ("court", squad_vector(6, False)),
                              ("leithanien", x), ("sargon", squad_vector(6, False)), ([], x)]:
            with self.subTest(style=style), self.assertRaises(ValueError):
                self.session.probe(style, values)
        self.load(example())
        self.assertEqual(self.session.probe("court", vector(6)), reference)
        with self.assertRaises(ValueError):
            self.session.probe("court", x)

    def test_reject_invalid_squad_metadata_and_shapes(self):
        swapped = list(specialist.SQUAD_FEATURES)
        swapped[-2], swapped[-1] = swapped[-1], swapped[-2]
        for override in [
            {"specialist": "keepers-v1"}, {"specialist": ["squad-onnx-v1"]},
            {"features": swapped}, {"features": specialist.FEATURES},
            {"deployed": True}, {"deployed": 0}, {"threshold": .249},
            {"supportedStyles": ["leithanien", "court"]}, {"mean": vector()},
            {"scale": [1] * 49}, {"w1": [squad_vector(), vector()]},
            {"checks": [{"x": vector(4), "score": .25}]},
        ]:
            with self.subTest(field=list(override)), self.assertRaises(ValueError):
                self.load(squad_example() | override)
            self.assertIsNone(self.session.probe("court", squad_vector())["score"])

    def test_reject_invalid_metadata(self):
        for override in [
            {"format": "wrong"}, {"specialist": None}, {"supportedStyles": ["court", "sargon"]},
            {"threshold": 0}, {"deployed": 0}, {"features": list(reversed(specialist.FEATURES))},
        ]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.load(example() | override)
        for change in [{"rule": "other"}, {"goal": {}}, {"rows": 5}, {"seeds": [3]},
                       {"seeds": [True]}, {"sourceSeeds": [1, 1]}, {"members": 2}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                net = example()
                net["training"].update(change)
                self.load(net)

    def test_reject_invalid_arrays_and_export_checks(self):
        for override in [
            {"w1": [vector(), [0]]}, {"w2": [1]}, {"b1": [0, math.nan]},
            {"b2": math.inf}, {"mean": vector(False)}, {"scale": [0] * 28},
            {"checks": []}, {"checks": [{"x": vector(6), "score": .25}]},
        ]:
            with self.subTest(field=list(override)), self.assertRaises(ValueError):
                self.load(example() | override)

    def test_validate_probes_and_numerical_overflow(self):
        self.load(example())
        for style, x in [("sargon", vector(0, False)), ("court", vector(0, False)),
                         ("leithanien", vector()), ("court", [1]), ("court", vector(math.nan)),
                         ("court", vector(True)), ("court", vector("1"))]:
            with self.subTest(style=style, x=x), self.assertRaises(ValueError):
                self.session.probe(style, x)
        net = example()
        net["scale"][1] = 1e-300
        self.load(net)
        x = vector()
        x[1] = 1e300
        with self.assertRaises(ValueError):
            self.session.probe("court", x)

    def test_batch_cli_rejects_partial_output(self):
        self.write(example())

        def run(probes):
            return subprocess.run([sys.executable, "-B", str(TOOLS / "desktop_specialist.py"), str(self.path)],
                                  input=json.dumps(probes).encode(), capture_output=True, timeout=20,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        probes = [{"style": "court", "x": vector(6)}, {"style": "leithanien", "x": vector(2, False)}]
        result = run(probes)
        self.assertEqual(result.returncode, 0, result.stderr)
        a, b = json.loads(result.stdout)
        self.assertTrue(a["take"])
        self.assertFalse(b["take"])
        self.assertAlmostEqual(a["score"], .25 + 2 * math.tanh(1))
        self.assertAlmostEqual(b["score"], .25 - 2 * math.tanh(1))
        bad = run(probes + [{"style": "joint", "x": vector()}])
        self.assertNotEqual(bad.returncode, 0)
        self.assertEqual(bad.stdout, b"")


if __name__ == "__main__":
    unittest.main()
