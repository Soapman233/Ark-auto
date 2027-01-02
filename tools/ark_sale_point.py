"""Find a last-copy sale with a same-price substitute using only pre-choice tensors."""
from math import isfinite
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ark_trade_targets import _amount, _inputs, require

SELL, END = 2, 0
FEATURES = ("round", "life", "gold", "room", "level", "deployed", "cap", "price",
            "board", "coreFamilies", "targetTier", "otherTier", "otherCopies",
            "targetAge", "otherAge", "otherMedic", "affordMerge", "fundMerge",
            "shelfPairs", "altGap", "endGap")


def select(step, inputs, families):
    ti, tf, kinds, ptr, ids, logits, items, pin = inputs
    require(len(ti) == len(tf) and ti and ti[0][0] == 0 and
            len(kinds) == len(ptr) == len(ids) == len(logits) == len(items) and kinds and
            all(map(isfinite, logits)) and all(map(isfinite, (v for f in tf for v in f))), "Bad sale inputs")
    top = max(range(len(kinds)), key=logits.__getitem__)
    pair = {c: f for f in families for c in f}
    require(len(pair) == 8 and len(families) == 4, "Incomplete core catalog")
    rnd, phase = ti[0][3:5]
    g = tf[0]
    if not (1 <= rnd <= 14 and phase == 1 and kinds[top] == SELL and ids[top] in pair
            and kinds.count(END) == 1 and not g[17] and not g[26]):
        return None
    units = [t for t in ti if t[0] == 1]
    deployed = sum(t[11] == 1 for t in units)
    if not deployed or any(t[11] not in (1,2) for t in units) or len(
            [t for t in ti if t[0] == 4 and t[11] == 3]) > 5:
        return None
    if sum(t[1] in pair[ids[top]] for t in units) != 1:
        return None

    def sale(j):
        pos, second = ptr[j]
        require(kinds[j] == SELL and not items[j] and 0 < pos < len(ti) and second == -1
                and ti[pos][:2] == (1, ids[j]), "Unbound sale")
        t, f = ti[pos], tf[pos]
        if (any(t[2:5]) or any(f[k] for k in (0,5,10,17,18)) or t[11] not in (1,2)
                or (t[11] == 1 and deployed <= 1)):
            return None
        price = _amount(f[8],6)
        if price:
            return dict(index=j, code=ids[j], zone=t[11], price=price, tier=_amount(f[1],6),
                        copies=_amount(f[2],2), age=_amount(f[6],14), medic=int(f[4]))

    main = sale(top)
    if main is None:
        return None
    choices = [s for j, k in enumerate(kinds) if k == SELL and ids[j] not in pair and (s := sale(j))
               and (s["price"],s["zone"]) == (main["price"],main["zone"])]
    if not choices:
        return None
    alt = max(choices, key=lambda c: logits[c["index"]])
    end = kinds.index(END)
    gold = _amount(g[1],20)
    room = _amount(g[9],10)
    life, level, cap = _amount(g[2],40), _amount(g[3],6), _amount(g[10],10)
    require(main["copies"] == 1 and 0 <= room <= 10 and 0 < deployed <= cap and life > 0,
            "Wrong pre-sale roster")
    shelf = [f for t,f in zip(ti,tf) if t[0] == 2 and t[1] and f[0] == 1 and not f[5]]
    costs = [_amount(f[2],5) for f in shelf if f[10]]
    x = [rnd,life,gold,room,level,deployed,cap,main["price"],int(main["zone"]==1),
         len({pair[t[1]][0] for t in units if t[1] in pair}),main["tier"],alt["tier"],alt["copies"],
         main["age"],alt["age"],alt["medic"],sum(p <= gold for p in costs),
         sum(gold < p <= gold+main["price"] for p in costs),sum(f[7] == .5 for f in shelf),
         logits[top]-logits[alt["index"]],logits[top]-logits[end]]
    require(len(x) == len(FEATURES), "Wrong features")
    return dict(step=step, round=rnd, expected=top, count=len(kinds), original=main, other=alt,
                end=end, x=x, fingerprint=pin)


def first(folder, families):
    """The next seat and all subsequent settlements are outside the decision boundary."""
    folder = Path(folder)
    codes = {c for f in families for c in f}
    previous, step, offset = -1, 0, 0
    with (folder/"round.i16").open("rb") as rounds, (folder/"kc.i32").open("rb") as sizes, \
            (folder/"ct.u8").open("rb") as kinds, (folder/"lg.f32").open("rb") as scores, \
            (folder/"cA.u16").open("rb") as ids:
        while raw := rounds.read(2):
            rnd, = struct.unpack("<h",raw)
            require(0 <= rnd <= 15, "Unknown round")
            if rnd < previous or rnd > 14:
                break
            previous = rnd
            n, = struct.unpack("<i", sizes.read(4))
            require(0 < n <= 65535, "Wrong candidate count")
            logits = struct.unpack(f"<{n}f", scores.read(4*n))
            top = max(range(n), key=logits.__getitem__)
            types = kinds.read(n)
            require(len(types) == n and all(map(isfinite,logits)), "Missing proposal")
            if types[top] == SELL and types.count(SELL) > 1:
                ids.seek(2*(offset+top))
                code, = struct.unpack("<H", ids.read(2))
                if code in codes:
                    pick = select(step, _inputs(folder,step), families)
                    if pick is not None:
                        return pick
            step += 1
            offset += n
    return None
