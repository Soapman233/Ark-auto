"""Prospective targets at the first core sale in one v3_1_1 observe dump.

All indices, including Buy.slot, are zero-based. A Field index is legal now.
A Buy is a forecast only: on the next step the runner must rebind it to a
unique, affordable Buy on the same unchanged shelf after a successful sale.
No later actions, sale receipts, purchases or game outcomes are inputs.
"""
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_lineups import read, require
from ark_followup_labels import catalog, inventory

UNIT, SHOP, ITEM = 1, 2, 4
BUY, SELL, FIELD = 1, 2, 6


def _prefix(folder, seed):
    """Stop at the requested action, before its result exists."""
    hit = None
    with (folder / "engine.log").open("rb") as stream:
        for line in stream:
            if hit is None:
                if not line.startswith(b"ARK_HOLD "):
                    continue
                event = json.loads(line[9:])
                require(event["seed"] == seed and type(event["first"]) is bool, "Wrong observe seed")
                if event["first"]:
                    hit = event
            elif line.startswith(b"ARK_SEAT "):
                before = json.loads(line[9:])
                require(before["point"] == "before" and before["ok"] is True and
                        all(before[k] == hit[k] for k in ("step", "round", "seed")), "Missing pre-sale state")
                return hit, before
            elif line.startswith(b"ARK_HOLD "):
                raise ValueError("Missing pre-sale state")
    require(hit is None, "Incomplete pre-sale state")
    return None


def _inputs(folder, step):
    """Seek to just this decision. Offsets count tokens and actions separately."""
    digest = sha256()

    def rows(name, fmt, offset, count):
        rec = struct.Struct("<" + fmt)
        with (folder / name).open("rb") as source:
            source.seek(offset * rec.size)
            buf = source.read(count * rec.size)
        require(len(buf) == count * rec.size, "Truncated " + name)
        digest.update(buf)
        return list(rec.iter_unpack(buf))

    def span(name, fmt):
        counts = [v for v, in rows(name, fmt, 0, step + 1)]
        require(all(0 < n <= 65535 for n in counts), "Invalid trajectory offsets")
        return sum(counts[:-1]), counts[-1]

    require(type(step) is int and 0 <= step < 1_000_000, "Bad proposal step")
    tokens = span("tn.u8", "B")
    candidates = span("kc.i32", "i")
    ti = rows("ti.i16", "12h", *tokens)
    tf = rows("tf.f16", "32e", *tokens)
    kinds = [x for x, in rows("ct.u8", "B", *candidates)]
    ptr = rows("cp.i16", "2h", *candidates)
    ids = [x for x, in rows("cA.u16", "H", *candidates)]
    logits = [x for x, in rows("lg.f32", "f", *candidates)]
    # Keep the prefix fingerprint comparable to the independent coverage audit.
    fingerprint = digest.hexdigest()
    items = [x for x, in rows("cI.u16", "H", *candidates)]
    return ti, tf, kinds, ptr, ids, logits, items, fingerprint


def _amount(value, scale):
    raw = value * scale
    require(math.isfinite(raw) and 0 <= raw < 1024 and
            math.isclose(raw, round(raw), rel_tol=.00051), "Non-integral tensor amount")
    return round(raw)


