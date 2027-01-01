"""Synthetic, single-seed four-seat archives. No simulator, native runtime or weights."""
from collections import Counter
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ark_buy_follow as audit
from ark_final_board import BAND, MODE

BOOK = ({"normal": 1, "elite": 2}, {"normal": "core", "elite": "core"},
        {1: ("core", 1, 2), 2: ("core", 1, 2)})
STEP = 11


def archive(folder, *, action=1, last=14, field=False, merge=False):
    """The addressed seat can die in R13 while another seat reaches R14."""
    bands = [BAND, "b", "c", "d"]
    games, frames = [], []
    nums, counts, picks, lengths, tokens, floats = [], [], [], [], [], []
    types, codes, pointers = [], [], []
    draft = list(enumerate(bands))

    def step(r, cards=(), kind=0, chosen=0, sale=None):
        nums.append(r)
        start = len(tokens)
        tokens.append((0, 0, 0, r, 1) + (0,) * 7)
        for code, area in cards:
            tokens.append((1, code) + (0,) * 9 + (area,))
        start_k = len(types)
        if r == 12 and len(nums) == STEP+1:
            slot = len(tokens)-start
            tokens.append((2, 1, 0, 0, 0, 1) + (0,) * 6)
            types.extend([0, 1, 3])
            codes.extend([0, 1, 0])
            pointers.extend([(-1, -1), (slot, -1), (-1, -1)])
            picks.append(chosen)
        else:
            types.append(kind)
            codes.append(cards[sale][0] if sale is not None else 0)
            pointers.append((sale+1 if sale is not None else -1, -1))
            picks.append(0)
        counts.append(len(types)-start_k)
        lengths.append(len(tokens)-start)
        for tk in tokens[start:]:
            f = [0] * 32
            if tk[0] == 2:
                f[0] = f[3] = f[14] = 1
                f[7] = sum(c == 1 for c, _ in cards) / 2
                f[8] = int(any(c == 2 for c, _ in cards))
                f[10] = int(merge)
            floats.append(f)

    for seat in range(4):
        start, kstart, lp = len(nums), len(types), []
        for r in range(1, (last if seat == 0 else 14)+1):
            begin = len(nums)
            held = []
            if seat == 0 and r == 12:
                held = [(1, 2), (1, 3)] if merge else [(2, 2)]
                step(r, held, chosen=action)
                if action == 1:
                    if not merge:
                        step(r, [(1, 3), (2, 2)], kind=2, sale=0)
                    held = [(2, 2)]
            elif seat == 0 and r == 13:
                step(r, [(2, 1)], kind=2, sale=0)
            if not (seat == 0 and r == 12 and action == 0):
                step(r, held)
            after = [[7, "9,4", "UP", "chess", "elite", []]] if held and field else []
            lp.append([r, 10, 4, len(after), 8])
            if seat == 0 and r >= 12:
                hand = [dict(u=7, k="chess", id="elite")] if held else []
                st = dict(seed=11, band=BAND, round=r, boss=r >= 14, hidden=False, lp=10,
                          shop=dict(level=4), hand=hand, temp=[], board=[])
                us = dict(steps=len(nums)-begin, buys=int(r == 12 and action == 1),
                          sells=int(r == 13 or r == 12 and action == 1 and not merge),
                          refreshes=int(r == 12 and action == 2))
                frames.append(dict(q=dict(st=st, us=us), a=dict(board=after, lc=None, sw=[])))
        coop = dict(seat=seat, mode=MODE, seats=4, draft=draft,
                    pairs=[[14, [[0,1], [2,3]] if last == 14 else [[1,2], [3]]]])
        games.append(dict(seed=11, band=bands[seat], start=start, n=len(nums)-start,
                          kstart=kstart, k=len(types)-kstart, err=None, real=dict(lp=lp, coop=coop)))

    def emit(name, rows, fmt):
        (folder / name).write_bytes(b"".join(struct.pack("<"+fmt, *x) for x in rows))

    for name, rows, fmt in (("a.i16", picks, "h"), ("round.i16", nums, "h"), ("kc.i32", counts, "i"),
                            ("tn.u8", lengths, "B"), ("ct.u8", types, "B"), ("cA.u16", codes, "H")):
        emit(name, zip(rows), fmt)
    emit("cp.i16", pointers, "2h")
    emit("ti.i16", tokens, "12h")
    emit("tf.f16", floats, "32e")
    plan = dict(settings=dict(ECON_VERSION="act3autochess@V3_1_1", ECON_MODE=MODE,
                              ECON_COOP_BANDS=",".join(bands)), args=["", "", "policy", "1", "11"])
    sizes = dict(N=len(nums), K=len(types))
    for name, value in (("plan", plan), ("games", dict(mode="policy", games=games, **sizes)),
                        ("tok", dict(TI=12, TF=32, T=len(tokens), **sizes))):
        (folder / (name+".json")).write_text(json.dumps(value), encoding="utf8")
    return frames


class BuyFollowTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(audit, "_book", return_value=BOOK))
        self.frames = archive(self.folder)

    def run_case(self, step=STEP, code=1):
        (self.folder / "boards.jsonl").write_text(
            "".join(json.dumps(r)+"\n" for r in self.frames), encoding="utf8")
        return audit.follow(self.folder, step, code)

    def test_sale_from_temp_then_last_elite_on_board(self):
        out = self.run_case()
        self.assertEqual((out["before"], out["after"]), ([0,1], [1,1]))
        self.assertTrue(out["acquired"])
        self.assertFalse(out["merged"])
        self.assertEqual(out["saleCount"], 2)
        self.assertEqual(out["firstSale"], dict(round=12, step=12, code=1, zone=3,
                                               copies=2, lastCopy=False, removed=True))
        self.assertEqual(out["firstLastSale"], dict(round=13, step=14, code=2, zone=1,
                                                   copies=1, lastCopy=True, removed=True))
        self.assertIs(out["fieldedBy14"], False)
        self.assertEqual(out["identity"], "sameBaseNotUid")

    def test_no_credited_buy_on_control_even_if_same_name_fielded(self):
        for pick, name in ((0, "end"), (2, "refresh")):
            self.frames = archive(self.folder, action=pick, field=True)
            out = self.run_case()
            self.assertEqual(out["action"], name)
            self.assertFalse(out["acquired"])
            self.assertTrue(out["rounds"]["12"]["fieldedElite"])
            self.assertEqual(out["firstSale"], out["firstLastSale"])

    def test_merged_requires_offer_and_inventory(self):
        self.frames = archive(self.folder, merge=True, field=True)
        out = self.run_case()
        self.assertEqual((out["before"], out["after"]), ([2,0], [0,1]))
        self.assertTrue(out["acquired"] and out["merged"] and out["fieldedBy14"])
        # The observed upgrade is not credited to this buy if the slot disagrees.
        with (self.folder/"tf.f16").open("r+b") as stream:
            stream.seek((STEP + 3)*64 + 20)
            stream.write(struct.pack("<e", 0))
        self.assertIsNone(self.run_case()["acquired"])

    def test_single_copy_drop_cannot_prove_three_card_merge(self):
        obs = {12:[dict(step=1, kind=1, slot=3, shopCopies=2, shopElite=0, instant=True,
                        cards=Counter({(1,2):2})),
                   dict(step=2, kind=0, cards=Counter({(1,2):1, (2,2):1}))]}
        out = audit._outcomes(obs, 1, 1, (1,2))
        self.assertIsNone(out["acquired"])
        self.assertIsNone(out["merged"])

    def test_eliminated_seat_not_a_negative_or_a_teammate(self):
        self.frames = archive(self.folder, last=13)
        other = json.loads(json.dumps(self.frames[-1]))
        other["q"]["st"].update(round=14, band="b")
        self.frames.append(other)
        out = self.run_case()
        self.assertIs(out["rounds"]["13"]["fielded"], False)
        self.assertIs(out["rounds"]["14"]["fielded"], None)
        self.assertIs(out["fieldedBy14"], None)

    def test_missing_duplicate_or_unowned_frame_rejected(self):
        for error in ("missing", "duplicate", "uid", "seed", "failed", "inventory"):
            with self.subTest(error=error):
                self.frames = archive(self.folder, field=True)
                row = self.frames[0]
                if error == "missing": self.frames.pop()
                if error == "duplicate": self.frames.append(row)
                if error == "uid": row["a"]["board"][0][0] = 42
                if error == "seed": row["q"]["st"]["seed"] = 12
                if error == "failed": row["q"]["us"]["sells"] = 0
                if error == "inventory": row["q"]["st"]["hand"].append(dict(u=9,k="chess",id="normal"))
                with self.assertRaises(ValueError):
                    self.run_case()

    def test_wrong_key_or_seat_rejected(self):
        for step, code in ((True,1), (STEP,2), (STEP,True), (0,1), (STEP+1,1), (28,1)):
            with self.assertRaises(ValueError):
                self.run_case(step, code)

    def test_sale_cannot_be_silently_misattributed(self):
        with (self.folder/"cp.i16").open("r+b") as stream:
            stream.seek((STEP+3)*4)
            stream.write(struct.pack("<2h", 2, -1))
        with self.assertRaisesRegex(ValueError, "sale"):
            self.run_case()

    def test_ambiguous_delta_is_not_a_receipt(self):
        obs = {12:[dict(step=1, kind=3, cards=Counter({(1,1):1})),
                   dict(step=2, kind=2, code=1, zone=1, cards=Counter({(1,1):1})),
                   dict(step=3, kind=0, cards=Counter({(1,2):1}))]}
        out = audit._outcomes(obs, 1, 1, (1,2))
        self.assertTrue(out["firstSale"]["lastCopy"])
        self.assertIsNone(out["firstSale"]["removed"])


if __name__ == "__main__":
    unittest.main()
