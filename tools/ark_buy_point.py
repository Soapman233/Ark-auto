"""Find the first R12 refresh with a legal court buy and End, without reading outcomes."""
import hashlib
import json
from math import isfinite
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_final_board import _vocabulary
from ark_trade_targets import _inputs, _amount
from ark_hidden_audit import audit, branch, build, collect, digest, read, require

ROUND = 12
END, BUY, REFRESH = 0, 1, 3


def catalog():
    vocab, names = _vocabulary()
    return {i:names[key] for i,key in enumerate(vocab,1) if key in names}


def choose(types, codes, scores, book):
    require(len(types) == len(codes) == len(scores) > 0 and all(map(isfinite,scores)), "Bad candidates")
    if not {END, BUY, REFRESH}.issubset(types):
        return None
    original = max(range(len(types)), key=scores.__getitem__)
    if types[original] != REFRESH:
        return None
    cores = [i for i,k in enumerate(types) if k == BUY and codes[i] in book]
    if not cores:
        return None
    require(types.count(END) == types.count(REFRESH) == 1, "Ambiguous refresh or End")
    return original, max(cores,key=scores.__getitem__), types.index(END)


def describe(folder, step, book):
    ti, tf, types, ptr, ids, scores, items, fingerprint = _inputs(folder,step)
    require(ti[0][0] == 0 and ti[0][3:5] == (ROUND,1), "Not R12 preparation")
    expected, buy, end = choose(types,ids,scores,book)
    code = ids[buy]
    p, other = ptr[buy]
    require(0 < p < len(ti) and other == -1 and not items[buy] and ti[p][:3] == (2,code,0),
            "Buy pointer mismatch")
    slot = ti[p][5]-1
    require(0 <= slot < 8 and sum(t[0] == 2 and t[5] == slot+1 for t in ti) == 1,
            "Ambiguous shop index")
    f = tf[p]
    gold, price, room = _amount(tf[0][1],20), _amount(f[2],5), _amount(tf[0][9],10)
    require(f[0] == f[3] == f[14] == 1 and f[1] == f[5] == f[15] == 0 and price <= gold and 0 < room <= 10,
            "No affordable free-hand purchase")
    held = [book[t[1]] for t in ti if t[0] == 1 and t[1] in book]
    return dict(step=step,round=ROUND,count=len(types),expected=expected,alternative=buy,end=end,
                code=code,name=book[code],slot=slot,owned=held.count(book[code]),distinct=len(set(held)),
                gold=gold,price=price,room=room,fingerprint=fingerprint)


def point(folder, book):
    """The first trajectory belongs to seat zero. Stop before reading any other seat."""
    ct = (folder/"ct.u8").read_bytes()
    k, last = 0, -1
    with (folder/"lg.f32").open("rb") as lg, (folder/"cA.u16").open("rb") as ids:
        rounds = struct.iter_unpack("<h",(folder/"round.i16").read_bytes())
        sizes = struct.iter_unpack("<i",(folder/"kc.i32").read_bytes())
        for step, ((r,), (n,)) in enumerate(zip(rounds,sizes,strict=True)):
            if r < last or r > ROUND:
                return None
            last = r
            require(0 < n <= 65535 and k+n <= len(ct),"Invalid action span")
            kinds = ct[k:k+n]
            if r == ROUND and {END,BUY,REFRESH}.issubset(kinds):
                lg.seek(4*k)
                ids.seek(2*k)
                codes = struct.unpack(f"<{n}H",ids.read(2*n))
                logits = struct.unpack(f"<{n}f",lg.read(4*n))
                if choose(kinds,codes,logits,book):
                    return describe(folder,step,book)
            k += n
    raise ValueError("Missing seat boundary")


def mark(row, arm):
    require(arm in ("buy","end"), "Unknown arm")
    m = {key:row[key] for key in ("step","round","count","expected")}
    m["alternative"] = row["alternative" if arm == "buy" else "end"]
    require(m["round"] == ROUND and 0 <= m["expected"] < m["count"] and
            0 <= m["alternative"] < m["count"] and m["expected"] != m["alternative"],"Bad arm")
    return m


def key(rows):
    tasks = [dict(seed=q["seed"], **mark(q,"buy")) for q in rows]
    return hashlib.sha256(json.dumps(tasks,separators=(",",":")).encode()).hexdigest()


def schedule(source, root, split):
    plan = collect.freeze(source,split)
    audit.match(read(root/"frozen.json"),plan,"Changed split")
    engine = build(verify=True)
    book = catalog()
    tasks = []
    for group in plan["groups"]:
        folder = root/str(group["seed"])
        audit.match(read(folder/"plan.json"),collect.invocation(engine,folder,plan,group),"Wrong baseline")
        row = point(folder,book)
        if row:
            tasks.append(dict(**group,**row))
    return tasks
