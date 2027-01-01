"""Small artificial v3_1_1 dumps. No engine or model files required."""
import copy
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_final_board as audit


def write(path, obj):
    path.write_text(json.dumps(obj), encoding="utf8")


def piece(uid, ident):
    return dict(u=uid, id=ident, k="chess")


def fixture(last=14):
    # Put the court commander in a non-default seat and interleave the stream.
    bands = ["band_fund", "band_amiya", "band_bonus", "band_takecare"]
    settings = dict(ECON_VERSION="act3autochess@V3_1_1", ECON_MODE="mode_multi_abyss",
                    ECON_COOP_BANDS=",".join(bands))
    plan = dict(args=["engine", "out", "policy", "1", "42"], settings=settings)
    players = [[0, 1], [2, 3]] if last == 14 else [[0, 1], [3]]
    games, rows = [], []
    start = 0
    for seat, band in enumerate(bands):
        coop = dict(mode="mode_multi_abyss", seat=seat, seats=4, draft=list(enumerate(bands))[::-1],
                    pairs=[[14, players]])
        n = last if seat == 2 else 14
        lp = [[r, 20-seat, 4, 3, 8] for r in range(1, n+1)]
        real = dict(coop=coop, lp=lp, sw=[], lc=[], bonds=[["skillfulShip", 1, 10]])
        games.append(dict(seed=42, band=band, start=start, n=n, err=None, real=real))
        start += n
        for r in range(1, n+1):
            before = [["9,3", piece(1, "pepe_a")], ["9,4", piece(2, "pepe_b")],
                      ["9,5", piece(3, "silver_a")]]
            st = dict(seed=42, band=band, round=r, boss=r == 14, hidden=False,
                      shop=dict(level=4), lp=20-seat, board=before,
                      hand=[piece(4, "amiya_b"), None], temp=[piece(5, "monster_b")],
                      bonds={"skillfulShip": {"active": True}})
            after = [[1, "9,4", "RIGHT", "chess", "pepe_a", None],
                     [2, "9,5", "LEFT", "chess", "pepe_b", None],
                     [4, "9,3", "UP", "chess", "amiya_b", None],
                     [6, "9,6", "LEFT", "token", "dummy", 1]]
            rows.append(dict(q=dict(st=st), a=dict(board=after, sw=[], lc=None)))
    rows.sort(key=lambda x: x["q"]["st"]["round"])
    return plan, dict(N=start, games=games), rows


class FinalBoardTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        chess = {}
        for base, name in (("pepe", "佩佩"), ("silver", "凛御银灰"),
                           ("monster", "Mon3tr"), ("amiya", "阿米娅"), ("custom", "阿米娅")):
            for tier in ("a", "b"):
                chess[f"{base}_{tier}"] = dict(name=name, isDiy=base == "custom",
                                                 baseId=base, isGolden=tier == "b")
        write(self.root/"chess.json", chess)
        write(self.root/"vocab.json", dict(chess=list(chess)))
        data = patch.multiple(audit, VOCAB=self.root/"vocab.json", CHESS=self.root/"chess.json")
        data.start()
        self.addCleanup(data.stop)

    def run_case(self, plan, raw, rows):
        write(self.root/"plan.json", plan)
        write(self.root/"games.json", raw)
        (self.root/"boards.jsonl").write_text("".join(json.dumps(x)+"\n" for x in rows), encoding="utf8")
        return audit.summarize(self.root)

    def tokens(self, raw):
        rounds = [r for game in raw["games"] for r in range(1, game["n"]+1)]
        # Last policy view includes Mon3tr on board, Amiya in hand and Pepe in overflow.
        units = [(5, 1), (7, 2), (1, 3)]
        block = b"".join(struct.pack("<12h", 1, code, *([0]*9), area) for code, area in units)
        n = len(rounds)
        write(self.root/"tok.json", dict(TI=12, N=n, T=3*n))
        (self.root/"tn.u8").write_bytes(bytes([3]*n))
        (self.root/"ti.i16").write_bytes(block*n)
        (self.root/"round.i16").write_bytes(struct.pack(f"<{n}h", *rounds))

    def test_three_distinct_observations_and_unconfirmed_bond(self):
        case = fixture()
        self.tokens(case[1])
        out = self.run_case(*case)
        self.assertEqual((out["seats"], out["frames"], out["observed"]), (4, 56, 1))
        row, = out["rows"]
        self.assertEqual((row["seed"], row["seat"], row["coreCount"]), (42, 2, 2))
        self.assertEqual(row["core"], ["佩佩", "阿米娅"])
        self.assertEqual(row["added"], ["阿米娅"])
        self.assertEqual(row["removed"], ["凛御银灰"])
        self.assertEqual(row["lastCore"], ["Mon3tr"])
        self.assertEqual(row["lastRemoved"], ["Mon3tr"])
        self.assertEqual(row["lastAdded"], row["core"])
        self.assertEqual((out["changed"], out["lastChanged"]), (1, 1))
        self.assertIsNone(row["skillfulActive"])
        self.assertIsNone(row["joint"])
        json.dumps(out)

    def test_absent_court_keeps_missing_different_from_zero(self):
        case = fixture(12)
        self.tokens(case[1])
        out = self.run_case(*case)
        self.assertEqual(out["missing"], [42])
        self.assertEqual(out["observed"], 0)
        for k in ("core", "coreCount", "changed", "lastCore", "added", "joint"):
            self.assertIsNone(out["rows"][0][k])

    def test_interleaved_seeds_with_distinct_rosters(self):
        plan, raw, rows = fixture()
        _, other, incoming = fixture(12)
        plan["args"][3] = "2"
        for g in other["games"]:
            g["seed"] = 43
            g["start"] += raw["N"]
        raw["games"].extend(other["games"])
        raw["N"] += other["N"]
        for item in incoming:
            item["q"]["st"]["seed"] = 43
        combined = sorted(rows + incoming, key=lambda row: row["q"]["st"]["round"])
        self.tokens(raw)
        out = self.run_case(plan, raw, combined)
        self.assertEqual((out["seats"], out["observed"], out["missing"]), (8, 1, [43]))
        self.assertEqual([(r["seed"], r["coreCount"]) for r in out["rows"]], [(42, 2), (43, None)])

    def test_last_view_uses_the_final_step_of_r14_and_excludes_r15(self):
        plan, raw, rows = fixture()
        for g in raw["games"]:
            g["real"]["coop"]["pairs"].append([15, [[0, 1], [2, 3]]])
            g["real"]["lp"].append([15, 20-g["real"]["coop"]["seat"], 4, 3, 8])
            g["start"] = 16 * g["real"]["coop"]["seat"]
            g["n"] = 16
        raw["N"] = 64
        for frame in copy.deepcopy(rows[-4:]):
            frame["q"]["st"].update(round=15, hidden=True)
            rows.append(frame)
        self.tokens(raw)
        rounds = [*range(1, 15), 14, 15] * 4
        (self.root/"round.i16").write_bytes(struct.pack("<64h", *rounds))
        units = self.root/"ti.i16"
        data = bytearray(units.read_bytes())
        struct.pack_into("<h", data, (2*16 + 14) * 3 * 24 + 2, 1)
        units.write_bytes(data)
        row, = self.run_case(plan, raw, rows)["rows"]
        self.assertEqual(row["lastCore"], ["佩佩"])
        self.assertEqual(row["lastAdded"], ["阿米娅"])

    def test_zero_cores_ignores_diy_and_other_seats(self):
        case = fixture()
        frame = case[2][-2]
        st = frame["q"]["st"]
        for i in range(3):
            st["board"][i][1]["id"] = "custom_b"
            frame["a"]["board"][i][4] = "custom_b"
        st["hand"][0]["id"] = "custom_b"
        out = self.run_case(*case)
        self.assertEqual((out["observed"], out["missing"], out["coreCount"]), (1, [], 0))
        self.assertEqual(out["rows"][0]["core"], [])
        self.assertIsNone(out["lastChanged"])

    def test_reject_repeated_missing_or_misgrouped_frames(self):
        case = fixture()
        for error in ("duplicate", "drop", "swap", "wrong_seed", "wrong_band", "wrong_round", "reentry"):
            with self.subTest(error=error), self.assertRaises(ValueError):
                plan, raw, rows = copy.deepcopy(case)
                st = rows[0]["q"]["st"]
                if error == "duplicate":
                    rows.insert(1, rows[0])
                elif error == "drop":
                    rows.pop()
                elif error == "swap":
                    other = rows[1]["q"]["st"]
                    st["band"], other["band"] = other["band"], st["band"]
                elif error == "wrong_seed":
                    st["seed"] = 43
                elif error == "wrong_band":
                    st["band"] = "unknown"
                elif error == "wrong_round":
                    st["round"] = True
                else:
                    rows[0], rows[4] = rows[4], rows[0]
                self.run_case(plan, raw, rows)

    def test_reject_wrong_roster_seeds_or_boss_participation(self):
        for err in ("seed", "seat", "draft", "pairs", "rounds", "repeated", "version"):
            with self.subTest(err=err), self.assertRaises(ValueError):
                plan, raw, rows = fixture()
                g = raw["games"][0]
                coop = g["real"]["coop"]
                if err == "seed":
                    plan["args"][4] = "41"
                elif err == "seat":
                    coop["seat"] = False
                elif err == "draft":
                    coop["draft"][0] = (3, "wrong")
                elif err == "pairs":
                    for game in raw["games"]:
                        game["real"]["coop"]["pairs"] = [[14, [[0, 1], [3]]]]
                elif err == "rounds":
                    g["real"]["lp"][0][0] = 2
                elif err == "repeated":
                    raw["games"][1] = g
                else:
                    plan["settings"]["ECON_VERSION"] = "unrelated"
                self.run_case(plan, raw, rows)

    def test_reject_wrong_board_or_unrelated_action(self):
        for err in ("dup_uid", "dup_slot", "unknown", "wrong_id", "count", "layout"):
            with self.subTest(err=err), self.assertRaises(ValueError):
                plan, raw, rows = fixture()
                answer = rows[-2]["a"]
                if err == "dup_uid":
                    answer["board"][1][0] = 1
                elif err == "dup_slot":
                    answer["board"][1][1] = "9,4"
                elif err == "unknown":
                    answer["board"][1][4] = "unknown"
                elif err == "wrong_id":
                    answer["board"][1][4] = "pepe_a"
                elif err == "count":
                    answer["board"].pop(1)
                else:
                    answer["lc"] = {"r": 13}
                self.run_case(plan, raw, rows)

    def test_reject_partial_or_reentered_observations(self):
        case = fixture()
        self.tokens(case[1])
        first = self.root/"round.i16"
        data = bytearray(first.read_bytes())
        struct.pack_into("<h", data, 8, 2)
        first.write_bytes(data)
        with self.assertRaises(ValueError):
            self.run_case(*case)
        first.unlink()
        with self.assertRaises(ValueError):
            self.run_case(*case)


if __name__ == "__main__":
    unittest.main()
