"""Synthetic HUD probes. No device, footage or saved game data."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
if cv2 is not None:
    import ark_ready_scale_fit as scales
    import ark_ready_video_refit as fit


@unittest.skipUnless(cv2 is not None, "OpenCV and numpy required")
class ReadyRefit(unittest.TestCase):
    def test_scale_budget_gives_each_recording_equal_weight(self):
        rows=np.zeros((6,39))
        rows[:5,5]=.75
        rows[5,6]=.98
        chosen=scales.learn(rows,["a"]*5+["b"])
        self.assertEqual(len(set(chosen)),5)
        self.assertTrue({5,6,20}.issubset(chosen))
        self.assertEqual(chosen,scales.learn(rows[[0,5]],["a","b"]))
        self.assertEqual([scales.SCALES[i] for i in scales.learn(np.zeros((1,39)),["a"])],
                         list(fit.SCALES))
        with self.assertRaises(ValueError):
            scales.learn(rows,["a"])
        rows[1][2]=np.nan
        with self.assertRaises(ValueError):
            scales.learn(rows,["a"]*6)

    def test_scale_fit_rejects_holdout_author_and_invalid_training_rows(self):
        row=dict(author="other",split="train",actual="waiting")
        for patch_row,ids in [({"author":"held"},[0]),({"split":"hold"},[0]),
                              ({"actual":"unknown"},[0]),({},[0,0]),({},[-1])]:
            with self.assertRaises(ValueError):
                scales.train({},[dict(row,**patch_row)],[],ids,"held")

    def test_grid_is_opt_in_and_includes_all_previous_scales(self):
        rng = np.random.default_rng(123)
        text = rng.normal(size=(20, 68)).astype(np.float32)
        original = fit.expand({"ready": [text]})["ready"]
        dense = fit.expand({"ready": [text]}, dense=True)["ready"]
        self.assertEqual((len(original), len(dense)), (5, 39))
        for img, percent in zip(original, (80, 90, 100, 108, 118)):
            np.testing.assert_array_equal(img, dense[percent - 80])
        self.assertEqual(fit.DENSE_SCALES, tuple(p/100 for p in range(80, 119)))

    def test_dense_detects_intermediate_text_scale(self):
        rng = np.random.default_rng(42)
        text = rng.normal(size=(20, 68)).astype(np.float32)
        target = cv2.resize(text, None, fx=.95, fy=.95, interpolation=cv2.INTER_LINEAR)
        frame = np.zeros((82, 220), dtype=np.float32)
        frame[5:5+target.shape[0], 8:8+target.shape[1]] = -target
        bank = {"ready": [text], "bar": [text]}
        coarse = fit.evidence((frame, frame), fit.expand(bank))
        dense = fit.evidence((frame, frame), fit.expand(bank, dense=True))
        self.assertLess(coarse["ready"], .95)
        self.assertGreater(dense["ready"], .999)
        self.assertLess(dense["bar"], .95)

    @staticmethod
    def decide(r, w, b, *, title=True, coloured=True, transition=False, base="unknown"):
        features = ([transition, title, coloured, False] + [0]*7, [])
        return fit.confirm(dict(ready=r, waiting=w, bar=b), features, dict(predicted=base))

    def test_conflicting_footer_is_not_a_visible_ready_state(self):
        self.assertEqual(self.decide(.9, .1, .37), ("ready", "glyph"))
        self.assertEqual(self.decide(.9, .1, .38, base="ready"), ("unknown", "readyConflict"))
        self.assertEqual(self.decide(.9, .1, .1, coloured=False)[0], "unknown")
        self.assertEqual(self.decide(.1, .9, .54, base="waiting")[0], "unknown")
        self.assertEqual(self.decide(.1, .9, .55), ("waiting", "glyph"))

    def test_missing_title_transition_and_ambiguous_glyph(self):
        self.assertEqual(self.decide(.9, .1, .2, title=False, base="ready")[0], "unknown")
        self.assertEqual(self.decide(.1, .9, .9, transition=True, base="waiting")[0], "unknown")
        self.assertEqual(self.decide(.9, .87, .1)[0], "unknown")
        self.assertEqual(self.decide(.1, .1, .1, title=False, base="other")[0], "other")

    def test_adjacent_same_video_only(self):
        seq = [("a", 1, "W"), ("b", 2, "R"), ("a", 3, "R"),
               ("b", 3, "W"), ("b", 4, "R")]
        rows = [dict(video=v, second=t, code=k, actual=fit.LABELS[k], predicted=fit.LABELS[k])
                for v, t, k in seq]
        records = fit.summary(rows)["waitingThenReady"]
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0]["complete"])
        rows[-1]["predicted"] = "unknown"
        self.assertFalse(fit.summary(rows)["waitingThenReady"][0]["complete"])

    def test_author_holdout_near_copy_filter_and_mode_binding(self):
        with TemporaryDirectory(dir=os.getenv("ARK_EVIDENCE_OUTPUT")) as tmp:
            root = Path(tmp)
            stub = root/"stub.json"
            stub.write_text("{}", encoding="utf8")
            args = SimpleNamespace(labels=stub, report=stub, baseline=stub, recipe=stub,
                                   out=root/"out", verify=False)
            (root/"predictions.json").write_text('{"author":[]}', encoding="utf8")
            rows = []
            for v, a in (("a", "one"), ("b", "one"), ("c", "two")):
                for i, code in enumerate(("R", "W", "R", "R", "X")):
                    rows.append(dict(video=v, second=i, author=a, code=code, actual=fit.LABELS[code],
                                     split="hold" if i==2 else "train", old081=False))
            edge = dict(left=2, right=13, jpeg=False, pixel=False, hud=False, near=True, crossVideo=True)
            frozen = {a: dict(trainVideos=[]) for a in ("one", "two")}
            x = [([0]*11, [])]*len(rows)
            im = [(np.zeros((82,220), np.float32), np.zeros((84,472), np.float32))]*len(rows)
            def model(data, features, used):
                return dict(trainVideos=sorted({data[i]["video"] for i in used}), support=len(used))
            with patch.object(fit, "gather", return_value=(rows, x, im, [edge], frozen)), \
                    patch.object(fit.base, "fit", side_effect=model), \
                    patch.object(fit.base, "classify", return_value=dict(predicted="unknown")), \
                    redirect_stdout(StringIO()):
                fit.run(args)
                stats = fit.read(args.out/"metrics.json")
                self.assertNotIn("scales", stats)
                self.assertEqual(stats["folds"]["one"]["trainingRows"], [10, 11])
                self.assertEqual(stats["folds"]["one"]["heldOverlap"], [13])
                self.assertEqual(stats["folds"]["two"]["trainingRows"], [0, 1, 3, 5, 6, 8])
                args.verify = True
                fit.run(args)
                args.dense = True
                with self.assertRaisesRegex(ValueError, "scale grid"):
                    fit.run(args)
                args.out = root/"dense"
                args.verify = False
                fit.run(args)
                args.verify = True
                fit.run(args)
                self.assertEqual(fit.read(args.out/"metrics.json")["scales"], list(fit.DENSE_SCALES))


if __name__ == "__main__":
    unittest.main()
