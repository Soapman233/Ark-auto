"""Follow one same-price R10 purchase using native first-seat receipts.

Only a successful Sell for that UID with a matching counter and removal is
an explicit sale. A lost UID at cleanup or a merge is not such a receipt.
Labels are retrospective. Never feed these records to the offer selector.
"""
import json
from math import isfinite
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_buy_retain as retain
import ark_equal_offer as offer
from ark_guard_point import families, labels
from ark_pair_audit import match
from ark_trade_targets import _amount, _inputs, inventory, require


def _purchase(folder, q, side, cores):
    """Bind both slots, without re-ranking alternatives from later behavior."""
    require(side in ("original", "changed"), "Unknown arm")
    keys = ("step", "round", "count", "expected", "alternative")
    require(all(type(q[k]) is int for k in (*keys, "seed", "life", "level", "gold", "price", "room"))
            and 0 <= q["seed"] < 2**32 and q["round"] == offer.ROUND
            and q["expected"] != q["alternative"] and 0 < q["room"] <= 10,
            "Invalid same-price decision")
    step = q["step"]
    inputs = _inputs(folder, step)
    ti, tf, kinds, _, _, scores, _, fp = inputs
    g = tf[0]
    require(fp == q["fingerprint"] and ti[0][3:5] == (q["round"], 1)
            and q["count"] == len(kinds) == len(scores) and all(map(isfinite, scores))
            and max(range(len(kinds)), key=scores.__getitem__) == q["expected"]
            and not any(g[i] for i in (8, 17, 26, 30, 31)), "Wrong observation or prior sale")
    for name, i, scale in (("gold", 1, 20), ("room", 9, 10), ("life", 2, 40), ("level", 3, 6)):
        require(q[name] == _amount(g[i], scale), "Inconsistent " + name)
    for name, index in (("original", q["expected"]), ("changed", q["alternative"])):
        require(0 <= index < len(kinds), "Bad choice index")
        card = offer._offer(index, inputs, q["gold"], offer._catalog())
        require(card and card["price"] == q["price"]
                and all(k in q[name] for k in ("index", "slot", "code", "tier")),
                "Not a same-price operator")
        match({k: q[name][k] for k in card if k in q[name]},
              {k: card[k] for k in card if k in q[name]}, "Unbound offer")
    c = q[side]
    require(q["original"]["slot"] != q["changed"]["slot"]
            and offer._catalog()[q["original"]["code"]]["baseId"]
            != offer._catalog()[q["changed"]["code"]]["baseId"], "Same operator family")
    with (folder / "a.i16").open("rb") as stream:
        stream.seek(2*step)
        require(stream.read(2) == struct.pack("<h", c["index"]), "Wrong chosen index")
    plan = json.loads((folder / "plan.json").read_bytes())
    env = plan["settings"]
    require(plan["args"][2:5] == ["policy", "1", str(q["seed"])]
            and env["ECON_COOP_BANDS"].split(",")[0] == "band_bonus", "Wrong seat or opening")
    mark = {k: q[k] for k in keys}
    match(json.loads(env["ARK_GUARD_FIELD"]),
          dict(seed=q["seed"], step=step, round=q["round"], code=c["code"], tier=c["tier"],
               slot=c["slot"], families=cores, deploy=False), "Unexpected deployment plan")
    match(json.loads(env["ARK_OFFLINE_BRANCH"]), {} if side == "original" else {str(q["seed"]): mark},
          "Wrong branch plan")
    events = retain.raw(folder, b"ARK_BRANCH ")
    require(len(events) == int(side == "changed"), "Unexpected branch")
    if events:
        event = events[0]
        match({k: event[k] for k in (*keys, "seed", "band")},
              dict(mark, seed=q["seed"], band="band_bonus"), "Wrong intervention")
        for field, name in (("original", "original"), ("appliedChoice", "changed")):
            match(json.loads(event[field]), dict(kind="buy", idx=q[name]["slot"]), "Wrong slot")
    return sorted((t[1], t[11]) for t in ti if t[0] == 1)


def _tail(folder, actions, rnd):
    """sr.dec_n counts swap choices (15) before cleanup and a possible layout (14) after it."""
    rounds = [r for r, in struct.iter_unpack("<h", (folder/"round.i16").read_bytes())]
    counts = [n for n, in struct.iter_unpack("<i", (folder/"kc.i32").read_bytes())]
    choices = [i for i, in struct.iter_unpack("<h", (folder/"a.i16").read_bytes())]
    kinds = (folder/"ct.u8").read_bytes()
    require(len(rounds) == len(counts) == len(choices) and sum(counts) == len(kinds)
            and all(0 <= i < n for i,n in zip(choices, counts)), "Broken action stream")
    indices = [j for j, (a, _) in actions.items() if a["round"] == rnd]
    require(indices and all(0 <= i < len(rounds) and rounds[i] == rnd for i in indices),
            "Wrong economic interval")
    first = indices[-1]+1
    pos = sum(counts[:first])
    i = first
    while i < len(rounds) and rounds[i] == rnd:
        types = set(kinds[pos:pos+counts[i]])
        if types == {14}:
            i += 1
            require(i == len(rounds) or rounds[i] != rnd, "Extra post-layout decision")
            return i-1, i
        require(types == {15}, "Missing action before layout")
        pos += counts[i]
        i += 1
    return i, i


