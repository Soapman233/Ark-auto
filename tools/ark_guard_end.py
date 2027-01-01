"""Measure the warning available before End. Never assume a legal substitute is safe."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_guard_integrity import digest, expansion, lost, read, require, retain, shield


def classify(before,book):
    """Use only the pre-End snapshot. Layout may move any singleton to the bench."""
    require(before["point"]=="before" and before["ok"] is True and
            json.loads(before["act"])==dict(kind="end") and type(before["room"]) is int
            and 0<=before["room"]<=10 and type(before["overflow"]) is bool,"Incomplete End")
    cards = before["cards"]
    require(len({u for u,k,z in cards})==len(cards) and all(
            type(u) is int and u>0 and type(k) is int and k>0 and type(z) is int and z in (1,2,3)
            for u,k,z in cards),"Unverified inventory")
    temporary = sum(z==3 for u,k,z in cards)
    require(not temporary or before["overflow"],"Conflicting overflow state")
    copies = Counter(book[k][0] for u,k,z in cards if k in book)
    return [dict(uid=u,code=k,base=book[k][0],zone=z) for u,k,z in cards if
            temporary>before["room"] and z in (1,2) and k in book and copies[book[k][0]]==1]


def report(root,mode):
    archive = read(root/"verified.json")
    counts = Counter()
    events = []
    book = shield.families()
    for row in archive["rows"]:
        q = row["q"]
        s = q["seed"]
        for arm in ("safe-refresh","safe-buy"):
            if not row["protection"][arm]["changed"]:
                continue
            folder = root/arm/str(s)
            _,ops,finish = retain.receipts(folder,s)
            changes = {r["step"]:r for r in retain.raw(folder,b"ARK_SHIELD ")}
            for rnd,state in finish.items():
                if not q["round"]<=rnd<=14:
                    continue
                counts["rounds"] += 1
                cost = lost(state["layout"],state["cleanup"],book)
                j = max(i for i,(a,b) in ops.items() if a["round"]==rnd)
                a,b = ops[j]
                if json.loads(a["act"])["kind"]!="end":
                    counts["noEnd"] += 1
                    counts["missed"] += int(bool(cost))
                    continue
                require(b["ok"] and a["cards"]==b["cards"],"Ambiguous End")
                risk = classify(a,book)
                flags = {r["base"] for r in risk}
                counts["warnings"] += int(bool(flags))
                counts["lossRounds"] += int(bool(cost))
                counts["matched"] += int(bool(flags.intersection(cost)))
                counts["missed"] += int(bool(set(cost)-flags))
                if flags or cost:
                    choice = changes.get(j)
                    same = bool(choice and any(choice["uid"]==r["uid"] and r["base"] in cost for r in risk))
                    counts["blockedThenLost"] += int(same)
                    events.append(dict(seed=s,arm=arm,round=rnd,step=j,risk=risk,lost=cost,
                                       replaced=bool(choice),sameTarget=same))
    out = dict(dataset=digest(root/"verified.json"),split=archive["split"],counts=dict(counts),
               rows=events,verifiedLive=False,deviceInputs=0)
    expansion.seal(root/"end-review.json",out,mode)
    print(dict(counts))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    report(args.root.resolve(),"launch" if args.save else "verify")
