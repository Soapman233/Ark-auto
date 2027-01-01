"""Data separation and seat-specific masking checks without a native runtime."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import alpha040_distill as pilot
from alpha040_pair import combine, export, student_reference, shared_baseline


class DistillTests(unittest.TestCase):
    def test_low_gold_margin_uses_funds_and_competing_kinds_only(self):
        guard = pilot.low_gold_guard
        self.assertEqual(guard(0, 7, 0, .13), .13)
        self.assertEqual(guard(0, 8, 2, .8), .2)
        self.assertEqual(guard(2, 2, 1, .5), .2)
        self.assertEqual(guard(2.0005, 0, 6, 0.), 0.)
        for args in [(3, 7, 0), (0, 8, 8), (0, 1, 3), (0, 14, 0), (0, 2, 10)]:
            self.assertIsNone(guard(*args, .1))
        for args in [(0, -1, 0, 0.), (0, 2, 16, .1), (-1, 0, 2, .1),
                     (0, 0, 2, float("nan")), (float("inf"), 0, 2, .1)]:
            self.assertRaises(ValueError, guard, *args)

    def test_compare_two_students_reuses_only_the_same_audited_teacher(self):
        def block(s, won):
            check = dict(greedySteps=54, decisions=54)
            base = dict(win=True, hid=True, hcl=False, bans=["a"], bands=["x"])
            plan = dict(seed=15, games=1, teacher="ref", models=dict(base="ref-mask", candidate=s+"-mask"),
                        greedy=True, student=s)
            return dict(plan=plan, checks=dict(base=check, candidate=dict(check)),
                        byMatch=dict(base={"15":base}, candidate={"15":dict(base, hcl=won)}))
        old, new = block("old", False), block("new", True)
        out = student_reference([new], [old])
        self.assertEqual(out["matches"], 1)
        self.assertEqual(out["scores"]["hcl"]["gains"], [15])
        self.assertFalse(new["byMatch"]["base"]["15"]["hcl"])
        for key, wrong in (("seed", 14), ("games", 4), ("teacher", "other"),
                           ("greedy", False), ("models", {"base":"other"})):
            self.assertRaisesRegex(ValueError, "shared reference", shared_baseline,
                                   dict(new["plan"], **{key:wrong}), old["plan"])
        self.assertRaisesRegex(ValueError, "Identical challengers", student_reference, [new], [new])
        old["byMatch"]["base"]["15"]["hcl"] = True
        self.assertRaisesRegex(ValueError, "reference drift", student_reference, [new], [old])
        old["checks"]["candidate"]["greedySteps"] = 0
        self.assertRaisesRegex(ValueError, "not verified", student_reference, [new], [old])

    def test_team_credit_needs_independent_episodes_and_consistent_votes(self):
        def rows(seed, win, hidden, cleared):
            return [dict(seed=seed, real=dict(win=win, hid=hidden, hcl=cleared, coop=dict(seat=i)))
                    for i in range(4)]
        won = rows(1, True, True, True)
        lost = rows(2, True, True, False)
        main = rows(3, False, False, False)
        result = pilot.team_advantages(won + lost + main)
        self.assertEqual(len(result), 3)
        self.assertGreater(result[1], result[2])
        self.assertGreater(result[2], result[3])
        for bad in (won + won, won + lost[:3], won + rows(4, True, True, True),
                    won + rows(5, False, True, True), won + rows(6, True, True, 1)):
            self.assertRaises(ValueError, pilot.team_advantages, bad)
        lost[1]["real"]["hcl"] = True
        self.assertRaises(ValueError, pilot.team_advantages, won + lost)

    def test_greedy_audit_needs_verified_steps_and_separate_reports(self):
        row = dict(bands=[], bans=[], win=True, hid=True, hcl=False)
        a = dict(plan=dict(games=1, seed=51, teacher="t", student="s", models={}, greedy=True),
                 byMatch=dict(base={"51":row}, candidate={"51":row}))
        self.assertRaisesRegex(ValueError, "not verified", combine, [a])
        a["checks"] = {k:dict(greedySteps=12, decisions=12) for k in ("base","candidate")}
        self.assertTrue(combine([a])["greedy"])
        other = dict(a, plan=dict(a["plan"], seed=52, greedy=False))
        self.assertRaisesRegex(ValueError, "Mixed policies", combine, [a, other])
        a["byMatch"]["candidate"]["51"] = dict(row, hid=False, hcl=True)
        self.assertRaisesRegex(ValueError, "Invalid team", combine, [a])

    def test_matched_games_count_once_across_blocks(self):
        left = dict(bands=[], bans=[], win=True, hid=True, hcl=False)
        right = dict(left, hcl=True)
        a = dict(plan=dict(games=1, seed=51, teacher="t", student="s", models={}),
                 byMatch=dict(base={"51":left}, candidate={"51":right}))
        b = dict(plan=dict(a["plan"], seed=52), byMatch=dict(base={"52":right}, candidate={"52":left}))
        result = combine([a,b])
        self.assertEqual(result["matches"], 2)
        hc = result["scores"]["hcl"]
        self.assertEqual((hc["gains"],hc["losses"],hc["exactTwoSided"]), ([51],[52],1.0))
        self.assertIsNone(result["scores"]["win"]["bootstrap95"])
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            combine([a,a])
        b["plan"]["student"] = "other"
        with self.assertRaisesRegex(ValueError, "Mixed policies"):
            combine([a,b])

    def test_two_views_share_candidates_and_pool(self):
        full = dict(tmu=1, tmf=2, tp=3, ly=4, lyk=5, cmask=6)
        self.assertEqual(pilot.missing(full), dict(tp=3, ly=4, lyk=5, cmask=6))
        self.assertEqual(len(full), 6)

    def test_seeds_come_from_records_and_must_match_plan(self):
        with TemporaryDirectory() as path:
            folder = Path(path)
            plan = dict(models=pilot.reference.EXPECTED, engine="e", settings={},
                        args=["engine","out","policy","1","50","econ-v0.4.0","0"])
            games = [dict(seed=50, band=k, start=i*10, n=10)
                     for i,k in enumerate(["band_bonus","b","c","d"])]
            status = dict(games=4, errors=0, gen=dict(errors=0, applied=4, fallback=0))
            for name, obj in (("games.json", dict(games=games)), ("engine.log", status), ("plan.json", plan)):
                (folder/name).write_text(json.dumps(obj), encoding="utf8")
            self.assertEqual(pilot.provenance([folder])[0]["seeds"], [50])
            with self.assertRaisesRegex(ValueError, "Wrong teacher"):
                pilot.provenance([folder], greedy=True)
            plan["args"][6] = "1"
            (folder/"plan.json").write_text(json.dumps(plan), encoding="utf8")
            self.assertEqual(pilot.provenance([folder], greedy=True)[0]["seeds"], [50])
            with self.assertRaisesRegex(ValueError, "Wrong teacher"):
                pilot.provenance([folder])
            plan["args"][6] = "0"
            (folder/"plan.json").write_text(json.dumps(plan), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "distinct matches"):
                pilot.provenance([folder, folder])
            plan["args"][4] = "49"
            (folder/"plan.json").write_text(json.dumps(plan), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Unexpected seeds"):
                pilot.provenance([folder])
            games[1]["band"] = "band_bonus"
            with self.assertRaisesRegex(ValueError, "Multiple bonus"):
                pilot.seed_rows(games)

    def test_both_projection_terms_zero_and_every_frozen_parameter_identical(self):
        spec = json.dumps(dict(tensors=[["tm_proj.bias",[1]], ["out.weight",[1]],
                                       ["tm_proj.weight",[2]], ["emb.weight",[1]]])).encode()
        before = b"1234"*5
        after = before[:4]+b"9999"+before[8:]
        with TemporaryDirectory() as path:
            dest = Path(path)/"candidate"
            export(before, after, spec, dest)
            self.assertEqual(dest.read_bytes(), bytes(4)+b"9999"+bytes(8)+b"1234")
            with self.assertRaisesRegex(ValueError, "frozen"):
                export(before, after[:-1]+b"5", spec, dest)


if __name__ == "__main__":
    unittest.main()
