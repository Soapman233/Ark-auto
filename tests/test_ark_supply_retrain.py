"""Synthetic recording groups. No video or model files required."""
import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
try:
    import numpy as np
    import ark_supply_retrain as research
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

    def run_fit(self):
        return research.experiment(self.original,self.pool,self.held)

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