def _cards(row, book):
    # temp[0:5] holds equipment. The overflow queue can also contain non-chess
    # pieces, which are deliberately absent from ARK_SEAT.cards.
    cards = inventory(row, book)
    require(type(row["overflow"]) is bool and
            (row["overflow"] or all(zone != 3 for _, zone in cards.values())),
            "Unreported temporary operator")
    return cards


def _ledger(q, side, actions, finish, book, cores, owned, tail):
    step, rnd, c = q["step"], q["round"], q[side]
    code = c["code"]
    family = book[code]
    indices = [j for j, (a, _) in actions.items() if a["round"] == rnd]
    require(step in indices and indices == list(range(indices[0], indices[-1]+1)),
            "Incomplete preparation ledger")
    ops = [(json.loads(actions[j][0]["act"]), actions[j][1]["ok"]) for j in indices]
    retain.termination([(op["kind"], ok) for op, ok in ops])
    before, after = actions[step]
    match(json.loads(before["act"]), dict(kind="buy", idx=c["slot"]), "Wrong purchase")
    require(after["ok"] is True and before["gold"] == q["gold"]
            and type(before["room"]) is type(after["room"]) is int
            and before["room"] == q["room"] and after["room"] == q["room"]-1
            and after["gold"] == q["gold"]-q["price"] and before["sold"] == after["sold"]
            and before["offers"] == 0 and before["overflow"] is False,
            "Unverified debit or simultaneous sale")
    old, new = (_cards(v, book) for v in (before, after))
    require(sorted(old.values()) == owned, "Tensor and receipt inventory differ")
    uid = retain.acquired(old, new, family, code, False)
    require(new[uid] == (code, 2), "Purchase did not enter hand")
    old_ids = sorted(u for u, (k, _) in old.items() if k in family)
    sold_step, missing, fielded = None, None, False
    core_sales = []
    previous = None
    for j, (op, ok) in zip(indices, ops, strict=True):
        a, b = actions[j]
        require(all(type(p["sold"]) is int and p["sold"] >= 0 for p in (a, b))
                and a["sold"] <= b["sold"], "Invalid sale counter")
        if previous is not None:
            require(all(a[k] == previous[k] for k in ("cards", "sold", "room", "gold")),
                    "Missing inventory transition")
        previous = b
        if j < step:
            require(op["kind"] != "sell" and a["sold"] == b["sold"], "Prior sale this round")
            continue
        prior, now = _cards(a, book), _cards(b, book)
        if ok and op["kind"] == "sell":
            u = op["uid"]
            require(type(u) is int and u in prior and u not in now and b["sold"] == a["sold"]+1,
                    "Unconfirmed UID sale")
            if u == uid:
                sold_step = j
            k, zone = prior[u]
            if book[k] in cores and sum(x in book[k] for x, _ in prior.values()) == 1:
                core_sales.append(dict(step=j, uid=u, code=k, zone=zone))
        if uid not in now and missing is None:
            missing = dict(point="action", step=j, kind=op["kind"])
        if uid in now:
            require(missing is None, "Purchased UID reappeared")
            fielded |= now[uid][1] == 1
    stages = finish[rnd]
    require([*stages] == ["layout", "cleanup", "end"], "Missing finish stage")
    layout, end = tail
    require(layout > indices[-1] and end in (layout, layout+1), "Invalid layout interval")
    for point, row in stages.items():
        require(type(row["sold"]) is int and row["sold"] >= previous["sold"]
                and row["step"] == (end if point == "end" else layout), "Invalid finish receipt")
        previous = row
        now = _cards(row, book)
        if uid not in now and missing is None:
            missing = dict(point=point, step=row["step"])
        if uid in now:
            require(missing is None, "Purchased UID reappeared")
            fielded |= now[uid][1] == 1
    end_code, zone = now.get(uid, (None, None))
    return dict(uid=uid, code=code, slot=c["slot"], price=q["price"], oldUids=old_ids,
                sold=sold_step is not None, soldStep=sold_step, missing=missing,
                kept=end_code in family, final=end_code in family and zone == 1,
                fielded=fielded, endCode=end_code, endZone=zone, lastCoreSales=core_sales)


def follow(folder, q, side):
    """Audit the purchase and its own preparation round, not later combat."""
    folder = Path(folder)
    cores = families()
    owned = _purchase(folder, q, side, cores)
    holds, actions, finish = retain.receipts(folder, q["seed"])
    require(not holds and not retain.raw(folder, b"ARK_DEPLOY ") and not retain.raw(folder, b"ARK_SHIELD "),
            "Unexpected additional intervention")
    rnd = q["round"]
    costs = [v for v in retain.raw(folder, b"ARK_COST ") if v["round"] == rnd]
    require(all(v["seed"] == q["seed"] for v in costs)
            and [v["step"] for v in costs] == [i for i,(a,_) in actions.items() if a["round"] == rnd]
            and rnd in finish, "Missing round receipts")
    return _ledger(q, side, actions, finish, labels.catalog()[2], cores, owned, _tail(folder, actions, rnd))
