"""Synthetic, standard-library checks for an outcome-blind offer selector."""
from copy import deepcopy
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_equal_offer as offer


def card(code, base, core=False):
    return dict(name=f"unit {code}", baseId=base, tier=4, core=core)


BOOK = {1: card(1, "one"), 2: card(2, "two"), 3: card(3, "three"),
        4: card(4, "four", True), 5: card(5, "one")}


def sample(rnd=10):
    ti = [[0] * 12 for _ in range(5)]
    tf = [[0.] * 32 for _ in ti]
    ti[0][3:5] = [rnd, 1]
    tf[0][1:4] = [6 / 20, 9 / 40, 4 / 6]
    tf[0][9] = 2 / 10
    # The candidate order and native shop positions are deliberately different.
    for i, slot in enumerate((5, 8, 1, 2), 1):
        ti[i][:2], ti[i][5] = [2, i], slot
        tf[i][0] = tf[i][3] = tf[i][14] = 1
        tf[i][2], tf[i][6] = 3 / 5, 4 / 6
    # kind, source token, operator, score, item
    actions = [[0,-1,0,0,0], [1,1,1,9,0], [1,2,2,4,0], [1,3,3,6,0],
               [1,4,4,3,0], [2,-1,0,1,0], [3,-1,0,2,0]]
    return ti, tf, actions


def identity(row, index, code):
    row[0][index][1] = row[2][index][2] = code


class EqualOfferTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        catalog = patch.object(offer, "_catalog", return_value=BOOK)
        catalog.start()
        self.addCleanup(catalog.stop)

    def write(self, *samples):
        def dump(name, fmt, entries):
            data = b"".join(struct.pack("<" + fmt, *values) for values in entries)
            (self.path / name).write_bytes(data)
        dump("round.i16", "h", [(ti[0][3],) for ti, _, _ in samples])
        dump("kc.i32", "i", [(len(acts),) for _, _, acts in samples])
        dump("tn.u8", "B", [(len(ti),) for ti, _, _ in samples])
        dump("ti.i16", "12h", [t for ti, _, _ in samples for t in ti])
        dump("tf.f16", "32e", [t for _, tf, _ in samples for t in tf])
        acts = [a for _, _, actions in samples for a in actions]
        for name, fmt, col in [("ct.u8","B",0), ("cA.u16","H",2), ("lg.f32","f",3), ("cI.u16","H",4)]:
            dump(name, fmt, [(a[col],) for a in acts])
        dump("cp.i16", "2h", [(a[1], -1) for a in acts])

    def query(self, *samples):
        self.write(*samples)
        return offer.first(self.path)

    def test_first_qualified_decision_and_highest_legal_logit(self):
        skip = sample()
        skip[2][-1][3] = 12
        result = self.query(sample(9), skip, sample(), sample())
        self.assertEqual([2,10,7,1,3,6,2,3,9,4], [result[k] for k in
                         ("step","round","count","expected","alternative","gold","room","price","life","level")])
        for key, index, slot in (("original",1,4), ("changed",3,0)):
            self.assertEqual(dict(BOOK[index], code=index, slot=slot, price=3, index=index,
                                  score=sample()[2][index][3]), result[key])
        self.assertEqual(offer._inputs(self.path, 2)[-1], result["fingerprint"])
        self.assertEqual(result, json.loads(json.dumps(result)))
        self.assertEqual(result, self.query(sample(9), skip, sample()))

    def test_tie_by_candidate_not_slot_and_core_alternative_allowed(self):
        row = sample()
        row[2][2][3] = row[2][3][3] = 9
        result = self.query(row)
        self.assertEqual((1,2), (result["expected"], result["alternative"]))
        row[2][4][3] = 10
        self.assertIsNone(self.query(row))
        row[2][1][3] = 11
        self.assertTrue(self.query(row)["changed"]["core"])

    def test_prior_sell_disqualifies_only_current_round(self):
        sale = sample()
        sale[2][5][3] = 10
        self.assertIsNone(self.query(sale, sample()))
        sale[0][0][3] = 9
        self.assertEqual(1, self.query(sale, sample())["step"])

    def test_reset_and_next_round_stop_before_next_seat(self):
        for prefix in [(9,1), (9,11), (10,0)]:
            with self.subTest(prefix=prefix):
                first = sample(prefix[0])
                first[2][-1][3] = 12
                self.assertIsNone(self.query(first, sample(prefix[1]), sample()))

    def test_empty_hand_space_pending_sale_offer_or_overflow(self):
        for pos, value in [(1,.1),(2,0),(3,0),(8,1/3),(9,0),(17,.5),(26,.2),(30,.5),(31,1)]:
            with self.subTest(feature=pos):
                row = sample()
                row[1][0][pos] = value
                self.assertIsNone(self.query(row))
        row = sample()
        row[0].append([1,2] + [0]*9 + [3])
        row[1].append([0.]*32)
        self.assertIsNone(self.query(row))
        row[0][-1][0] = 4
        self.assertIsNotNone(self.query(row))

    def test_ineligible_operators_and_items(self):
        for i in (1,3):
            for feature, value in [(0,0),(1,1),(2,.4),(2,0),(3,0),(5,1),(10,1),(14,0),(15,1)]:
                with self.subTest(index=i, feature=feature):
                    row = sample()
                    row[1][i][feature] = value
                    result = self.query(row)
                    if i == 1:
                        self.assertIsNone(result)
                    else:
                        self.assertEqual(2, result["alternative"])
            row = sample()
            identity(row,i,0)
            row[2][i][4] = row[0][i][2] = 25
            row[1][i][0:2] = [0,1]
            result = self.query(row)
            if i == 1:
                self.assertIsNone(result)
            else:
                self.assertEqual(2, result["alternative"])

    def test_same_operator_another_copy_or_rank_and_diy_do_not_qualify(self):
        row = sample()
        for i, code in [(2,1),(3,5),(4,99)]:
            identity(row,i,code)
        self.assertIsNone(self.query(row))
        row = sample()
        identity(row,1,99)
        self.assertIsNone(self.query(row))
        self.assertEqual(1, self.query(row, sample())["step"])

    def test_ambiguous_or_wrong_pointer_rejected(self):
        for wrong in ("slot","pointer","code","phase","tier","duplicate"):
            with self.subTest(wrong=wrong):
                row = sample()
                if wrong == "slot":
                    row[0][3][5] = row[0][1][5]
                elif wrong == "pointer":
                    row[2][3][1] = -1
                elif wrong == "code":
                    row[2][3][2] = 2
                elif wrong == "phase":
                    row[0][0][4] = 2
                elif wrong == "tier":
                    row[1][3][6] = .5
                else:
                    row[2].append(deepcopy(row[2][1]))
                with self.assertRaises(ValueError):
                    self.query(row)

    def test_no_suffix_reads_and_bad_current_data_rejected(self):
        row = sample()
        row[2][2][3] = float("nan")
        self.assertEqual(0, self.query(sample(), row)["step"])
        with self.assertRaises(ValueError):
            self.query(row)
        for name in ["round.i16","kc.i32","ct.u8","lg.f32","ti.i16","cI.u16","cp.i16"]:
            with self.subTest(file=name):
                self.write(sample())
                path = self.path / name
                path.write_bytes(path.read_bytes()[:-1])
                with self.assertRaises(ValueError):
                    offer.first(self.path)


class CatalogTests(unittest.TestCase):
    def test_diy_excluded_even_if_display_name_matches(self):
        rows = {key:dict(chessId=key, name="same", tier=4, isDiy=key == "d", baseId=key) for key in "abcd"}
        with patch.object(offer, "_vocabulary", return_value=(list(rows),{"b":"same"})), \
                patch.object(offer, "_read",return_value=rows):
            result = offer._catalog.__wrapped__()
        self.assertEqual([1,2,3], list(result))
        self.assertFalse(result[1]["core"])
        self.assertTrue(result[2]["core"])


if __name__ == "__main__":
    unittest.main()
