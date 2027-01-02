"""Interpretable R10 features from one seat's pre-purchase observation.

Raw counts and booleans in INPUTS order. A pair means this normal purchase
would add a second ordinary copy. OtherShelf counts additional unsold copies
of that base, excluding the selected slot. A bond matches an enabled,
represented bond on the current board, not a predicted new activation.
Deltas are replacement minus original, except scoreGap (original minus
replacement). No step, slot, seed, operator identity or outcome is a feature.
"""
from collections import Counter
from functools import lru_cache
import json
from math import isfinite
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_equal_offer as offer
from ark_final_board import CHESS, _read, _vocabulary
from ark_trade_targets import _inputs, _amount, require

INPUTS = ("life", "cashAfter", "room", "level", "refreshes", "deployed", "capacity", "cores", "healers",
          "originalTier", "changedTier", "originalOwned", "changedOwned", "originalPair", "changedPair",
          "originalOtherShelf", "changedOtherShelf", "bondDelta", "medicDelta", "scoreGap")
BOND, ITEM = 3, 4


@lru_cache(maxsize=1)
def _cards():
    vocab, cores = _vocabulary()
    raw = _read(CHESS)
    return {i: raw[key] for i, key in enumerate(vocab, 1)}, {raw[key]["baseId"] for key in cores}


def _current(folder, q):
    """Rebuild both ranked choices. Read round offsets only through this step."""
    require(type(q) is dict and type(q.get("step")) is int and 0 <= q["step"] < 1_000_000,
            "Invalid equal-offer marker")
    n = q["step"] + 1
    with (folder / "round.i16").open("rb") as stream:
        buf = stream.read(2*n)
    require(len(buf) == 2*n, "Truncated round prefix")
    rounds = struct.unpack(f"<{n}h", buf)
    require(rounds[0] >= 0 and rounds[-1] == offer.ROUND and all(a <= b for a,b in zip(rounds, rounds[1:])),
            "Wrong seat or round")
    inputs = _inputs(folder, q["step"])
    scores = inputs[5]
    require(q.get("fingerprint") == inputs[-1] and all(map(isfinite, scores))
            and all(all(map(isfinite, row)) for row in inputs[1]), "Invalid observation fingerprint or scores")
    best = max(range(len(scores)), key=scores.__getitem__)
    point = offer._select(q["step"], best, inputs)
    # JSON typing distinguishes booleans, integers and real-valued logits.
    require(point is not None and json.dumps(point, sort_keys=True, allow_nan=False) ==
            json.dumps({k:q.get(k) for k in point}, sort_keys=True, allow_nan=False),
            "Frozen action, price or observation mismatch")
    return inputs, point


def _holdings(ti, tf, cards, cores, room):
    units = [(t,f) for t,f in zip(ti,tf) if t[0] == offer.UNIT]
    normal, elite, field = Counter(), Counter(), Counter()
    healers = 0
    for t,f in units:
        require(t[1] in cards and t[11] in (1,2), "Unknown or overflow operator")
        rec = cards[t[1]]
        base = rec["baseId"]
        require(f[0] == rec["isGolden"] and _amount(f[1],6) == rec["tier"]
                and f[10] == rec["isDiy"] and f[4] in (0,1)
                and (rec["isDiy"] or f[4] == (rec["profession"] == "MEDIC"))
                and f[14:17] == (t[11] == 1, t[11] == 2, False), "Conflicting operator identity or zone")
        (elite if rec["isGolden"] else normal)[base] += 1
        field[base] += t[11] == 1
        healers += int(f[4])
    for t,f in units:
        base = cards[t[1]]["baseId"]
        require(f[2]*2 == normal[base] and f[3] == bool(elite[base]) and f[13]*2 == field[base],
                "Conflicting roster copies")
    g = tf[0]
    cap = _amount(g[10],10)
    deployed = sum(field.values())
    # Hand summons can occupy slots without producing UNIT or ITEM tokens.
    hand = sum(t[0] in (offer.UNIT,ITEM) and t[11] == 2 for t in ti)
    require(hand + room <= 10 and 0 < cap and deployed <= cap and _amount(g[16],cap) == deployed
            and _amount(g[11],3) == healers and _amount(g[12],18) == len(units),
            "Conflicting capacity or roster totals")
    return normal, elite, (deployed, cap, len(cores & (normal.keys() | elite.keys())), healers)


def _shop(ti, tf, cards, normal, elite):
    enabled, bonds, slots, unsold = set(), set(), set(), Counter()
    for t,f in zip(ti,tf):
        if t[0] == BOND:
            b = t[1]
            require(1 <= b <= 26 and b not in bonds and f[4] in (0,1) and f[9] in (0,1)
                    and f[10] == 1 and f[0] >= 0 and not (f[9] and f[0]), "Invalid visible bond")
            bonds.add(b)
            if not f[4] and f[0] > 0:
                enabled.add(b)
        elif t[0] == offer.SHOP:
            require(1 <= t[5] <= 8 and t[5] not in slots, "Duplicate shop location")
            slots.add(t[5])
            if not t[1]:
                continue
            require(t[1] in cards and not t[2] and f[0] == f[14] == 1 and f[1] == f[15] == 0
                    and f[5] in (0,1), "Invalid operator slot")
            rec = cards[t[1]]
            base = rec["baseId"]
            require(f[7]*2 == normal[base] and f[8] == bool(elite[base])
                    and (rec["isDiy"] or f[9] == (rec["profession"] == "MEDIC")),
                    "Conflicting shop holdings")
            if not f[5]:
                unsold[base] += 1
    require(len(bonds) == 26, "Incomplete visible bonds")
    return enabled, unsold


def features(folder, q) -> list[float]:
    """Recheck a frozen first() marker and return pre-choice features only."""
    inputs, point = _current(Path(folder), q)
    ti, tf, _, pointers, *_ = inputs
    cards, cores = _cards()
    normal, elite, totals = _holdings(ti, tf, cards, cores, point["room"])
    enabled, unsold = _shop(ti, tf, cards, normal, elite)

    def candidate(c):
        base = c["baseId"]
        p, _ = pointers[c["index"]]
        traits = {b for b in ti[p][7:11] if b}
        require(all(1 <= b <= 26 for b in traits) and not cards[c["code"]]["isGolden"]
                and unsold[base] >= 1, "Invalid selected operator")
        return (c["tier"], bool(normal[base] or elite[base]), normal[base] == 1,
                unsold[base]-1, len(traits & enabled), tf[p][9], c["score"])

    old, new = candidate(point["original"]), candidate(point["changed"])
    values = [point["life"], point["gold"]-point["price"], point["room"], point["level"],
              _amount(tf[0][6],16), *totals, old[0], new[0], old[1], new[1], old[2], new[2],
              old[3], new[3], new[4]-old[4], new[5]-old[5], old[6]-new[6]]
    require(len(values) == len(INPUTS) and all(map(isfinite, values)), "Bad feature vector")
    return list(map(float, values))
