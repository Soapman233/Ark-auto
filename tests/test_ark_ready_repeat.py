"""Synthetic author-isolated HUD experiments. No videos or device access."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_ready_repeat as check


class RepeatTest(unittest.TestCase):
    def setUp(self):
        rows = [dict(video=str(i % 2), author="ab"[i % 2], second=i,
                     split="train" if i < 2 else "hold", sha256=sha256(bytes([i])).hexdigest())
                for i in range(4)]
        self.plan = dict(rows=rows, folds={a:dict(train=[1-i], test=[2+i], held=[str(i)])
                                          for i, a in enumerate("ab")})
        self.result = dict(rows=[dict(r, actual="ready", initial="ready", predicted="ready")
                                 for r in rows[2:]])

    def test_reuse_cannot_certify_a_model(self):
        self.assertEqual(check.compare(self.plan, self.result)["verdict"], "keepBaseline")
        self.result["rows"][0]["initial"] = "unknown"
        report = check.compare(self.plan, self.result)
        self.assertEqual(report["verdict"], "needsIndependentTest")
        self.assertFalse(report["deployed"] or report["verifiedLive"])
        self.result["rows"][1]["predicted"] = "unknown"
        report = check.compare(self.plan, self.result)
        self.assertEqual(report["regressions"][0]["author"], "b")
        self.assertEqual(report["verdict"], "keepBaseline")

    def test_author_and_frame_isolation(self):
        for train in ([0], [3], [1, 1], [True], [-1], [4]):
            plan = deepcopy(self.plan)
            plan["folds"]["a"]["train"] = train
            with self.assertRaises(ValueError):
                check.compare(plan, self.result)
        self.plan["rows"][0]["sha256"] = self.plan["rows"][3]["sha256"]
        with self.assertRaises(ValueError):
            check.compare(self.plan, self.result)

    def test_cannot_omit_or_duplicate_a_failure(self):
        a, b = self.result["rows"]
        for rows in ([a], [a, a], [a, dict(b, second=10)], [a, dict(b, predicted="win")]):
            with self.assertRaises(ValueError):
                check.compare(self.plan, dict(rows=rows))

    def test_watch_can_only_abstain(self):
        self.plan.update(classes=["base", "watch"], threshold=.6)
        a, b = self.result["rows"]
        a.update(actual="unknown", score=.6, predicted="unknown")
        b.update(score=.4)
        report = check.compare(self.plan, self.result)
        self.assertEqual(report["totals"]["initial"]["falseButtons"], 1)
        self.assertEqual(report["totals"]["predicted"]["unknownAccepted"], 0)
        for change in (dict(predicted="ready"), dict(score=float("nan")), dict(score=True)):
            with self.assertRaises(ValueError):
                check.compare(self.plan, dict(rows=[dict(a, **change), b]))

    def test_cannot_swap_experiments(self):
        with TemporaryDirectory() as tmp:
            def save(name, data):
                raw = json.dumps(data).encode()
                (Path(tmp)/(name+".json")).write_bytes(raw)
                return sha256(raw).hexdigest()
            pid = save("protocol", self.plan)
            mid = save("weights", dict(protocol=pid, folds=dict(a={}, b={})))
            save("evaluation", dict(self.result, modelSha=mid))
            self.assertEqual(check.audit(Path(tmp))["held"], 2)
            save("weights", dict(protocol=pid, folds=dict(a={}, b={}), other=True))
            with self.assertRaises(ValueError):
                check.audit(Path(tmp))


if __name__ == "__main__":
    unittest.main()
