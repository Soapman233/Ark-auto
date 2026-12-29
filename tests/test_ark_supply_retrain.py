"""Synthetic recording groups. No video or model files required."""
import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
try:
    import numpy as np
    import ark_supply_retrain as research
    import ark_supply_replay_fit as repeat
    import ark_supply_compact as compact
except ImportError as error:
    if error.name not in ("cv2","numpy"):
        raise
    research = None


@unittest.skipIf(research is None,"vision environment required")
class Retrain(unittest.TestCase):
    def setUp(self):
        def row(i,x,label="other"):
            return dict(creator=f"a{i}", match=f"r{i}", sourceSha=f"s{i}",
                        sha256=hashlib.sha256(bytes([i])).hexdigest(),
                        signature=np.full((18,32,3),i*30,dtype=np.uint8),
                        features=np.array([float(x)]),panel=True,label=label)
        self.original = [row(1,0),row(2,1,"peer")]
        self.pool = [row(3,1),row(4,0)]
        self.held = [row(5,1)]

    def test_compact_title_and_slots_retain_source_split_and_reject_wrong_shape(self):
        with self.assertRaises(ValueError):
            compact.project(self.pool[0])
        for r in self.original+self.pool+self.held:
            r["features"]=np.full(compact.WIDTH,r["features"][0])
        projected=compact.project(self.pool[0])
        self.assertEqual(projected["features"].shape,(234,))
        self.assertIs(projected["signature"],self.pool[0]["signature"])
        self.pool[0]["features"][192:-42]=3.
        self.assertTrue(np.array_equal(projected["features"],compact.project(self.pool[0])["features"]))
        result=compact.experiment(self.original,self.pool,self.held)
        self.assertFalse(result["canClick"] or result["deployable"] or result["receiptVerified"])
        self.assertEqual(len(result["weights"]["coef"]),234)
        self.held[0]["creator"]=self.pool[0]["creator"]
        with self.assertRaises(ValueError):
            compact.experiment(self.original,self.pool,self.held)

    def run_fit(self):
        return research.experiment(self.original,self.pool,self.held)

    def test_archive_keeps_half_of_negative_class_across_recordings(self):
        extras=self.pool+[dict(self.pool[0], match="R3")]
        w=repeat._weights(self.original,extras)
        np.testing.assert_allclose(w,[.25,.5,.0625,.125,.0625])
        np.testing.assert_allclose(repeat._weights(self.original,[]),[.5,.5])

    def test_second_pass_only_adds_new_development_miss(self):
        for row,xy in zip(self.original+self.pool+self.held,
                          [(0,0),(1,0),(.5,-1),(0,1),(0,0)],strict=True):
            row["features"]=np.array(xy,dtype=float)
        fit=repeat.experiment(self.original,self.pool,self.held)
        first,second=fit["holdout"]["passes"]
        self.assertEqual(first["added"],[self.pool[0]["sha256"]])
        self.assertEqual(second["added"],[self.pool[1]["sha256"]])
        self.assertEqual(second["total"],2)
        self.assertFalse(fit["deployable"] or fit["canClick"])
        for creator, group in fit["folds"].items():
            held={r["sha256"] for r in self.pool if r["creator"]==creator}
            self.assertFalse(any(held.intersection(p["added"]) for p in group["passes"]))
        self.held[0]["features"]+=5.
        self.assertEqual(fit["weights"],repeat.experiment(self.original,self.pool,self.held)["weights"])
        with self.assertRaises((KeyError,ValueError)):
            repeat.vision.predict(fit,self.held[0]["features"])

    def test_no_extra_copy_if_unresolved_and_no_repeat_if_correct(self):
        value=repeat.experiment(self.original,self.pool,self.held)
        self.assertEqual(value["holdout"]["passes"][1]["added"],[])
        self.assertEqual(value["holdout"]["passes"][1]["total"],1)
        self.pool[0]["features"]*=0
        clean=repeat.experiment(self.original,self.pool,self.held)
        self.assertEqual(clean["weights"],research.vision.fit(self.original))
        self.assertEqual(clean["holdout"]["passes"][1]["total"],0)

    def test_replay_rejects_leakage_between_archive_and_development(self):
        for key in ("creator","match","sourceSha","signature"):
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.setUp()
                self.pool[0][key]=self.original[0][key]
                repeat.experiment(self.original,self.pool,self.held)

    def test_train_on_misses_once_and_do_not_package(self):
        result = self.run_fit()
        self.assertEqual(result,self.run_fit())
        self.assertEqual(result["holdout"]["added"],[self.pool[0]["sha256"]])
        self.assertEqual(result["folds"]["a3"]["added"],[])
        self.assertFalse(result["deployable"] or result["canClick"])
        with self.assertRaises((KeyError,ValueError)):
            research.vision.predict(result,self.held[0]["features"])
        self.held[0]["features"] *= -1
        self.assertEqual(result["weights"],self.run_fit()["weights"])

    def test_even_unused_easy_examples_cannot_overlap(self):
        for key in ("sha256","match","creator","sourceSha","signature"):
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.setUp()
                self.held[0][key]=self.pool[1][key]
                self.run_fit()

    def test_refuse_duplicate_training_or_unreviewed_labels(self):
        with self.assertRaises(ValueError):
            research.experiment(self.original,self.pool+self.pool,self.held)
        self.pool[0]["label"]="self"
        with self.assertRaises(ValueError):
            self.run_fit()
        with self.assertRaises(ValueError):
            research.experiment(self.original,self.pool[1:],self.held)


if __name__=="__main__":
    unittest.main()