def _targets(hit, before, tensors, book, core_ids):
    ti, tf, kinds, ptr, ids, logits, items, fingerprint = tensors
    require(all(map(math.isfinite, logits)), "Invalid logits")
    top = max(range(len(kinds)), key=logits.__getitem__)
    alternative = max((j for j, k in enumerate(kinds) if k <= 8 and k != SELL),
                      key=logits.__getitem__, default=None)
    uid, rnd = hit["uid"], hit["round"]
    require(type(uid) is int and uid > 0 and type(rnd) is int and 1 <= rnd <= 14 and
            ti[0][0] == 0 and ti[0][3:5] == (rnd, 1) and kinds[top] == SELL and
            hit["reason"] == "observe" and top == hit["expected"] == hit["applied"] and
            alternative is not None and alternative == hit["alternative"] and
            json.loads(before["act"]) == json.loads(hit["chosen"]) == {"kind": "sell", "uid": uid},
            "Not a greedy first observe sale")
    source, second = ptr[top]
    code = ids[top]
    require(0 < source < len(ti) and second == -1 and ti[source][:2] == (UNIT, code)
            and items[top] == 0 and code in book and core_ids.get(str(code)) == hit["id"],
            "Unbound core sale")
    zone = ti[source][11]
    cards = inventory(before, book)
    owned = [(t[1], t[11]) for t in ti if t[0] == UNIT]
    require(cards.get(uid) == (code, zone) and sorted(cards.values()) == sorted(owned),
            "UID or zone drift")
    base, name, _ = book[code]
    copies, elites = Counter(), Counter()
    for c, _ in owned:
        (elites if book[c][2] else copies)[book[c][0]] += 1
    require(copies[base] + elites[base] == hit["copies"] == 1, "Not the last copy")
    gold, room = _amount(tf[0][1], 20), _amount(tf[0][9], 10)
    resale = _amount(tf[source][8], 6)
    offers, overflow = _amount(tf[0][17], 2), _amount(tf[0][26], 5)
    cap = _amount(tf[0][10], 10)
    deployed = sum(z == 1 for _, z in owned)
    # Summon stacks occupy hand slots but do not produce UNIT or ITEM tokens.
    unseen = 10 - room - sum(t[0] in (UNIT, ITEM) and t[11] == 2 for t in ti)
    require(gold == before["gold"] and room == before["room"] and offers == before["offers"]
            and unseen >= 0
            and overflow == sum(z == 3 for _, z in owned) and cap > 0
            and type(before["overflow"]) is bool and (not overflow or before["overflow"]),
            "Inconsistent pre-sale balance or capacity")

    legal, fields = set(), {}
    for j, kind in enumerate(kinds):
        if kind not in (BUY, FIELD):
            continue
        p, other = ptr[j]
        require(0 < p < len(ti) and other == -1 and ti[p][1] == ids[j], "Wrong target pointer")
        t, f = ti[p], tf[p]
        if kind == BUY:
            require(t[0] == SHOP and t[2] == items[j] and p not in legal and
                    f[5] == 0 and f[3] == f[14] == 1 and f[15] == 0, "Invalid current Buy")
            legal.add(p)
        else:
            require(t[0] == UNIT and t[11] == 2 and not items[j] and p not in fields
                    and deployed < cap, "Invalid current Field")
            fields[p] = j

    field = None
    if source in fields:
        field = dict(index=fields[source], uid=uid, id=code)
        field_reason = None
    else:
        field_reason = ("alreadyFielded" if zone == 1 else "overflowSource" if zone == 3
                        else "deployFull" if deployed >= cap else "noLegalField")

    blocked = "pendingOffer" if offers else "overflow" if before["overflow"] else None
    slots, buy, excluded = set(), [], {}
    for p, t in enumerate(ti):
        if t[0] != SHOP:
            continue
        slot = t[5] - 1
        require(0 <= slot < 8 and slot not in slots, "Ambiguous shop index")
        slots.add(slot)
        c, f = t[1], tf[p]
        if f[15] == 1 or f[5] == 1 or f[1] == 1:
            excluded[str(slot)] = "empty" if f[15] == 1 else "sold" if f[5] == 1 else "item"
            continue
        require(c in book and not t[2] and f[0] == f[14] == 1 and f[1] == f[5] == f[15] == 0,
                "Malformed chess slot")
        target, label, golden = book[c]
        price = _amount(f[2], 5)
        normals, elite = copies[target], bool(elites[target])
        require(f[3] == (price <= gold) and _amount(f[7], 2) == normals and f[8] == elite
                and f[10] in (0, 1) and (not f[10] or (not golden and normals > 0)),
                "Inconsistent shop evidence")
        if not blocked:
            require((p in legal) == (price <= gold and room > 0), "Current Buy set disagrees with shelf")
        reason = blocked
        if not reason:
            if target == base:
                reason = "sameBase"
            elif p in legal:
                reason = "alreadyLegal"
            elif not room and zone != 2:
                reason = "handStillFull"
            elif price > gold + resale:
                reason = "insufficientFunds"
        if reason:
            excluded[str(slot)] = reason
        else:
            buy.append(dict(slot=slot, id=c, name=label, price=price, normals=normals, elite=elite,
                            instant=bool(f[10]), needsCash=price > gold, needsRoom=not room))
    buy.sort(key=lambda s: (-s["instant"], -s["normals"], s["slot"]))
    reasons = set(excluded.values()) - {"sold", "empty", "item"}
    missing = "noNewSlot" if reasons else "noUnsoldChess"
    if len(reasons) == 1:
        missing = next(iter(reasons))
    return dict(seed=hit["seed"], step=hit["step"], expected=top, alternative=alternative,
                uid=uid, round=rnd, code=code, name=name, zone=zone, gold=gold, room=room,
                resale=resale, unseenHand=unseen, field=field, fieldCount=len(fields), fieldReason=field_reason,
                buy=buy, buyReason=None if buy else (blocked or missing), excluded=excluded, digest=fingerprint)


def extract(folder, first=None, *, book=None):
    """Read one observe arm with band_bonus first. Return None if never triggered.

    Optional first is the pre-action marker returned by ark_hold_audit.verify_events.
    Its role is only to cross-check the log. The caller may cache catalog() as book.
    """
    folder = Path(folder)
    plan = read(folder / "plan.json")
    cfg = plan["settings"]
    spec = json.loads(cfg["ARK_HOLD_PLAN"])
    require(plan["args"][2:4] == ["policy", "1"] and cfg["ECON_COOP_BANDS"].split(",")[0] == "band_bonus"
            and cfg["ECON_MODE"] == "mode_multi_abyss" and cfg["ECON_VERSION"] == "act3autochess@V3_1_1"
            and spec["mode"] == "observe", "Expected one observe opening with band_bonus first")
    prefix = _prefix(folder, int(plan["args"][4]))
    if prefix is None:
        require(first is None, "Missing first proposal")
        return None
    hit, before = prefix
    if first is not None:
        require(all(first[k] == hit[k] for k in ("step", "uid", "expected")) and first["rnd"] == hit["round"]
                and all(first.get(k, hit[k]) == hit[k] for k in ("alternative", "id")), "First proposal drift")
    return _targets(hit, before, _inputs(folder, hit["step"]), catalog() if book is None else book, spec["ids"])
