"""Measure family loss even when other court operators remain. No policy changes or live input."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_guard_data import digest, expansion, point, read, require, shield
from ark_shield import retain


def lost(before,after,book):
    def count(row):
        return Counter(book[k][0] for _,k,_ in row["cards"] if k in book)
    a,b = count(before),count(after)
    return sorted(set(a)-set(b))


def blocked_item(obs,index,book):
    """Counterfactual veto for giving away the last operator in hand or on the board."""
    ti,_,ct,ptr,_,_,items,_ = obs
    if ct[index]!=8 or items[index]!=91:
        return False
    unit,item = ptr[index]
    require(0<unit<len(ti) and 0<item<len(ti) and ti[unit][0]==1 and ti[item][:2]==(4,91),
            "Unbound beacon")
    code = ti[unit][1]
    return code in book and ti[unit][11] in (1,2) and sum(
        x[0]==1 and x[1] in book[code] for x in ti)==1


def review(folder,q):
    book = shield.families()
    s = q["seed"]
    receipts,ops,finish = retain.receipts(folder,s)
    changes = {v["step"] for v in retain.raw(folder,b"ARK_SHIELD ")}
    require(not receipts and changes and q["step"] in ops,"Foreign protection trace")
    picked = (folder/"a.i16").read_bytes()
    flags = []
    for j,(a,b) in ops.items():
        r = a["round"]
        if j<=q["step"] or r>14:
            continue
        op = json.loads(a["act"])
        if op["kind"]=="equip":
            index, = struct.unpack_from("<h",picked,2*j)
            obs = point._inputs(folder,j)
            if blocked_item(obs,index,book):
                code = obs[0][obs[3][index][0]][1]
                require(any(u==op["target"] and k==code for u,k,z in a["cards"]),
                        "Beacon target mismatch")
                require(b["ok"] and b["sold"]==a["sold"] and
                        lost(a,b,book)==[book[code][0]],"Beacon transition mismatch")
                next_step = ops.get(j+1)
                recovered = bool(next_step and next_step[0]["round"]==r and
                    any(k in book[code] for u,k,z in next_step[1]["cards"]))
                flags.append(dict(kind="beacon",seed=s,round=r,step=j,code=code,uid=op["target"],
                                  replacement=j in changes,restoredNext=recovered))
                continue
        for code in lost(a,b,book):
            flags.append(dict(kind=op["kind"],seed=s,round=r,step=j,code=code,replacement=j in changes))
    for r,event in finish.items():
        if not q["round"]<=r<=14:
            continue
        a,b = event["layout"],event["cleanup"]
        for base in lost(a,b,book):
            gone = [(uid,k,z) for uid,k,z in a["cards"] if k in book[base]]
            auto = a["overflow"] and a["room"]==0 and b["sold"]>a["sold"] and b["gold"]>a["gold"]
            flags.append(dict(kind="autoSale" if auto else "cleanup",seed=s,round=r,code=base,
                              step=a["step"],removed=gone,otherCores=any(k in book for _,k,_ in b["cards"])))
    return flags


def summarize(root,mode):
    pairs = read(root/"pairs/frozen.json")
    rows = read(root/"verified.json")["rows"]
    require([r["q"] for r in rows]==pairs["tasks"],"Foreign data")
    flags = []
    cases = Counter()
    for arm in ("safe-refresh","safe-buy"):
        for row in rows:
            q = row["q"]
            if row["protection"][arm]["changed"]:
                cases[arm] += 1
                flags.extend(dict(arm=arm,**flag) for flag in review(root/arm/str(q["seed"]),q))
    report = dict(verified=digest(root/"verified.json"),split=pairs["split"],cases=dict(cases),
                  counts=dict(Counter(r["kind"] for r in flags)),flags=flags,deviceInputs=0,verifiedLive=False)
    expansion.seal(root/"integrity.json",report,mode)
    print(cases,report["counts"])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    summarize(args.root.resolve(),"launch" if args.save else "verify")
