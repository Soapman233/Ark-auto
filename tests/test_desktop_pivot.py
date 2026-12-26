"""Guardrails for the optional, once-per-session shop preference change."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from desktop_pivot import Pivot


class TestPivot(unittest.TestCase):
    def setUp(self):
        self.current = dict(id="a", status="rules", main="old", core=["X", "Y"])
        self.next = dict(id="b", status="rules", main="new", core=["P", "Q"])
        self.pivot = Pivot([self.current, self.next])

    def sample(self, rnd, *, names="PQ", layers=20, lp=10, disabled=(), seconds=45, inactive=()):
        chess = {name: {"name": name} for name in names}
        own = dict(lp=lp, hand=[dict(kind="chess", id=n) for n in names],
                   bonds=[dict(bondId="new", layers=layers, active=True)])
        visible = {"self": own, "match": dict(round=rnd, disabledBonds=list(disabled))}
        return self.pivot.consider(self.current, visible, chess, {"new": {"isCore": True}},
                                   inactive, seconds)

    def test_single_switch_in_consecutive_rounds(self):
        for rnd in (2, 3, 3, 5):
            self.assertIsNone(self.sample(rnd))
        self.assertEqual(self.sample(6), self.next)
        self.assertIsNone(self.sample(7))
        self.assertEqual(self.pivot.applied["round"], 6)

    def test_unsafe_or_unavailable(self):
        for args in (dict(names="P"), dict(names="XYPQ"), dict(layers=19), dict(seconds=31),
                     dict(lp=8), dict(disabled=["new"]), dict(inactive=["new"])):
            with self.subTest(args=args):
                self.pivot = Pivot([self.next])
                self.assertIsNone(self.sample(4))
                self.assertIsNone(self.sample(5, **args))
                self.assertIsNone(self.sample(6))

    def test_closed_window_and_study_only(self):
        self.assertIsNone(self.sample(10))
        self.assertIsNone(self.sample(11))
        self.pivot = Pivot([dict(self.next, status="study")])
        self.assertIsNone(self.sample(4))
        self.assertIsNone(self.sample(5))


if __name__ == "__main__":
    unittest.main()
