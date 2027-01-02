"""Memory-only same-price purchase and same-turn disposition fixtures."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_equal_receipt as receipt


BOOK = {1: (1, 2), 2: (1, 2), 3: (3, 4), 4: (3, 4)}
CORES = [(1, 2)]


def example(*, old=(), later=()):
    q = dict(seed=45, round=10, step=5, count=2, expected=0, alternative=1,
             original=dict(index=0, slot=2, code=3, tier=4),
             changed=dict(index=1, slot=5, code=1, tier=4),
             price=3, gold=8, room=5, life=9, level=4, fingerprint="f"*64)
    actions = {}
    state = dict(round=10, seed=45, cards=list(old), sold=6, gold=8, room=5,
                 offers=0, overflow=False, ok=True)
    for j, (op, change) in enumerate([
            (dict(kind="buy", idx=5), dict(cards=[*old, [8, 1, 2]], gold=5, room=4)),
            *later, (dict(kind="end"), {})], 5):
        before = dict(state, step=j, point="before", act=json.dumps(op), ok=True)
        state = dict(before, **change)
        state["point"] = "after"
        actions[j] = (deepcopy(before), deepcopy(state))
    finish = {key: deepcopy(dict(state, step=j+2, point=key, act=None))
              for key in ("layout", "cleanup", "end")}
    return dict(q=q, side="changed", actions=actions, finish={10: finish}, tail=(j+2,j+2),
                book=BOOK, cores=CORES, owned=sorted((k, z) for _, k, z in old))


def simulate(case, *, change=None):
    """Use the real offer parser, candidate binding and raw step interpretation."""
    q = case["q"]
    global_ = [0.]*32
    global_[1:4] = [8/20, 9/40, 4/6]
    global_[9] = .5
    tf = [global_]
    ti = [(0, 0, 0, 10, 1, 0)]
    for code, slot in ((3, 2), (1, 5)):
        f = [0.]*32
        f[0] = f[3] = f[14] = 1.
        f[2], f[6] = .6, 4/6
        tf.append(f)
        ti.append((2, code, 0, 0, 0, slot+1))
    inputs = (ti, tf, [1, 1], [(1, -1), (2, -1)], [3, 1], [2., 1.], [0, 0], "f"*64)
    cards = {k: dict(name=str(k), tier=4, core=k==1, baseId=str(k)) for k in (1, 3)}
    mark = dict(step=5, round=10, count=2, expected=0, alternative=1)
    guard = dict(seed=45, step=5, round=10, code=1, slot=5, tier=4, families=CORES, deploy=False)
    branch = dict(mark, seed=45, band="band_bonus", original=json.dumps(dict(kind="buy", idx=2)),
                  appliedChoice=json.dumps(dict(kind="buy", idx=5)))
    events = {b"ARK_BRANCH ": [branch], b"ARK_COST ": [
        dict(step=j, seed=45, round=10, ns=70) for j in case["actions"]]}
    if change:
        change(guard, events, inputs)
    spec = dict(args=["engine", "outputs", "policy", "1", "45"], settings=dict(
        ECON_COOP_BANDS="band_bonus,other", ARK_GUARD_FIELD=json.dumps(guard),
        ARK_OFFLINE_BRANCH=json.dumps({"45": mark})))
    with (patch.object(Path, "open", return_value=BytesIO(bytes(10)+b"\x01\x00")),
          patch.object(Path, "read_bytes", return_value=json.dumps(spec).encode()),
          patch.object(receipt, "_inputs", return_value=inputs),
          patch.object(receipt, "_tail", return_value=case["tail"]),
          patch.object(receipt, "families", return_value=CORES),
          patch.object(receipt.labels, "catalog", return_value=(None, None, BOOK)),
          patch.object(receipt.offer, "_catalog", return_value=cards),
          patch.object(receipt.retain, "raw", side_effect=lambda f, k: events.get(k, [])),
          patch.object(receipt.retain, "receipts", return_value=([], case["actions"], case["finish"]))):
        return receipt.follow(Path("synthetic"), q, case["side"])


class EqualReceiptTests(unittest.TestCase):
    def test_only_a_real_post_cleanup_layout_choice_advances_end(self):
        def read_tail(types):
            n = len(types)+2
            raw = {"round.i16": struct.pack(f"<{n}h", *([10]*(n-1)), 11),
                   "kc.i32": struct.pack("<i", 1)*n, "a.i16": bytes(2*n),
                   "ct.u8": bytes([0, *types, 3])}
            with patch.object(Path, "read_bytes", lambda p:raw[p.name]):
                return receipt._tail(Path("synthetic"), {0: (dict(round=10), {})}, 10)
        self.assertEqual(read_tail([]), (1,1))
        self.assertEqual(read_tail([15,15]), (3,3))
        self.assertEqual(read_tail([15,14]), (2,3))
        for kinds in ([2], [15,1], [14,14], [14,15]):
            with self.assertRaises(ValueError):
                read_tail(kinds)
        case = example()
        case["finish"][10]["end"]["step"] += 1
        with self.assertRaises(ValueError):
            receipt._ledger(**case)
        case["tail"] = (8, 9)
        self.assertTrue(receipt._ledger(**case)["kept"])

    def test_full_purchase_links_both_slots_and_greedy_choice(self):
        answer = simulate(example())
        self.assertEqual((answer["uid"], answer["endZone"], answer["price"]), (8, 2, 3))
        self.assertTrue(answer["kept"])
        self.assertFalse(answer["sold"] or answer["fielded"] or answer["final"])
        for change in (
            lambda g, e, t: g.update(deploy=True),
            lambda g, e, t: e[b"ARK_BRANCH "][0].update(alternative=0),
            lambda g, e, t: e[b"ARK_BRANCH "][0].update(original='{"kind":"buy","idx":5}'),
            lambda g, e, t: e[b"ARK_COST "].pop(),
            lambda g, e, t: e.update({b"ARK_DEPLOY ": [1]}),
            lambda g, e, t: t[1][2].__setitem__(2, .4),
            lambda g, e, t: t[1][2].__setitem__(10, 1),
            lambda g, e, t: t[5].reverse(),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                simulate(example(), change=change)
        for field, value in (("fingerprint", "stale"), ("room", 4), ("gold", 7), ("price", 4)):
            case = example()
            case["q"][field] = value
            with self.assertRaises(ValueError):
                simulate(case)

    def test_last_core_and_later_repurchase_do_not_restore_the_uid(self):
        answer = receipt._ledger(**example(later=[
            (dict(kind="field", uid=8), dict(cards=[[8, 1, 1]])),
            (dict(kind="sell", uid=8), dict(cards=[], sold=7)),
            (dict(kind="buy", idx=2), dict(cards=[[9, 1, 2]]))]))
        self.assertTrue(answer["fielded"] and answer["sold"])
        self.assertFalse(answer["kept"] or answer["final"])
        self.assertEqual(answer["soldStep"], 7)
        self.assertEqual(answer["lastCoreSales"], [dict(step=7, uid=8, code=1, zone=1)])

    def test_same_name_and_elite_copy_in_any_zone_prevent_false_last_sale(self):
        for code, zone in ((1, 1), (2, 2)):
            old = [[7, code, zone]]
            a = receipt._ledger(**example(old=old, later=[
                (dict(kind="sell", uid=8), dict(cards=old, sold=7))]))
            self.assertTrue(a["sold"])
            self.assertEqual((a["oldUids"], a["lastCoreSales"]), ([7], []))
            b = receipt._ledger(**example(old=old, later=[
                (dict(kind="sell", uid=7), dict(cards=[[8, 1, 2]], sold=7))]))
            self.assertFalse(b["sold"])
            self.assertTrue(b["kept"])

    def test_overflow_may_be_an_item_but_a_temporary_operator_requires_it(self):
        # This protocol excludes pre-existing hidden overflow of *any* type.
        case = example()
        case["actions"][5][0]["overflow"] = True
        with self.assertRaises(ValueError):
            receipt._ledger(**case)
        with self.assertRaises(ValueError):
            receipt._ledger(**example(old=[[7, 2, 3]]))
        for extra in ([], [[7, 2, 3]]):
            case = example(later=[
                (dict(kind="buy", idx=1), dict(cards=[[8, 1, 2], *extra], overflow=True)),
                (dict(kind="sell", uid=8), dict(cards=extra, sold=7))])
            checked = receipt._ledger(**case)
            self.assertEqual(len(checked["lastCoreSales"]), int(not extra))

    def test_no_sale_inference_from_upgrade_cleanup_or_failed_click(self):
        old = [[7, 1, 2]]
        merged = receipt._ledger(**example(old=old, later=[
            (dict(kind="buy", idx=4), dict(cards=[[7, 2, 2]]))]))
        self.assertFalse(merged["sold"] or merged["kept"])
        self.assertEqual(merged["missing"]["kind"], "buy")
        case = example(later=[(dict(kind="sell", uid=8), dict(ok=False))])
        for p in ("cleanup", "end"):
            case["finish"][10][p].update(cards=[], sold=7)
        cleaned = receipt._ledger(**case)
        self.assertFalse(cleaned["sold"] or cleaned["kept"] or cleaned["lastCoreSales"])
        self.assertEqual(cleaned["missing"]["point"], "cleanup")

    def test_sale_of_an_unrelated_uid_can_coincide_with_an_upgrade(self):
        checked = receipt._ledger(**example(old=[[7, 1, 1], [9, 3, 2]], later=[
            (dict(kind="sell", uid=9), dict(cards=[[11, 2, 1]], sold=7))]))
        self.assertFalse(checked["sold"] or checked["kept"] or checked["lastCoreSales"])
        self.assertEqual(checked["missing"], dict(point="action", step=6, kind="sell"))

    def test_purchase_retains_old_uid_and_cannot_silently_sell(self):
        for change in (dict(cards=[[6, 1, 2], [8, 1, 2]]), dict(cards=[[7, 1, 2]]),
                       dict(cards=[[7, 1, 2], [8, 1, 1]]), dict(sold=7), dict(gold=4), dict(ok=False),
                       dict(room=5), dict(room=3), dict(room=4.)):
            case = example(old=[[7, 1, 2]])
            case["actions"][5][1].update(change)
            with self.assertRaises(ValueError):
                receipt._ledger(**case)

    def test_reject_incomplete_and_conflicting_sale_evidence(self):
        for change in (dict(cards=[], sold=6), dict(cards=[[8, 1, 2]], sold=7)):
            with self.assertRaises(ValueError):
                receipt._ledger(**example(later=[(dict(kind="sell", uid=8), change)]))
        case = example()
        case["actions"].pop(6)
        with self.assertRaises(ValueError):
            receipt._ledger(**case)
        case = example(later=[(dict(kind="sell", uid=8), dict(cards=[], sold=7))])
        case["finish"][10]["end"]["cards"] = [[8, 1, 2]]
        with self.assertRaises(ValueError):
            receipt._ledger(**case)


if __name__ == "__main__":
    unittest.main()
