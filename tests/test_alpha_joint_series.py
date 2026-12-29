"""The four-seat policy trials must keep their opening and executable-action rules."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import alpha_joint_series as series


class SeriesTests(unittest.TestCase):
    def test_frozen_cohorts(self):
        with TemporaryDirectory() as folder, patch.object(series, "WORK", Path(folder)):
            def simulation(src):
                return src.split("function model(", 1)[1].split("async function execute(")[0]
            original = simulation(series.SOURCE.read_text("utf8"))
            for name, first, count, balanced, model in (
                ("executable", 1794800000, 38, 26, series.ORIGINAL),
                ("repeat", 1796000000, 38, 26, series.TEMPO),
                ("confirm", 1797100000, 64, 52, series.CHAIN),
            ):
                src = series.runner(name).read_text("utf8")
                self.assertIn(f"first={first}", src)
                self.assertIn(f"length:{count}", src)
                self.assertIn(f"index<{balanced}?", src)
                self.assertIn(f"[[0,{balanced}],[{balanced},{count}]]", src)
                self.assertIn(f"original='{model}'", src)
                self.assertIn(f"assessment079/{name}'", src)
                self.assertEqual(simulation(src).replace("../../../../", "../"), original)
            script = series.runner("repeat")
            script.write_text("changed", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "runner changed"):
                series.runner("repeat")

    def test_conditional_paired_counts_and_duplicates(self):
        def outcome(win):
            return dict(win=win, hidden=False, formed=True, alive=True)
        rows = [dict(seed=i, baseline=outcome(i==0), candidate=outcome(i!=0)) for i in range(7)]
        result = series.compare(rows)
        self.assertEqual(result["win"], dict(reference=1, candidate=6, gains=6, losses=1, exactTwoSided=.125))
        self.assertEqual(result["hidden"]["exactTwoSided"],1.)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            series.compare(rows + rows[:1])
        rows[0]["candidate"]["win"] = 1
        with self.assertRaisesRegex(ValueError, "Nonboolean"):
            series.compare(rows)

    def test_confirmatory_set_accepts_only_chain(self):
        with self.assertRaisesRegex(ValueError, "Unknown arm"):
            series.run("confirm", "tempo", False)

    def test_multiple_overruns_do_not_count_as_multiple_rounds(self):
        def step(kind, left, cost):
            return dict(round=11, selected=dict(kind=kind,item=155), left=left, cost=cost, reserve=12,
                        equipment=[dict(uid=155,id="chess_item_4_01_e_a",kind="item")])
        trace = [step("equip",26.377,5.8),step("offer",20.577,5.9),step("offer",14.677,5.9),
                 step("offer",8.777,5.9),step("end",2.877,0)]
        with patch.object(series, "read", return_value=dict(trace=trace)):
            counts = series.timing(["example"])
            self.assertEqual(counts, dict(games=1, breachRounds=1, first_offer=1, trigger_equip=1,
                                           equipment=1, belowDesktopEquipBudget=1))
            trace[0]["equipment"] *= 2
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                series.timing(["example"])


if __name__ == "__main__":
    unittest.main()
