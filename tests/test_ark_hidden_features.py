"""Synthetic pre-action streams. The simulator and real label archives are not needed."""
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_hidden_features as hidden


class HiddenFeatures(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        cards = {9: dict(name="test", baseId="test", profession="SNIPER",
                         position="RANGED", canHitFly=True)}
        fake = patch.object(hidden, "_cards", return_value=cards)
        fake.start()
        self.addCleanup(fake.stop)
        self.cfg = dict(ECON_COOP_BANDS="band_bonus,b,c,d", ECON_VERSION="act3autochess@V3_1_1",
                        ECON_MODE="mode_multi_abyss", ECON_LAYOUT_CHOICE="5:0",
                        ECON_LAYOUT_BOSS="1", SH_MAP_FEAT="1", ECON_LAYER_FULL="1")
        self.pick = dict(round=15, type="TIMES", key="enemy_test", normal="a", elite="b", fly=False)
        self.st = dict(round=15, seed=99, band="band_bonus", stage="act3autochess_m09",
                       hiddenBossId="boss_9", boss=True, hidden=True, pair=True,
                       picks=[None]*15 + [self.pick])
        self.ti = [[0]*12 for _ in range(28)]
        self.ti[0][3:9] = [15, 1, 2, 7, 2, 108]  # mire x2 and airflow x3
        self.ti[1] = [1, 9, 1, 0, 0, 14, 2, 0, 0, 0, 0, 1]
        for i in range(26):
            self.ti[i+2][:2] = [3, i+1]
        self.tf = [[0.]*32 for _ in self.ti]
        self.tf[0][2], self.tf[0][10], self.tf[0][16] = .5, .8, 1/8
        self.tf[1][0], self.tf[1][1] = 1., 5/6
        self.tf[1][30:] = [1., .3]
        self.tf[2+12][1:4] = [1., 1., 1.39]
        self.ly = [[0.]*144 for _ in range(2)]
        self.ly[0][143] = 1.
        self.ly[1][12] = self.ly[1][38] = 5.
        self.ly[1][78+12] = -2.
        self.ly[1][138] = self.ly[1][139] = 3.
        self.ly[1][142] = 1.
        self.logits = [1., 2.]
        self.rounds = [14, 15, 15, 15]
        self.kinds = [14, 14, 15, 15, 0, 14, 14]

    def write(self):
        plan = dict(args=["x", "x", "policy", "1", "99", "net", "1", "1"], settings=self.cfg)
        (self.path / "plan.json").write_text(json.dumps(plan), encoding="utf8")
        # No valid action answer is provided. The pre-layout board can differ after Swap.
        requests = [dict(st=dict(self.st, band="b")), dict(st=self.st)]
        lines = ['{"q":' + json.dumps(q) + ',"a":<unreadable>}' for q in requests]
        (self.path / "boards.jsonl").write_text("\n".join(lines), encoding="utf8")

        def dump(name, fmt, rows):
            (self.path / name).write_bytes(b"".join(struct.pack("<"+fmt, *r) for r in rows))

        dump("round.i16", "h", [(x,) for x in self.rounds])
        dump("kc.i32", "i", [(2,), (2,), (1,), (2,)])
        dump("ct.u8", "B", [(v,) for v in self.kinds])
        dump("cp.i16", "2h", [(-1, -1)]*7)
        dump("tn.u8", "B", [(1,), (1,), (1,), (len(self.ti),)])
        dump("ti.i16", "12h", [[0]*12]*3 + self.ti)
        dump("tf.f16", "32e", [[0.]*32]*3 + self.tf)
        team = [[0.]*64 for _ in range(12)]
        team[9][53:56] = [1., 1., .8]
        dump("tmf.f16", "64e", team)
        # Exactly 2 prior Layout + 2 prior Swap entries. The ordinary step adds none.
        dump("ly.f16", "144e", [[-7.]*144]*4 + self.ly)
        dump("lg.f32", "f", [(-1.,)]*5 + [(v,) for v in self.logits])

    def extract(self):
        self.write()
        return hidden.extract(self.path)

    def test_nonzero_greedy_and_mixed_stream_offsets(self):
        row = self.extract()
        self.assertEqual((99, 3, 15, 2, 1), tuple(row[k] for k in ("seed", "step", "round", "n", "expected")))
        self.assertEqual(1, row["options"][1]["moved"])
        x, y = hidden.vector(row, 0), hidden.vector(row, 1)
        self.assertEqual(list(x), list(y))
        self.assertEqual((0., -1.), (y["logitDelta"], x["logitDelta"]))
        self.assertEqual((5., -2., 3.), (y["predicted.skillfulShip"], y["prep.skillfulShip"], y["layerDelta"]))
        self.assertTrue(all(type(v) is float for v in y.values()))
        self.assertEqual(row, json.loads(json.dumps(row)))
        self.assertFalse(set(x) & {"seed", "step", "expected", "index", "uid", "win", "hcl"})

    def test_public_wave_board_tiles_and_previous_team_snapshot(self):
        row = self.extract()
        x = hidden.vector(row, 1)
        for key in ("stage.act3autochess_m09", "hidden.boss_9", "wave.TIMES", "paired",
                    "job.SNIPER", "antiAir", "elites", "itemCount", "on.airflow", "matesAlive"):
            self.assertEqual(1., x[key], key)
        self.assertEqual((2, 3, 8), (x["tiles.mire"], x["tiles.airflow"], x["matesDeployed"]))
        self.assertAlmostEqual(.3, x["airflowAttack"], places=3)
        self.assertEqual(139, x["layers.skillfulShip"])
        board = row["board"][0]
        self.assertEqual((10, 6, 2), (board["row"], board["col"], board["facing"]))

    def test_answer_rng_later_stream_and_results_cannot_change_projection(self):
        original = self.extract()
        for file in ("games.json", "engine.log", "a.i16", "detail.jsonl", "value.f32", "logp.f32"):
            (self.path / file).write_bytes(b"invalid outcome")
        self.st.update(rng={"bots": 9}, board={"win": 1}, counters={"random": -1})
        self.st["picks"][14] = dict(type="FLY")
        self.write()
        for file in ("ct.u8", "kc.i32", "round.i16", "lg.f32", "ly.f16"):
            with (self.path / file).open("ab") as sink:
                sink.write(b"\xff")
        self.assertEqual(original, hidden.extract(self.path))

    def test_no_choice_or_next_seat(self):
        self.kinds[-2:] = [15, 15]
        self.assertIsNone(self.extract())
        self.rounds = [14, 0, 1, 15]
        self.kinds[-2:] = [14, 14]
        self.assertIsNone(self.extract())

    def test_invalid_round_phase_or_hidden_marker(self):
        for col, value in [(3, 14), (4, 2), (5, 0), (6, 11)]:
            old, self.ti[0][col] = self.ti[0][col], value
            with self.subTest(col=col), self.assertRaisesRegex(ValueError, "R15 decision"):
                self.extract()
            self.ti[0][col] = old

    def test_unbound_public_wave_and_foreign_seat(self):
        for k, v in (("seed", 100), ("stage", "act3autochess_m12"),
                     ("hiddenBossId", "boss_16"), ("band", "b"), ("hidden", False)):
            original, self.st[k] = self.st[k], v
            with self.subTest(k=k), self.assertRaises(ValueError):
                self.extract()
            self.st[k] = original
        self.pick["round"] = 14
        with self.assertRaisesRegex(ValueError, "wave"):
            self.extract()

    def test_refuse_incompatible_stream_and_mixed_actions(self):
        self.cfg["ECON_COOP_BANDS"] = "b,band_bonus,c,d"
        with self.assertRaisesRegex(ValueError, "run"):
            self.extract()
        self.cfg["ECON_COOP_BANDS"] = "band_bonus,b,c,d"
        self.kinds[-1] = 15
        with self.assertRaisesRegex(ValueError, "Layout set"):
            self.extract()

    def test_reject_nonfinite_truncated_or_pointing_actions(self):
        self.logits[0] = float("nan")
        with self.assertRaisesRegex(ValueError, "input"):
            self.extract()
        self.logits[0] = 1.
        self.write()
        (self.path / "cp.i16").write_bytes(bytes(28))
        with self.assertRaisesRegex(ValueError, "input"):
            hidden.extract(self.path)
        self.write()
        (self.path / "ly.f16").write_bytes(bytes(288*5))
        with self.assertRaisesRegex(ValueError, "Truncated"):
            hidden.extract(self.path)

    def test_bad_delta_trial_or_reference(self):
        for col, val in ((26, 9), (130, 2), (143, 1), (142, .5), (80, 4), (138, 0)):
            old, self.ly[1][col] = self.ly[1][col], val
            with self.subTest(col=col), self.assertRaises(ValueError):
                self.extract()
            self.ly[1][col] = old

    def test_no_candidate_outside_legal_set(self):
        row = self.extract()
        for idx in (-1, 2, True, .0):
            with self.subTest(index=idx), self.assertRaises(ValueError):
                hidden.vector(row, idx)

    def test_ties_use_the_first_logit(self):
        self.logits = [1., 1.]
        self.assertEqual(0, self.extract()["expected"])


if __name__ == "__main__":
    unittest.main()
