"""First same-price R10 replacement in a greedy v3_1_1 first-seat trajectory.

All step, candidate and shop indices are zero-based. No chosen-action stream,
future board, settlement or candidate outcomes are inputs. The fingerprint is
the current observation digest used by ark_trade_targets._inputs, not proof
of execution. Run this on a fresh baseline prefix, never on a treated suffix.
"""
from functools import lru_cache
from math import isfinite
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ark_final_board import CHESS, _read, _vocabulary
from ark_trade_targets import _amount, _inputs, require

ROUND = 10
BUY, SELL = 1, 2
UNIT, SHOP = 1, 2


@lru_cache(maxsize=1)
def _catalog():
    vocab, core = _vocabulary()
    cards = _read(CHESS)
    result = {}
    for i, key in enumerate(vocab, 1):
        row = cards[key]
        require(type(row["isDiy"]) is bool and row["chessId"] == key, "Invalid operator catalog")
        if not row["isDiy"]:
            result[i] = dict(name=row["name"], baseId=row["baseId"], tier=row["tier"], core=key in core)
    return result


def _offer(j, inputs, gold, book):
    ti, tf, kinds, pointers, codes, scores, items, _ = inputs
    code = codes[j]
    if kinds[j] != BUY or items[j] or not code or code not in book:
        return None
    p, other = pointers[j]
    require(0 < p < len(ti) and other == -1 and ti[p][:3] == (SHOP, code, 0),
            "Unbound shop candidate")
    slot = ti[p][5] - 1
    require(0 <= slot < 8 and sum(t[0] == SHOP and t[5] == slot + 1 for t in ti) == 1,
            "Ambiguous shop slot")
    f = tf[p]
    if not (f[0] == f[3] == f[14] == 1 and f[1] == f[5] == f[10] == f[15] == 0):
        return None
    price = _amount(f[2], 5)
    if not 0 < price <= gold:
        return None
    require(_amount(f[6], 6) == book[code]["tier"], "Operator tier mismatch")
    return dict(index=j, code=code, slot=slot, price=price, score=scores[j], **book[code])


def _select(step, expected, inputs):
    ti, tf, kinds, _, _, scores, _, fingerprint = inputs
    require(ti[0][0] == 0 and ti[0][3:5] == (ROUND, 1) and kinds[expected] == BUY,
            "Wrong preparation step")
    g = tf[0]
    # Per-round sales, blocked rewards and overflow chess. Regular equipment
    # in the five storage slots is not operator overflow.
    if g[8] or g[17] or g[26] or g[30] or g[31] or any(t[0] == UNIT and t[11] == 3 for t in ti):
        return None
    gold, room = _amount(g[1], 20), _amount(g[9], 10)
    life, level = _amount(g[2], 40), _amount(g[3], 6)
    if not (0 < room <= 10 and life > 0 and 1 <= level <= 6):
        return None
    book = _catalog()
    original = _offer(expected, inputs, gold, book)
    if not original or original["core"]:
        return None
    choices = []
    occupied = {original["slot"]}
    for j in range(len(kinds)):
        if j == expected:
            continue
        c = _offer(j, inputs, gold, book)
        if not c:
            continue
        require(c["slot"] not in occupied, "Duplicate buy index for one slot")
        occupied.add(c["slot"])
        if c["price"] == original["price"] and c["baseId"] != original["baseId"]:
            choices.append(c)
    if not choices:
        return None
    # max retains the first equal value in ascending native candidate order.
    changed = max(choices, key=lambda c: scores[c["index"]])
    return dict(step=step, round=ROUND, count=len(kinds), expected=expected, alternative=changed["index"],
                gold=gold, room=room, price=original["price"], fingerprint=fingerprint, life=life,
                level=level, original=original, changed=changed)


def first(folder):
    """Return the first eligible R10 proposal, or None before the next seat.

    Reconstruct prior R10 choices from greedy logits. A Sell ends eligibility
    for the entire round, regardless of subsequent observations.
    """
    folder = Path(folder)
    previous = -1
    offset = 0
    step = 0
    with (folder / "round.i16").open("rb") as rounds, (folder / "kc.i32").open("rb") as sizes, \
            (folder / "ct.u8").open("rb") as types, (folder / "lg.f32").open("rb") as logits:
        while raw := rounds.read(2):
            require(len(raw) == 2, "Short round")
            rnd, = struct.unpack("<h", raw)
            require(0 <= rnd <= 15, "Invalid round")
            if rnd < previous or rnd > ROUND:
                return None
            previous = rnd
            raw = sizes.read(4)
            require(len(raw) == 4, "Missing candidate count")
            count, = struct.unpack("<i", raw)
            require(0 < count <= 65535, "Bad candidate count")
            if rnd == ROUND:
                types.seek(offset)
                logits.seek(4 * offset)
                kinds, raw = types.read(count), logits.read(4 * count)
                require(len(kinds) == count and len(raw) == 4 * count, "Truncated proposal")
                scores = struct.unpack(f"<{count}f", raw)
                require(all(map(isfinite, scores)), "Non-finite policy score")
                best = max(range(count), key=scores.__getitem__)
                if kinds[best] == SELL:
                    return None
                if kinds[best] == BUY and kinds.count(BUY) >= 2:
                    inputs = _inputs(folder, step)
                    require(inputs[2] == list(kinds) and inputs[5] == list(scores), "Proposal changed")
                    row = _select(step, best, inputs)
                    if row is not None:
                        return row
            offset += count
            step += 1
    return None
