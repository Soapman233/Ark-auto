"""Pure-Python review contract. No device, model or recordings required."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
from ark_spectator_review import make_scorer, review


class Review(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.index = self.folder/"index.jsonl"
        self.rows = []
        for i in range(3):
            data = f"test-{i}".encode()
            (self.folder/f"{i:05d}.jpg").write_bytes(data)
            self.rows.append(dict(seconds=i, sha256=sha256(data).hexdigest()))
        self.write_index()

    def write_index(self):
        self.index.write_text("\n".join(map(json.dumps,self.rows)), encoding="utf8")

    def test_only_flags_for_review(self):
        values = Mock(side_effect=[.75,.749999])
        report = review(self.folder, values, .75, start=1)
        self.assertEqual(report["flagged"], [dict(self.rows[1],similarity=.75)])
        self.assertEqual((report["frames"],report["stop"],report["label"]), (2,3,"needs_review"))
        self.assertNotIn("ready",report)
        self.assertNotIn("owned",report)
        self.assertEqual(values.call_count,2)

    def test_wrong_order_or_content_never_scored(self):
        score = Mock()
        for value in (False,0.0,1,None):
            self.rows[0]["seconds"] = value
            self.write_index()
            with self.assertRaises(ValueError):
                review(self.folder, score, .75)
        self.rows[0]["seconds"] = 0
        self.write_index()
        (self.folder/"00000.jpg").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            review(self.folder, score, .75)
        score.assert_not_called()

    def test_rejects_bad_range_score_and_unknown_weights(self):
        for start,end in ((-1,1),(0,4),(1,1),(2,1)):
            with self.assertRaises(ValueError):
                review(self.folder, Mock(), .75, start=start, stop=end)
        for value in (float("nan"),-.001,1.001):
            with self.assertRaises(ValueError):
                review(self.folder, lambda b:value, .75)
        with self.assertRaises(ValueError):
            make_scorer(self.index)


if __name__ == "__main__":
    unittest.main()
