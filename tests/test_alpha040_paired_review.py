"""No private runtime or third-party packages required."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from alpha040_paired_review import paired, lineup
from alpha040_seat_replay import effects


class PairedReview(unittest.TestCase):
    def test_paired_counts_and_exact_probability(self):
        a = dict.fromkeys(range(8),False)
        b = {s:s<6 for s in a}
        self.assertEqual(paired(a,b),dict(pairs=8,before=0,after=6,gains=6,losses=0,pTwoSided=2/64))
        self.assertEqual(paired(b,a)["losses"],6)
        self.assertEqual(paired(b,a)["pTwoSided"],2/64)
        self.assertEqual(paired(a,a)["pTwoSided"],1)
        self.assertEqual(paired({1:True,2:False},{1:False,2:True})["pTwoSided"],1)

    def test_block_mixed_seeds_and_unknown_values(self):
        for a,b in (({1:True},{2:True}),({1:None},{1:False}),({1:1},{1:True}),({},{})):
            with self.assertRaises(ValueError):
                paired(a,b)

    def test_toggles_keep_the_other_seats_fixed(self):
        # Either change alone wins. Both changes together lose.
        data = {0:False, 1:True, 2:True, 3:False}
        self.assertEqual(effects(["A","B"],data),
                         dict(A=dict(contexts=2,gains=[0],losses=[2]),
                              B=dict(contexts=2,gains=[0],losses=[1])))
        for bad in ({1:True,2:False,3:True}, {**data,2:0}):
            with self.assertRaises(ValueError):
                effects(["A","B"],bad)

    def test_missing_seat_is_not_a_loss_or_a_teammate(self):
        rows = {a:{(1,"meter"):dict(end=a!="trial"), (2,"meter"):dict(end=False),
                   (2,"other"):dict(end=True)} for a in ("base","guide","trial","credit")}
        del rows["guide"][2,"meter"]
        summary = lineup(rows,"meter",[1,0,20,4,0])
        self.assertEqual(summary["visible"]["trial"],2)
        self.assertEqual(summary["pairedSeats"],1)
        self.assertEqual(summary["end14"],dict(base=1,guide=1,trial=0,credit=1))
        self.assertEqual(summary["changes"]["trial-credit"]["gains"],1)
        self.assertEqual(summary["noTrainingSignal"],["late_buy","swap"])
        self.assertNotIn("end14",lineup(rows,"absent",[1]*5))
        with self.assertRaises(ValueError):
            lineup(rows,"meter",[True]*5)


if __name__=="__main__":
    unittest.main()
