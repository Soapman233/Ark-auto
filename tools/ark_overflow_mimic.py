"""Diagnostic only. Separate immediate merges from capacity-dependent mimic uses."""
from argparse import ArgumentParser
from functools import lru_cache
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_buy_follow as book
import ark_overflow_trial as trial
from ark_overflow_trial import digest, expansion, read, require, retain, _inputs, _amount

TRIAL = "ca564514238cc7e53dbc0b3fd723f5efd298666d44efccf96fe3313f74162077"


@lru_cache(maxsize=1)
def families():
    vocab = book._vocabulary()[0]
    ids = {k:i for i,k in enumerate(vocab,1)}
    data = read(book.CHESS)
    return {i:(ids[data[k]["baseId"]],ids[data[k]["goldenId"]]) for k,i in ids.items()}


def classify(room,temp,held,copies):
    require(all(type(x) is int and x>=0 for x in (room,temp,copies)) and room<=10,
            "Unknown inventory")
    if copies>=2:
        return "pair"
    if held==[2] and room<temp+1:
        return "check-space"
    return "other"


def decision(inputs,chosen,family):
    ti,tf,kinds,ptr,_,_,items,_ = inputs
    p,q = ptr[chosen]
    require(kinds[chosen]==8 and items[chosen]==92 and 0<p<len(ti) and 0<q<len(ti)
            and ti[p][0]==1 and ti[q][:2]==(4,92),"Unbound mimic")
    normal,elite = families()[ti[p][1]]
    units = [(t[1],t[11]) for t in ti if t[0]==1]
    copies = sum(c==normal for c,_ in units)
    held = [zone for c,zone in units if c in family]
    room,temp = _amount(tf[0][9],10),_amount(tf[0][26],5)
    require(temp==sum(z==3 for c,z in units),"Unknown temporary capacity")
    category = classify(room,temp,held,copies)
    return dict(category=category,room=room,temp=temp,copies=copies,normal=normal,elite=elite)


def inspect(folder,task):
    _,steps,_ = retain.receipts(folder,task["seed"])
    selected = (folder/"a.i16").read_bytes()
    ids = (folder/"cI.u16").read_bytes()
    from itertools import accumulate
    base = list(accumulate((k for k, in struct.iter_unpack("<i",(folder/"kc.i32").read_bytes())),initial=0))
    rows = []
    for j,(a,b) in steps.items():
        if j<=task["first"]["step"] or a["round"]>14:
            continue
        pick, = struct.unpack_from("<h",selected,j*2)
        if struct.unpack_from("<H",ids,2*(base[j]+pick))[0]!=92:
            continue
        inputs = _inputs(folder,j)
        if inputs[2][pick]!=8:
            continue
        d = decision(inputs,pick,task["family"])
        def counts(row):
            return tuple(sum(c[1]==d[k] for c in row["cards"]) for k in ("normal","elite"))
        n,e = counts(a)
        require(a["room"]==d["room"] and n==d["copies"] and b["ok"],"Unconfirmed use")
        rows.append(dict(**d,step=j,round=a["round"],seed=task["seed"],
                         gainedElite=counts(b)==(n-2,e+1),
                         tempIncreased=sum(z==3 for _,_,z in b["cards"])>d["temp"]))
    return rows


def run(batch,save):
    p = batch/"overflow"
    require(digest(p/"report.json")==TRIAL,"Expected the original item experiment")
    rows = read(p/"frozen.json")["rows"]
    results = read(p/"report.json")["results"]
    summary = {}
    for name in trial.TRAINING:
        uses,losses = [],[]
        for r,m in zip(rows,results,strict=True):
            if r["group"]!=name:
                continue
            s = r["task"]["seed"]
            require(s==m["seed"] and name==m["group"],"Mismatched cases")
            src = trial.destination(p,r) if r["change"] else batch/name/str(s)
            uses.extend(inspect(src,r["task"]))
            losses.extend((s,k) for k in m["trial"]["losses"])
        warnings = {(u["seed"],u["round"]) for u in uses if u["category"]=="check-space"}
        stats = {}
        for k in ("pair","check-space","other"):
            hits = [u for u in uses if u["category"]==k]
            stats[k] = dict(n=len(hits),elite=sum(u["gainedElite"] for u in hits),
                            overflow=sum(u["tempIncreased"] for u in hits))
        summary[name] = dict(cases=stats,alertRounds=len(warnings),lost=len(losses),
                             hits=len(warnings.intersection(losses)),uses=uses)
        print(name,stats,len(warnings),len(losses),len(warnings.intersection(losses)))
    report = dict(trainingOnly=True,modifiedActions=0,deviceInputs=0,summary=summary,
                  source=TRIAL,script=digest(Path(__file__)))
    expansion.seal(p/"mimic.json",report,"launch" if save else "verify")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("batch",type=Path)
    cli.add_argument("--save",action="store_true")
    a = cli.parse_args()
    run(a.batch.resolve(),a.save)
