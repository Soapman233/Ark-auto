"""Synthetic R13 choices. No device, learned model, trajectory results or runtime assets."""
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_swap_roster as roster


def record(base, elite=False, *, diy=False):
    return dict(name=base, profession="MEDIC", isDiy=diy, baseId=base, chessId=base+("+" if elite else ""),
                isGolden=elite, tier=5)


class SwapRoster(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.book = {1: record("a"), 2: record("a", True), 3: record("b"), 4: record("c"),
                     5: record("d", diy=True)}
        catalog = patch.object(roster, "_catalog", return_value=(self.book, {"a", "a+", "b"}, 8))
        catalog.start()
        self.addCleanup(catalog.stop)
        self.cfg = dict(ECON_COOP_BANDS="band_bonus,b,c,d", ECON_SWAP="8:8:3",
                        ECON_MODE="mode_multi_abyss", ECON_VERSION="act3autochess@V3_1_1")
        self.codes = [(2, 1, [8, 5]), (3, 2, [])]
        self.rows = [[0.]*144 for _ in range(2)]
        self.rows[0][143] = 1.
        self.rows[1][137:142] = [0., 1., 0., 2., 0.]
        self.cp = [(-1, -1), (2, 1)]

    def write(self):
        def dump(name, fmt, rows):
            (self.path / name).write_bytes(b"".join(struct.pack("<"+fmt, *row) for row in rows))

        plan = dict(args=["x", "x", "policy", "1", "8", "net", "1", "1"], settings=self.cfg)
        (self.path / "plan.json").write_text(json.dumps(plan), encoding="utf8")
        ti, tf = [[0]*12], [[0.]*32]
        ti[0][3:5] = [13, 1]
        for code, zone, items in self.codes:
            card = self.book[code]
            i, f = [0]*12, [0.]*32
            i[:2], i[11] = [1, code], zone
            i[2:2+len(items)] = items
            alike = [(self.book[k]["isGolden"], z) for k, z, _ in self.codes
                     if self.book[k]["baseId"] == card["baseId"]]
            f[0], f[1], f[5] = card["isGolden"], card["tier"]/6, len(items)/2
            f[2] = sum(not elite for elite, _ in alike)/2
            f[3] = any(elite for elite, _ in alike)
            f[13] = sum(z == 1 for _, z in alike)/2
            ti.append(i)
            tf.append(f)
        # An earlier Layout also occupies ly rows. No data after this swap.
        dump("round.i16", "h", [(12,), (13,)])
        dump("kc.i32", "i", [(2,), (2,)])
        dump("ct.u8", "B", [(14,), (14,), (15,), (15,)])
        dump("tn.u8", "B", [(1,), (len(ti),)])
        dump("ti.i16", "12h", [[0]*12] + ti)
        dump("tf.f16", "32e", [[0.]*32] + tf)
        dump("cp.i16", "2h", [(-1, -1)]*2 + self.cp)
        dump("lg.f32", "f", [(1.,), (2.,), (0.,), (3.,)])
        dump("ly.f16", "144e", [[4.]*144]*2 + self.rows)

    def inspect(self):
        self.write()
        return roster.extract(self.path)["options"][1]

    def test_replacing_one_core_with_another_counts_as_loss(self):
        option = self.inspect()
        self.assertEqual(option["risks"], dict(removesLastCore=True, coreDelta=0, sameBase=False,
                                               benchesEquipped=True, benchesElite=True))
        self.assertEqual([8, 5], option["outgoing"]["items"])
        self.assertEqual(1, option["outgoing"]["fieldCopies"])
        self.assertEqual(0, option["incoming"]["fieldCopies"])
        self.assertEqual("b", option["incoming"]["baseId"])
        self.assertEqual("MEDIC", option["incoming"]["profession"])

    def test_stay_is_always_zero_and_preferred_swap_index_is_preserved(self):
        self.write()
        state = roster.ark_swap_value.extract(self.path)
        row = roster.extract(self.path, state)
        self.assertEqual((1, 1, 2), (row["step"], row["expected"], row["count"]))
        stay = row["options"][0]
        self.assertFalse(any(stay["risks"].values()))
        self.assertIsNone(stay["incoming"])
        self.assertIsNone(stay["outgoing"])
        self.assertEqual(row, json.loads(json.dumps(row)))

    def test_same_base_and_reserve_counts(self):
        self.codes[1] = (1, 2, [])
        self.codes.append((1, 3, []))
        option = self.inspect()
        self.assertTrue(option["risks"]["sameBase"])
        self.assertFalse(option["risks"]["removesLastCore"])
        for c in [option["incoming"], option["outgoing"]]:
            self.assertEqual((1, 2), (c["fieldCopies"], c["otherCopies"]))

    def test_multiple_copies_on_board_and_last_fielded_with_backup(self):
        self.codes.extend([(1, 1, []), (1, 2, [])])
        option = self.inspect()
        self.assertEqual(2, option["outgoing"]["fieldCopies"])
        self.assertFalse(option["risks"]["removesLastCore"])
        self.assertEqual(1, option["risks"]["coreDelta"])
        self.codes[2] = (1, 3, [])
        self.codes[1] = (4, 2, [])
        option = self.inspect()
        self.assertTrue(option["risks"]["removesLastCore"])
        self.assertEqual(-1, option["risks"]["coreDelta"])
        self.assertEqual(2, option["outgoing"]["otherCopies"])

    def test_no_future_dependency_or_uid_invention(self):
        original = self.inspect()
        for filename in ("games.json", "a.i16", "boards.jsonl", "detail.jsonl", "engine.log"):
            (self.path / filename).write_bytes(b"not JSON")
        self.assertEqual(original, roster.extract(self.path)["options"][1])
        self.assertNotIn("uid", original["incoming"])

    def test_reject_invalid_pointers(self):
        for index, pair in [(0, (2, 1)), (1, (-1, -1)), (1, (1, 2)), (1, (0, 1)), (1, (2, 44))]:
            initial, self.cp[index] = self.cp[index], pair
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                self.inspect()
            self.cp[index] = initial

    def test_reject_disagreeing_candidate_or_prior_swap(self):
        for column in (137, 138, 139, 140, 141, 142, 143):
            self.rows[1][column] += 1
            with self.subTest(column=column), self.assertRaises(ValueError):
                self.inspect()
            self.rows[1][column] -= 1

    def test_bad_copies_gear_and_missing_tokens(self):
        self.write()
        data = bytearray((self.path / "tf.f16").read_bytes())
        struct.pack_into("<e", data, (2*32+13)*2, 0.)
        (self.path / "tf.f16").write_bytes(data)
        with self.assertRaisesRegex(ValueError, "UNIT"):
            roster.extract(self.path)
        self.codes[0] = (2, 1, [8, 10])
        with self.assertRaisesRegex(ValueError, "UNIT"):
            self.inspect()
        (self.path / "cp.i16").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "Truncated"):
            roster.extract(self.path)

    def test_wrong_state_or_outside_first_seat(self):
        self.write()
        state = roster.ark_swap_value.extract(self.path)
        with self.assertRaisesRegex(ValueError, "Different R13"):
            roster.extract(self.path, dict(state, expected=0))
        (self.path / "round.i16").write_bytes(struct.pack("<2h", 12, 14))
        self.assertIsNone(roster.extract(self.path))
        self.cfg["ECON_COOP_BANDS"] = "b,band_bonus,c,d"
        with self.assertRaisesRegex(ValueError, "Incompatible"):
            self.inspect()

    def test_diy_identity_requires_exact_public_draft(self):
        self.codes[1] = (5, 2, [])
        self.write()
        table = self.path / "engine"
        table.mkdir()
        form = record("chosen", diy=True)
        cand = dict(charId="character", skillIndex=1, uniEquipId="x", forms=[dict(rec=form)])
        data = dict(version=self.cfg["ECON_VERSION"], tiers={"5": dict(slots=["d"], cands=[cand])})
        (table / "diy_v3_1_1.json").write_text(json.dumps(data), encoding="utf8")
        st = dict(seed=8, band="band_bonus", round=13, diy=[[5, "character", 1, "x", "d"]])
        with patch.object(roster, "RUNTIME", self.path):
            for expected in ("x", "wrong"):
                st["diy"][0][3] = expected
                line = '{"q":' + json.dumps(dict(st=st)) + ',"a":bad}'
                (self.path / "boards.jsonl").write_text(line, encoding="utf8")
                if expected == "x":
                    piece = roster.extract(self.path)["options"][1]["incoming"]
                    self.assertEqual(("chosen", "d", True), (piece["name"], piece["baseId"], piece["diy"]))
                else:
                    with self.assertRaisesRegex(ValueError, "DIY"):
                        roster.extract(self.path)


if __name__ == "__main__":
    unittest.main()
