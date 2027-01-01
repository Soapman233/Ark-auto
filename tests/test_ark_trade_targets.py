"""Small native-format observations. No rollout, trajectory tail, or model needed."""
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_trade_targets as trade


BOOK = {1: ("A", "original", False), 2: ("A", "original", True),
        3: ("B", "pair", False), 4: ("B", "pair", True), 5: ("C", "new", False)}
FIRST = dict(step=1, uid=90, expected=1, rnd=10, alternative=0, id=1)


class TradeTargets(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.config = dict(ECON_COOP_BANDS="band_bonus,band_amiya,band_fund,band_takecare",
                           ECON_MODE="mode_multi_abyss", ECON_VERSION="act3autochess@V3_1_1",
                           ARK_HOLD_PLAN=json.dumps(dict(ids={"1": 1, "2": 1}, mode="observe")))
        act = json.dumps(dict(kind="sell", uid=90))
        self.hit = dict(step=1, seed=42, uid=90, round=10, id=1, first=True, copies=1,
                        reason="observe", applied=1, expected=1, alternative=0, chosen=act)
        self.before = dict(step=1, seed=42, round=10, point="before", ok=True, act=act,
                           cards=[[90, 1, 2], [91, 3, 1], [92, 3, 2]], gold=2, room=8,
                           offers=0, overflow=False)
        self.ti = [[0] * 12 for _ in range(7)]
        self.tf = [[0.] * 32 for _ in self.ti]
        self.ti[0][3:5] = [10, 1]
        for p, (_, code, zone) in enumerate(self.before["cards"], 1):
            self.ti[p][:2] = [1, code]
            self.ti[p][11] = zone
        self.tf[0][1], self.tf[0][9], self.tf[0][10] = .1, .8, .8
        self.tf[1][8] = 1/6
        # An unaffordable new operator, an existing pair, then an already affordable slot.
        for p, code, slot, price in [(4, 5, 0, 3), (5, 3, 4, 3), (6, 5, 7, 2)]:
            self.ti[p][:2], self.ti[p][5] = [2, code], slot + 1
            f = self.tf[p]
            f[0] = f[14] = 1
            f[2], f[3] = price / 5, int(price <= 2)
        self.tf[5][7] = self.tf[5][10] = 1
        # kind, pointer, code, logit
        self.actions = [(0, -1, 0, 3), (2, 1, 1, 4), (6, 1, 1, 2), (1, 6, 5, 1)]

    def write(self):
        def dump(name, fmt, rows):
            (self.path / name).write_bytes(b"".join(struct.pack("<"+fmt, *r) for r in rows))
        plan = dict(args=["x", "x", "policy", "1", "42"], settings=self.config)
        (self.path / "plan.json").write_text(json.dumps(plan), encoding="utf8")
        # Prefix plus one observation only. A later log line cannot even be decoded as JSON.
        lines = ["ARK_HOLD " + json.dumps(self.hit), "ARK_SEAT " + json.dumps(self.before), "ARK_SEAT {bad"]
        (self.path / "engine.log").write_text("\n".join(lines), encoding="utf8")
        dump("tn.u8", "B", [(1,), (len(self.ti),)])
        dump("kc.i32", "i", [(1,), (len(self.actions),)])
        dump("ti.i16", "12h", [[0]*12, *self.ti])
        dump("tf.f16", "32e", [[0]*32, *self.tf])
        actions = [(0, -1, 0, 0), *self.actions]
        dump("ct.u8", "B", [(k,) for k, p, c, l in actions])
        dump("cp.i16", "2h", [(p, -1) for k, p, c, l in actions])
        dump("cA.u16", "H", [(c,) for k, p, c, l in actions])
        dump("cI.u16", "H", [(0,) for _ in actions])
        dump("lg.f32", "f", [(l,) for k, p, c, l in actions])

    def query(self):
        self.write()
        return trade.extract(self.path, FIRST, book=BOOK)

    def test_only_current_inputs_and_new_slots_ranked(self):
        r = self.query()
        self.assertEqual([4, 0], [s["slot"] for s in r["buy"]])
        self.assertEqual(dict(slot=4, id=3, name="pair", price=3, normals=2, elite=False,
                              instant=True, needsCash=True, needsRoom=False), r["buy"][0])
        self.assertEqual({"7": "alreadyLegal"}, r["excluded"])
        self.assertEqual(dict(index=2, uid=90, id=1), r["field"])
        self.assertEqual(r, json.loads(json.dumps(r)))
        self.assertEqual(r, trade.extract(self.path, book=BOOK))

    def test_sold_empty_and_same_base_elite_are_excluded(self):
        self.ti[4][1] = 2
        self.tf[4][7] = .5
        self.tf[5][5] = 1
        self.ti[6][1] = 0
        self.tf[6] = [0.] * 32
        self.tf[6][15] = 1
        self.actions.pop()
        r = self.query()
        self.assertEqual([], r["buy"])
        self.assertEqual("sameBase", r["buyReason"])
        self.assertEqual({"0": "sameBase", "4": "sold", "7": "empty"}, r["excluded"])

    def test_selling_hand_card_opens_space_but_board_sale_does_not(self):
        self.actions.pop()
        self.before["room"] = self.tf[0][9] = 0
        r = self.query()
        self.assertEqual([4, 0, 7], [s["slot"] for s in r["buy"]])
        self.assertTrue(all(s["needsRoom"] for s in r["buy"]))
        self.assertFalse(r["buy"][-1]["needsCash"])
        self.actions.pop()
        self.before["cards"][0][2] = self.ti[1][11] = 1
        r = self.query()
        self.assertEqual("handStillFull", r["buyReason"])
        self.assertEqual("alreadyFielded", r["fieldReason"])
        self.assertEqual([], r["buy"])

    def test_quote_too_low(self):
        self.tf[4][2] = self.tf[5][2] = .8
        r = self.query()
        self.assertEqual([], r["buy"])
        self.assertEqual("insufficientFunds", r["excluded"]["4"])

    def test_pending_or_overflow_blocks_shelf(self):
        self.before["offers"] = 1
        self.tf[0][17] = .5
        self.assertEqual("pendingOffer", self.query()["buyReason"])
        self.before["offers"] = self.tf[0][17] = 0
        self.before["overflow"] = True
        self.assertEqual("overflow", self.query()["buyReason"])

    def test_other_field_and_swap_are_not_original_field(self):
        self.actions[2] = (6, 3, 3, 2)
        self.actions.append((15, 1, 1, 1))
        r = self.query()
        self.assertIsNone(r["field"])
        self.assertEqual(1, r["fieldCount"])
        self.assertEqual("noLegalField", r["fieldReason"])

    def test_no_field_at_cap_and_illegal_field_rejected(self):
        self.tf[0][10] = .1
        with self.assertRaisesRegex(ValueError, "Invalid current Field"):
            self.query()
        del self.actions[2]
        self.assertEqual("deployFull", self.query()["fieldReason"])

    def test_stale_sale_or_mutated_pointer(self):
        for index, bad in ((1, (2, -1, 1, 4)), (1, (2, 2, 1, 4)),
                           (2, (6, 1, 3, 2)), (2, (6, 2, 3, 2)), (3, (1, 4, 5, 1))):
            with self.subTest(index=index, bad=bad):
                saved, self.actions[index] = self.actions[index], bad
                with self.assertRaises(ValueError):
                    self.query()
                self.actions[index] = saved

    def test_missing_current_buy_or_duplicate_slot_rejected(self):
        old = self.actions.pop()
        with self.assertRaisesRegex(ValueError, "Buy set"):
            self.query()
        self.actions.append(old)
        self.ti[5][5] = self.ti[4][5]
        with self.assertRaisesRegex(ValueError, "Ambiguous shop"):
            self.query()

    def test_missing_original_uid_or_extra_core_rejected(self):
        self.before["cards"][0][0] = 99
        with self.assertRaisesRegex(ValueError, "UID"):
            self.query()
        self.before["cards"][0][0] = 90
        self.before["cards"][1][1] = self.ti[2][1] = 2
        with self.assertRaisesRegex(ValueError, "last copy"):
            self.query()

    def test_wrong_step_or_seat_rejected(self):
        self.write()
        with self.assertRaisesRegex(ValueError, "proposal drift"):
            trade.extract(self.path, dict(FIRST, step=0), book=BOOK)
        self.config["ECON_COOP_BANDS"] = "band_amiya,band_bonus"
        with self.assertRaisesRegex(ValueError, "band_bonus"):
            self.query()

    def test_untriggered_or_incomplete_prefix(self):
        self.write()
        (self.path / "engine.log").write_bytes(b"")
        self.assertIsNone(trade.extract(self.path, book=BOOK))
        with self.assertRaisesRegex(ValueError, "Missing first"):
            trade.extract(self.path, FIRST, book=BOOK)
        self.before["point"] = "after"
        with self.assertRaisesRegex(ValueError, "pre-sale"):
            self.query()

    def test_invalid_quote_or_truncated_tensor(self):
        self.tf[1][8] = float("nan")
        with self.assertRaisesRegex(ValueError, "tensor amount"):
            self.query()
        (self.path / "ct.u8").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "Truncated"):
            trade.extract(self.path, FIRST, book=BOOK)


if __name__ == "__main__":
    unittest.main()
