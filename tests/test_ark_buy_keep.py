"""Tiny synthetic decision tensors and seat receipts. No game, model or archive needed."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_buy_keep as keep


def tensors(extra=False):
    cards = [[0]*12, [1, 7] + [0]*9 + [2]]
    if extra:
        cards.append([1, 8] + [0]*9 + [1])
    return (cards, [], [0, 2, 2, 3, 9, 15], [(-1, -1), (1, -1)] + [(-1, -1)]*4,
            [0, 7, 9, 0, 0, 0], [1., 7., 5., 1., 6., 6.], [], "")


def action(step, kind, before, after=None, sold=0, **kw):
    if after is None:
        after = before
    def row(cards, count):
        return dict(step=step, round=12, act=json.dumps(dict(kind=kind, **kw)), ok=True,
                    sold=count, cards=cards)
    return row(before, sold), row(after, sold + (kind == "sell"))


def fixture(replacement="refresh", old=False):
    # In the second case the newly bought card goes first, leaving the old UID.
    task = dict(seed=126940100, slot=0, code=7, family=[7, 8],
                first=dict(step=17, round=12, expected=1, alternative=2, count=3),
                **keep.last_sale(tensors(), 1, [7, 8], 19))
    purchased, target = [43, 7, 2], [41 if old else 43, 7, 2]
    initial = [target] if old else []
    steps = {17: action(17, "buy", initial, initial + [purchased], idx=0),
             18: action(18, "sell", [target, purchased], [target], uid=43) if old else
             action(18, "refresh", [target]),
             19: action(19, replacement, [target])}
    events = [dict(task["first"], seed=task["seed"], original=json.dumps(dict(kind="refresh")),
                   appliedChoice=steps[17][0]["act"], copies=0, uid=0),
              dict(task["second"], seed=task["seed"], original=json.dumps(dict(kind="sell", uid=target[0])),
                   appliedChoice=steps[19][0]["act"], copies=1, uid=target[0])]
    return task, events, steps, target


def finish(cards):
    return {12: {p: dict(cards=cards) for p in ("layout", "cleanup", "end")}}


class KeepTests(unittest.TestCase):
    book = range(1, 10)

    def test_end_wins_tie_and_offer_swap_sell_are_ineligible(self):
        v = tensors()
        self.assertEqual(keep.last_sale(v, 1, [7, 8], 19)["second"]["alternative"], 0)
        v[5][3] = 1.1
        self.assertEqual(keep.last_sale(v, 1, [7, 8], 19)["second"]["alternative"], 3)

    def test_ordinary_and_elite_count_together(self):
        self.assertIsNone(keep.last_sale(tensors(extra=True), 1, [7, 8], 19))

    def test_broken_sale_rejected(self):
        for i, j, value in ((2, 0, 3), (3, 1, (1, 2)), (3, 1, (0, -1)), (4, 1, 8),
                            (5, 1, float("nan")), (5, 3, 8.)):
            v = tensors()
            v[i][j] = value
            with self.subTest(i=i, j=j, value=value), self.assertRaises(ValueError):
                keep.last_sale(v, 1, [7, 8], 19)

    def test_two_equal_cards_need_distinct_uids(self):
        task, events, actions, target = fixture(old=True)
        self.assertEqual(keep.bind(task, events, actions, "refresh", self.book), (43, 41))
        actions[19][0]["cards"] = [target, [44, 8, 2]]
        with self.assertRaises(ValueError):
            keep.bind(task, events, actions, "refresh", self.book)

    def test_wrong_number_or_zone_or_failed_replacement_rejected(self):
        for key in ("uid", "zone", "ok"):
            task, events, actions, _ = fixture()
            if key == "uid":
                events[1]["uid"] = 44
            elif key == "zone":
                task["zone"] = 1
            else:
                actions[19][1]["ok"] = False
            with self.subTest(key=key), self.assertRaises(ValueError):
                keep.bind(task, events, actions, "refresh", self.book)

    def test_immediate_sale_requires_confirmed_disappearance(self):
        task, _, steps, target = fixture()
        steps[20] = action(20, "sell", [target], [], uid=43)
        steps[21] = action(21, "end", [])
        row = keep.track(task, steps, finish([]), 43, self.book)
        self.assertTrue(row["immediatelySold"])
        self.assertTrue(row["resoldR12"])
        steps[20][1]["cards"] = [target]
        with self.assertRaises(ValueError):
            keep.track(task, steps, finish([]), 43, self.book)

    def test_same_name_different_copy(self):
        task, _, steps, target = fixture()
        both = [target, [44, 7, 2]]
        steps[20] = action(20, "buy", [target], both, idx=1)
        steps[21] = action(21, "sell", both, [target], uid=44)
        steps[22] = action(22, "end", [target])
        row = keep.track(task, steps, finish([target]), 43, self.book)
        self.assertFalse(row["resoldR12"])
        self.assertTrue(row["familyResoldR12"])
        del steps[20]
        with self.assertRaises(ValueError):
            keep.track(task, steps, finish([target]), 43, self.book)

    def test_end_and_unreached_rounds_are_not_negative_examples(self):
        task, _, steps, target = fixture("end")
        final = finish([target])
        final[12]["end"]["cards"] = []
        row = keep.track(task, steps, final, 43, self.book)
        self.assertIsNone(row["immediatelySold"])
        self.assertFalse(row["resoldR12"])
        self.assertEqual(row["locations"]["12"], dict(layout=2, cleanup=2, end=0))
        self.assertIsNone(row["locations"]["13"])


if __name__ == "__main__":
    unittest.main()
