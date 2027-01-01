"""Synthetic receipt checks. Do not open any rollout or train any policy."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_followup_labels as labels


BOOK = {1: ("A", "original", False), 2: ("A", "original", True),
        3: ("B", "upgrade", False), 4: ("B", "upgrade", True)}
FIRST = dict(uid=10, step=7, rnd=13)
ORIGINAL = [10, 1, 2]
PAIR = [[20, 3, 1], [21, 3, 2]]
ELITE = [22, 4, 1]
BUY = dict(step=8, round=13, slot=2, code=3, spent=3)


def frame(step, point, cards, action=None, *, rnd=13, sold=1):
    return dict(step=step, round=rnd, point=point, cards=deepcopy(cards), gold=3,
                sold=sold, act=json.dumps(action) if action else None, offers=0, ok=True)


def pair(step, before, after, kind, rnd=13, **kwargs):
    act = dict(kind=kind, **kwargs)
    return (frame(step, "before", before, act, rnd=rnd, sold=0 if kind=="sell" else 1),
            frame(step, "after", after, act, rnd=rnd))


def end(step, cards, rnd=13):
    return {p:frame(step, p, cards, rnd=rnd) for p in ("layout", "cleanup", "end")}


def stream_for(pairs, finish):
    earlier = {r:end(0, [], r) for r in range(1, FIRST["rnd"])}
    return labels.ordered(FIRST, pairs, {**earlier, **finish})


def sale():
    buy = pair(8, PAIR, [ELITE], "buy", idx=1)
    buy[1]["gold"] = 0
    return {7:pair(7, [ORIGINAL, *PAIR], PAIR, "sell", uid=10), 8:buy}


def shelf(step):
    return {2:(3, 0)}, {2:3} if step==8 else {}


def reference(pairs):
    return labels.reference_purchase(FIRST, pairs, {8:BUY}, shelf, BOOK)


class FollowupTests(unittest.TestCase):
    def test_confirmed_new_opportunity_and_deployed_upgrade(self):
        pairs = sale()
        ref = reference(pairs)
        self.assertEqual((ref["name"], ref["immediateUpgrade"], ref["immediateFieldedUpgrade"]),
                         ("upgrade", True, True))
        stream = stream_for(pairs, {13:end(9, [ELITE])})
        arm = labels.labels(stream, FIRST, {8:BUY}, BOOK, ref)
        self.assertEqual(arm["exit"]["cause"], "sale")
        self.assertEqual(arm["upgrades"][0]["uid"], 22)
        t = arm["targets"]
        self.assertTrue(all(t[k] for k in labels.FOLLOWUP))
        self.assertEqual((t["sameRoundBuys"], t["sameRoundUpgrades"], t["sameRoundFieldedUpgrades"]), (1,1,1))
        self.assertIsNone(t["uidAt14"])
        self.assertFalse(t["uidAtEnd"])

    def test_preexisting_offer_or_refresh_or_unpaid_is_not_a_transfer(self):
        for case in ("available", "refresh", "pending", "differentRound", "zeroPrice", "later"):
            with self.subTest(case=case):
                pairs = sale()
                buys = {8:dict(BUY)}
                shop = shelf
                if case == "available":
                    shop = lambda _:shelf(8)
                elif case == "refresh":
                    shop = lambda i:({2:(1, 0)}, {}) if i==7 else shelf(8)
                elif case == "pending":
                    pairs[8][0]["offers"] = 1
                elif case == "differentRound":
                    buys[8]["round"] = 14
                elif case == "zeroPrice":
                    buys[8]["spent"] = 0
                else:
                    buys[9] = buys.pop(8)
                self.assertIsNone(labels.reference_purchase(FIRST, pairs, buys, shop, BOOK))

    def test_no_applied_sale_or_gain_rejected(self):
        for case in ("noSale", "wrongUid", "noReceipt", "noGain", "duplicate", "wrongDebit"):
            with self.subTest(case=case), self.assertRaises(ValueError):
                pairs = sale()
                if case == "noSale":
                    pairs[7][1]["sold"] = 0
                elif case == "wrongUid":
                    pairs[7][0]["act"] = '{"kind":"sell","uid":20}'
                elif case == "noReceipt":
                    pairs[8][1]["ok"] = False
                elif case == "noGain":
                    pairs[8][1]["cards"] = PAIR
                elif case == "wrongDebit":
                    pairs[8][1]["gold"] = 3
                else:
                    pairs[7][1]["cards"].append(PAIR[0])
                reference(pairs)

    def test_delayed_equipment_upgrade_and_later_board(self):
        original = [ORIGINAL, *PAIR]
        upgraded = [ORIGINAL, [22,4,2]]
        pairs = {7:pair(7, original, original, "end"),
                 9:pair(9, original, upgraded, "equip", 14, target=20),
                 10:pair(10, upgraded, [ORIGINAL, ELITE], "field", 14, uid=22)}
        finish = {13:end(8,original), 14:end(11,[ORIGINAL, ELITE],14)}
        arm = labels.labels(stream_for(pairs, finish), FIRST, {}, BOOK, reference(sale()))
        self.assertEqual(arm["followup"]["firstUpgradeRound"], 14)
        self.assertEqual(arm["upgrades"][0]["action"], "equip")
        self.assertEqual(arm["deployments"][0]["step"], 10)
        t = arm["targets"]
        self.assertFalse(t["followupBought"] or t["followupUpgrade"] or t["followupFieldedUpgrade"])
        self.assertTrue(t["followupUpgradeBy14"] and t["followupFieldedBy14"])
        self.assertTrue(t["uidAt14"])
        self.assertFalse(t["uidFielded14"])

    def test_held_elite_does_not_get_credit_for_new_upgrade(self):
        pre = [ORIGINAL, [22,4,2]]
        after = [ORIGINAL, ELITE]
        pairs = {7:pair(7, pre, after, "field", uid=22)}
        for complete in (False,True):
            finish = {13:end(8, after)}
            if complete:
                finish[14] = end(9,after,14)
            arm = labels.labels(stream_for(pairs,finish), FIRST, {}, BOOK, reference(sale()))
            self.assertEqual(len(arm["deployments"]), 1)
            self.assertEqual(arm["upgrades"], [])
            self.assertFalse(arm["targets"]["followupUpgrade"])
            for field in ("followupUpgradeBy14","followupFieldedBy14","everUpgrade","everFieldedUpgrade"):
                self.assertIs(arm["targets"][field], False if complete else None)

    def test_reacquired_name_does_not_restore_uid(self):
        pairs = sale()
        later = [[13,1,1], ELITE]
        finish = {13:end(9, [ELITE]), 14:end(10, later,14)}
        arm = labels.labels(stream_for(pairs,finish), FIRST, {8:BUY}, BOOK)
        self.assertTrue(arm["ends"][14]["sameName"])
        self.assertFalse(arm["targets"]["uidAt14"])
        self.assertTrue(arm["targets"]["uidSoldSameRound"])
        self.assertTrue(all(arm["targets"][k] is None for k in labels.FOLLOWUP))
        finish[14] = end(10, [ORIGINAL],14)
        with self.assertRaises(ValueError):
            labels.labels(stream_for(pairs,finish), FIRST, {8:BUY}, BOOK)

    def test_cleanup_and_merge_are_distinct_from_direct_sale(self):
        same = [ORIGINAL, [11,1,2]]
        terminal = [[12,2,2]]
        pairs = {7:pair(7,same,terminal,"equip",target=11)}
        arm = labels.labels(stream_for(pairs,{13:end(8,terminal)}),FIRST,{},BOOK)
        self.assertEqual(arm["exit"]["cause"], "merge")
        self.assertFalse(arm["targets"]["uidSoldSameRound"])
        pairs = {7:pair(7,same,same,"end")}
        finish = {13:end(8,[])}
        finish[13]["layout"]["cards"] = same
        arm = labels.labels(stream_for(pairs,finish),FIRST,{},BOOK)
        self.assertEqual(arm["exit"]["cause"], "cleanup")
        self.assertTrue(arm["targets"]["cleanupLost"])
        self.assertFalse(arm["targets"]["uidSoldSameRound"])

    def test_refuse_broken_continuity_and_missing_outcome(self):
        for case in ("broken", "unpaired", "failed", "noEnd", "badUid", "badRound"):
            with self.subTest(case=case), self.assertRaises(ValueError):
                pairs = sale()
                finish = {13:end(9,[ELITE])}
                if case == "broken":
                    pairs[8][0]["cards"] = []
                elif case == "unpaired":
                    pairs[8][1]["act"] = '{"kind":"refresh"}'
                elif case == "failed":
                    pairs[8][1]["ok"] = False
                elif case == "noEnd":
                    finish = {}
                elif case == "badUid":
                    pairs[7][0]["cards"][0][0] = True
                else:
                    finish[13]["end"]["round"] = 12
                stream = stream_for(pairs,finish)
                labels.labels(stream,FIRST,{8:BUY},BOOK)

    def test_exclude_other_splits_before_touching_receipts(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/"frozen.json").write_text('{"validationOnly":true}', encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Unpinned training trial"):
                labels.summarize(folder)

    def test_board_binding_rejects_another_copy_and_repetition(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            vocab = folder/"vocab.json"
            vocab.write_text(json.dumps({"chess":["A"]}), encoding="utf8")
            finish = {1:end(9, [[12,1,1]], 1)}
            row = dict(q=dict(st=dict(seed=42, round=1, band="band_bonus")),
                       a=dict(board=[[12,"9,3","UP","chess","A",None]]))
            path = folder/"boards.jsonl"
            with patch.object(labels, "VOCAB", vocab):
                path.write_text(json.dumps(row), encoding="utf8")
                labels.verify_boards(folder, 42, finish)
                path.write_text((json.dumps(row)+"\n")*2, encoding="utf8")
                with self.assertRaises(ValueError):
                    labels.verify_boards(folder, 42, finish)
                row["a"]["board"][0][0] = 13
                path.write_text(json.dumps(row), encoding="utf8")
                with self.assertRaises(ValueError):
                    labels.verify_boards(folder, 42, finish)


if __name__ == "__main__":
    unittest.main()
