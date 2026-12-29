"""Frozen runner and recorded trade prices using only synthetic choices."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import alpha_clock_series as series
import alpha_queue_probe as probe


class ClockSeries(unittest.TestCase):
    def test_diagnostic_replay_cannot_overwrite_held_out_data(self):
        for guard in (False, True):
            folder, code = probe.render(guard)
            self.assertNotEqual(folder, series.OUT.parent/"holdout")
            self.assertNotIn(b"assessment080/holdout'", code)
            self.assertIn(f"seed:{probe.SEED}".encode(), code)
            self.assertIn(b"ps.privateView().shop", code)
            self.assertEqual(b"queueCheck.limit" in code, guard)
            self.assertEqual(b"queueCheck.stop" in code, guard)

    def test_cohorts(self):
        end = 0
        for name, (first, size) in series.PLANS.items():
            code = series.render(name)
            self.assertIn(f"first={first}", code)
            self.assertIn(f"length:{size+12}", code)
            self.assertIn(f"[[0,{size}],[{size},{size+12}]]", code)
            self.assertIn("applyQuote(ps,cands,proposed,", code)
            self.assertIn(f"original='{series.WEIGHT}'", code)
            self.assertIn(f"assessment080/{name}'", code)
            self.assertGreaterEqual(first, end)
            end = first + (size+12)*500

    def test_equipment_budget_at_threshold(self):
        options = [dict(kind="equip", item=2), dict(kind="end")]
        quote = dict(name="equip+award", proposed=0, legalEnd=True, veto=True, seconds=67,
                     evidence=dict(window=None))
        step = dict(round=10, options=options, selectedIndex=1, selected=options[1], quote=quote,
                    deploy=1, withoutEnd=False, reserve=12, left=67)
        series.verify_step(step)
        for bad in (dict(left=68), dict(quote=dict(quote, seconds=66)), dict(selectedIndex=0),
                    dict(quote=dict(quote, proposed=False)), dict(deploy=0), dict(withoutEnd=True),
                    dict(quote=dict(quote, veto=1)), dict(quote=dict(quote, name="sell+award"))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                series.verify_step(dict(step, **bad))

    def test_merge_price_without_end(self):
        action = dict(kind="buy", idx=3)
        window = dict(reason="twoPairs", price=44.7, base=38.8, slot=3)
        quote = dict(name="buy+bonus", proposed=0, legalEnd=False, veto=False, seconds=70.7,
                     evidence=dict(window=window))
        step = dict(round=15, options=[action], selectedIndex=0, selected=action, quote=quote,
                    deploy=1, withoutEnd=True, reserve=26, left=50)
        series.verify_step(step)
        with self.assertRaisesRegex(ValueError, "Unpriced trade"):
            series.verify_step(dict(step, quote=None))
        window["slot"] = 2
        with self.assertRaisesRegex(ValueError, "merge price"):
            series.verify_step(step)


if __name__ == "__main__":
    unittest.main()
