"""Synthetic solo N20 scans and acknowledgments. No device or model execution."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_desktop_reverse import (INV, INVESTORS, LOGOS, MIRACLES, SHU, SWIRE, VIS,
                                  VISION, Session, Track, offer, unit)
from harness.core.shop_derive import known_upgrade_price


class TestReverseFunds(unittest.TestCase):
    def assert_stopped(self, s, cost=0):
        attempts, counts, receipts = s.reverse.attempts, s.backend.counts.copy(), len(s.logs)
        with self.assertRaises(RuntimeError):
            s.step(cost)
        self.assertEqual(s.reverse.attempts, attempts)
        self.assertEqual(s.backend.counts, counts)
        self.assertEqual(len(s.logs), receipts)
        self.assertNotEqual(s.row.get("decisionSource"), "reverse")

    def setup_purchase(self, balance):
        # 060: the native local gain ledger already knows the third investor.
        # This is independent of whether the 3 gold debit has appeared.
        s = Session(20, ban=True, level=5, inv=96, funds=14, rnd=14)
        s.state.shop_level_round, s.state.command_price_unknown = 9, False
        s.shop["upgradePrice"] = known_upgrade_price(s.gd.mode, s.state, 5, 14)
        self.assertEqual(s.shop["upgradePrice"], 8)
        tr = s.track = Track(s.gd)
        tr.board["1,1"] = tr._new("chess", INVESTORS[0])
        for i, cid in enumerate((INVESTORS[1],) + MIRACLES + VISION):
            tr.hand[i] = tr._new("chess", cid)
        s.own.update(tr.to_screen()["self"])
        cid = INVESTORS[2]
        self.assertEqual(s.gd.chess(cid)["price"], 3)
        s.shop["slots"] = [offer(cid, 3)]
        self.assertEqual(s.step(1), dict(name="buy", slot=0))
        self.assertTrue(s.record_gain(s.action, s.model_state, cid))
        s.receipt(dict(submitted=True, slot=0, id=cid, price=3, round=14, kind="chess",
                       fundsBefore=14, shopLevel=5))
        self.assertFalse(s.state.dirty_areas)
        s.shop["slots"][0]["sold"] = True
        s.bonds[INV]["layers"] = 100
        s.own["funds"] = balance
        return s

    def test_setup_debit_required_before_further_decision(self):
        for balance in (12, 13, 14, 10, None):
            with self.subTest(balance=balance):
                s = self.setup_purchase(balance)
                self.assert_stopped(s, 1)
                self.assertEqual(s.backend.counts["buys"], 1)
                self.assertEqual(s.reverse.trades, 0)

    def test_setup_exact_debit_preserves_reserve(self):
        s = self.setup_purchase(11)
        self.assertEqual(s.step(1), dict(name="end"))
        self.assertIsNone(s.reverse.pending)
        self.assertEqual(s.own["funds"], 11)

    def test_base_policy_cannot_rebuy_spent_slot_after_setup_settles(self):
        s = self.setup_purchase(11)
        self.assertEqual(s.step(1), dict(name="end"))
        s.shop["slots"][0] = offer(INVESTORS[2], 3)
        with self.assertRaises(RuntimeError):
            s.step(1, choice=dict(kind="buy", idx=0))
        # AlphaBackend counts the injected proposal during inference, before refusal.
        self.assertEqual((s.reverse.attempts, len(s.logs)), (1, 1))
        self.assertIsNone(s.reverse.pending)

    def test_base_refresh_unlocks_anonymous_sold_slot_only_after_verification(self):
        for proof in ("confirmed", "missing_ack", "old_balance"):
            with self.subTest(proof=proof):
                s = self.setup_purchase(11)
                s.shop["slots"] = [dict(kind=None, id=None, price=None, sold=True)]
                self.assertEqual(s.step(1, choice=dict(kind="refresh")), dict(name="refresh"))
                self.assertIsNone(s.row.get("decisionSource"))
                if proof != "missing_ack":
                    s.receipt(s.control("refresh"))
                s.own["funds"] = 11 if proof == "old_balance" else 10
                s.shop["slots"] = [offer(MIRACLES[0], s.gd.chess(MIRACLES[0])["price"])]
                if proof == "confirmed":
                    self.assertEqual(s.step(1, choice=dict(kind="buy", idx=0)), dict(name="buy", slot=0))
                    self.assertIsNone(s.reverse.pending)
                else:
                    self.assert_stopped(s, 1)

    def test_new_card_and_exact_funds_alone_do_not_prove_slot_sale(self):
        for phase in ("setup", "swire"):
            for sold in (False, None, 1):
                with self.subTest(phase=phase, sold=sold):
                    if phase == "setup":
                        s = self.setup_purchase(11)
                    else:
                        s = Session(20, funds=3)
                        self.assertEqual(s.step(), dict(name="buy", slot=0))
                        s.purchase(SWIRE, 3, 0, coins=True)
                    # Only the exact slot can corroborate this purchase.
                    s.shop["slots"][0]["sold"] = sold
                    self.assert_stopped(s, int(phase == "setup"))
                    self.assertEqual((s.reverse.trades, s.reverse.profit), (0, 0))

    def upgrade(self, before, balance):
        s = Session(20, ban=True, level=5, funds=before, rnd=14)
        s.shop["upgradePrice"] = 8
        self.assertEqual(s.step(1), dict(name="level"))
        # Estimated post-upgrade funds must not replace the independent next scan.
        s.receipt(dict(s.control("level"), estimated=True,
                       after=dict(round=14, level=6, funds=before - 8)))
        s.state.shop_level = s.shop["level"] = 6
        s.own["funds"] = balance
        return s

    def test_level_changed_without_exact_debit_stops_before_refresh(self):
        for balance in (7, 14, 5, None):
            with self.subTest(balance=balance):
                s = self.upgrade(14, balance)
                self.assert_stopped(s, 1)
                self.assertEqual(s.backend.counts["refreshes"], 0)

    def test_upgrade_exact_debit_preserves_six_gold_before_paid_refresh(self):
        for before, expected in ((14, "end"), (15, "refresh")):
            with self.subTest(before=before):
                s = self.upgrade(before, before - 8)
                self.assertEqual(s.step(1), dict(name=expected))
                self.assertEqual(s.backend.counts["refreshes"], before - 14)

    def logos_sale(self, vision=65, second=None, rnd=14):
        # 65 -> 80 gives +4 and changes the quote 4 -> 3.
        # 80 -> 95 gives +2 and keeps the quote at 3.
        s = Session(20, ban=True, funds=6, vis=vision, rnd=rnd)
        price, balance = {65: (4, 6), 80: (3, 5)}[vision]
        s.shop["slots"] = [offer(LOGOS, price)]
        if second:
            s.shop["slots"].append(offer(second, s.gd.chess(second)["price"]))
        self.assertEqual(s.step(), dict(name="buy", slot=0))
        s.purchase(LOGOS, price, balance)
        s.bonds[VIS]["layers"] = vision + 15
        self.assertEqual(s.step(), dict(name="sell", uid=108))
        s.sold(LOGOS)
        s.state.sold_bases.append(LOGOS)
        return s

    def test_sold_slot_reappearing_without_refresh_stops_even_at_discount(self):
        for vision in (65, 80):
            with self.subTest(vision=vision):
                s = self.logos_sale(vision)
                s.shop["slots"][0] = offer(LOGOS, 3)
                self.assert_stopped(s)
                self.assertEqual(s.backend.counts["buys"], 1)

    def test_same_card_other_slot_can_complete_second_trade(self):
        s = self.logos_sale(second=LOGOS)
        s.shop["slots"][1]["price"] = 3
        self.assertEqual(s.step(), dict(name="buy", slot=1))
        self.assertEqual((s.reverse.trades, s.reverse.profit), (1, 1))
        s.receipt(dict(submitted=True, slot=1, id=LOGOS, price=3, round=14,
                       kind="chess", fundsBefore=7, shopLevel=6))
        s.state.dirty_areas.clear()
        s.shop["slots"][1]["sold"] = True
        s.own["hand"][6] = unit(LOGOS, 109)
        s.own["funds"] = 6
        s.bonds[VIS]["layers"] = 95
        self.assertEqual(s.step(), dict(name="sell", uid=109))
        s.sold(LOGOS)
        self.assertEqual(s.step(), dict(name="refresh"))
        self.assertEqual((s.reverse.trades, s.reverse.profit, s.own["funds"]), (2, 1, 7))
        self.assertEqual(s.backend.counts, dict(buys=2, sells=2, refreshes=1))

    def test_other_slot_cannot_turn_into_discounted_logos_without_refresh(self):
        s = self.logos_sale(second=INVESTORS[0])
        self.assertIs(s.shop["slots"][0]["sold"], True)
        s.shop["slots"][1] = offer(LOGOS, 3)
        self.assert_stopped(s)
        self.assertEqual(s.backend.counts, dict(buys=1, sells=1, refreshes=0))

    def test_verified_free_refresh_allows_same_slot_repurchase(self):
        s = self.logos_sale()
        self.assertEqual(s.step(), dict(name="refresh"))
        s.receipt(s.control("refresh"))
        s.shop["slots"][0] = offer(LOGOS, 3)
        self.assertEqual(s.step(), dict(name="buy", slot=0))
        self.assertEqual(s.backend.counts, dict(buys=2, sells=1, refreshes=1))
        self.assertEqual((s.reverse.trades, s.reverse.profit), (1, 1))

    def test_next_round_releases_only_settled_slot(self):
        for settled in (True, False):
            with self.subTest(settled=settled):
                old = self.logos_sale(rnd=13)
                if settled:
                    old.shop["frozen"] = True
                    self.assertEqual(old.step(1), dict(name="end"))
                    self.assertEqual(old.reverse.trades, 1)
                new = Session(20, ban=True, funds=7, vis=80, rnd=14)
                new.reverse = old.reverse
                new.shop["slots"] = [offer(LOGOS, 3)]
                if settled:
                    self.assertEqual(new.step(), dict(name="buy", slot=0))
                else:
                    with self.assertRaises(RuntimeError):
                        new.step()
                    self.assertEqual((new.reverse.attempts, len(new.logs)), (2, 0))

    def test_missing_or_invalid_refresh_proof_keeps_slot_closed(self):
        for problem in ("no_ack", "wrong_funds", "unchanged_shop"):
            with self.subTest(problem=problem):
                s = self.logos_sale()
                self.assertEqual(s.step(), dict(name="refresh"))
                if problem != "no_ack":
                    s.receipt(s.control("refresh"))
                if problem != "unchanged_shop":
                    s.shop["slots"][0] = offer(LOGOS, 3)
                if problem == "wrong_funds":
                    s.own["funds"] -= 1
                self.assert_stopped(s)
                self.assertEqual(s.backend.counts, dict(buys=1, sells=1, refreshes=1))

    def test_unconfirmed_purchase_cannot_be_reissued(self):
        s = Session(20)
        self.assertEqual(s.step(), dict(name="buy", slot=0))
        self.assert_stopped(s)
        self.assertEqual(s.backend.counts["buys"], 1)

    def test_unconfirmed_order_is_not_replayed_after_pending_confirmation(self):
        s = Session(20)
        self.assertEqual(s.step(), dict(name="buy", slot=0))
        with self.assertRaises(RuntimeError):
            s.receipt(dict(submitted=True, pendingConfirmation=True, slot=0, id=SWIRE,
                           price=3, round=9, fundsBefore=3, shopLevel=5, kind="chess"))
        self.assert_stopped(s)
        self.assertEqual(s.backend.counts["buys"], 1)

    def test_swire_realizes_coin_values_before_resale(self):
        s = Session(20, funds=3)
        self.assertEqual(s.step(), dict(name="buy", slot=0))
        s.purchase(SWIRE, 3, 0, coins=True)
        for uid, amount in ((102, 2), (101, 1)):
            self.assertEqual(s.step(), dict(name="equip", itemUid=uid, targetUid=108))
            s.cash(uid, amount)
        self.assertEqual(s.step(), dict(name="sell", uid=108))
        s.sold(SWIRE)
        self.assertEqual(s.step(), dict(name="refresh"))
        self.assertEqual((s.reverse.trades, s.reverse.profit, s.own["funds"]), (1, 1, 4))

    def test_shu_two_thresholds_allow_positive_credit_on_purchase(self):
        s = Session(20, funds=6, vis=158)
        s.shop["slots"] = [offer(SHU, 2)]
        self.assertEqual(s.step(), dict(name="buy", slot=0))
        s.purchase(SHU, 2, 8)
        s.bonds[VIS]["layers"] = 170
        self.assertEqual(s.step(), dict(name="sell", uid=108))
        s.sold(SHU)
        self.assertEqual(s.step(), dict(name="refresh"))
        self.assertEqual((s.reverse.trades, s.reverse.profit, s.own["funds"]), (1, 3, 9))


if __name__ == "__main__":
    unittest.main()
