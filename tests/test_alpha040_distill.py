"""Data separation and seat-specific masking checks without a native runtime."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import alpha040_distill as pilot
from alpha040_pair import combine, export


class DistillTests(unittest.TestCase):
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
