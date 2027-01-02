"""Outcome-free R10 snapshots generated in temporary directories."""
from copy import deepcopy
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "tools"), str(HERE)]
import ark_equal_features as model
import test_ark_equal_offer as fixture


def frame():
    ti, tf, actions = fixture.sample()
    # Life 9, funds 6, tier 4, two free slots. One board piece and one
    # hand piece. Additional occupied slots need not be UNIT tokens.
    g = tf[0]
    g[6], g[10], g[11], g[12], g[16] = 3/16, 8/10, 1/3, 2/18, 1/8
    ti[1][7:9] = [1,2]
    ti[3][7:9] = [3,4]
    tf[1][7], tf[3][9], tf[4][7] = .5, 1, .5
    for code, zone in ((1,1),(4,2)):
        t, f = [0]*12, [0.]*32
        t[0], t[1], t[11] = 1, code, zone
        f[1], f[2], f[4], f[13] = 4/6, .5, int(code==4), .5 if zone == 1 else 0
        f[13+zone] = 1
        ti.append(t)
        tf.append(f)
    tf[4][9] = 1
    # Another visible copy of replacement 3. Only one copy is a candidate.
    ti.append(ti[3][:])
    ti[-1][5] = 7
    tf.append(tf[3][:])
    for b in range(1,27):
        t, f = [0]*12, [0.]*32
        t[0], t[1] = 3, b
        f[0] = 1/6 if b in (1,2,3,4) else 0
        f[4], f[10] = int(b == 4), 1
        ti.append(t)
        tf.append(f)
    return ti, tf, actions


class EqualFeatureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.cards = {code: dict(baseId=v["baseId"], tier=4, isGolden=code==5, isDiy=False,
                                 profession="MEDIC" if code in (3,4) else "CASTER")
                      for code,v in fixture.BOOK.items()}
        for p in (patch.object(model, "_cards", return_value=(self.cards, {"four"})),
                  patch.object(model.offer, "_catalog", return_value=fixture.BOOK)):
            p.start()
            self.addCleanup(p.stop)

    def write(self, *rows):
        fixture.EqualOfferTests.write(self, *rows)

    def point(self, row):
        self.write(row)
        result = model.offer.first(self.path)
        self.assertIsNotNone(result)
        return result

    def vector(self, row):
        return model.features(self.path, self.point(row))

    def test_pre_choice_counts_pair_delta_and_masked_bond(self):
        result = self.vector(frame())
        self.assertEqual(len(model.INPUTS), len(set(model.INPUTS)))
        self.assertEqual(len(model.INPUTS), len(result))
        self.assertTrue(all(type(v) is float and math.isfinite(v) for v in result))
        self.assertEqual([9,3,2,4,3,1,8,1,1, 4,4,1,0,1,0,0,1,-1,1,3],result)

    def test_sold_duplicates_and_disabled_bonds_do_not_count(self):
        row = frame()
        row[1][7][5] = 1
        row[1][11][4] = 0
        x = dict(zip(model.INPUTS,self.vector(row)))
        self.assertEqual(0, x["changedOtherShelf"])
        self.assertEqual(0, x["bondDelta"])

    def test_elite_alone_is_owned_but_not_an_ordinary_pair(self):
        ti, tf, acts = frame()
        ti[5][1] = 5
        tf[5][0], tf[5][2], tf[5][3] = 1, 0, 1
        tf[1][7], tf[1][8] = 0, 1
        result = dict(zip(model.INPUTS,self.vector((ti,tf,acts))))
        self.assertEqual(1, result["originalOwned"])
        self.assertEqual(0, result["originalPair"])

    def test_seed_team_outcomes_and_suffix_are_not_inputs(self):
        q = self.point(frame())
        expected = model.features(self.path, q)
        q.update(seed=500, cohort="irrelevant", team=[1], block=44, result=False, hcl=True)
        poison = frame()
        poison[2][0][3] = float("nan")
        self.write(frame(), poison)
        self.assertEqual(expected, model.features(self.path, q))
        self.assertFalse((self.path/"games.json").exists())
        self.assertFalse((self.path/"a.i16").exists())

    def test_slot_renumbering_changes_binding_not_features(self):
        row = frame()
        q = self.point(row)
        expected = model.features(self.path, q)
        row[0][1][5], row[0][3][5] = row[0][3][5], row[0][1][5]
        replacement = self.point(row)
        self.assertEqual(expected, model.features(self.path, replacement))
        with self.assertRaises(ValueError):
            model.features(self.path, q)

    def test_swapped_or_tampered_markers_rejected(self):
        original = self.point(frame())
        for key, value in (("step",False),("count",8),("round",11),("gold",10),("room",1),
                           ("fingerprint","a"*64),("expected",True),("alternative",2),
                           ("price",2),("changed.code",2),("original.slot",0),
                           ("changed.score",6.1),("original.price",4),("changed.core",0)):
            with self.subTest(key=key):
                q = deepcopy(original)
                if "." in key:
                    field, sub = key.split(".")
                    q[field][sub] = value
                else:
                    q[key] = value
                with self.assertRaises(ValueError):
                    model.features(self.path,q)

    def test_refingerprinted_holdings_and_shop_conflicts(self):
        for pos, key, value in ((1,7,0),(3,8,1),(5,2,0),(5,13,0),(5,14,0),(6,3,1),
                                (0,11,0),(0,16,0),(0,12,0),(1,9,1),(5,0,1),(4,7,0)):
            with self.subTest(pos=pos,key=key):
                row = frame()
                row[1][pos][key] = value
                with self.assertRaises(ValueError):
                    self.vector(row)

    def test_corrupt_bonds_and_nonfinite_values(self):
        for case in ("duplicate","unknown","missing","nonfinite"):
            with self.subTest(case=case):
                ti, tf, acts = frame()
                if case == "duplicate":
                    ti[8][1] = 2
                elif case == "unknown":
                    ti[3][7] = 100
                elif case == "missing":
                    ti.pop()
                    tf.pop()
                else:
                    tf[8][0] = float("nan")
                with self.assertRaises(ValueError):
                    self.vector((ti,tf,acts))

    def test_first_seat_boundary_rejects_otherwise_identical_frame(self):
        original = self.point(frame())
        self.write(fixture.sample(9),fixture.sample(1),frame())
        q = model.offer._select(2,original["expected"],model._inputs(self.path,2))
        with self.assertRaises(ValueError):
            model.features(self.path,q)


if __name__ == "__main__":
    unittest.main()
