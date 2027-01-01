"""Reconsider item use before it can force cleanup of a protected core. Training only."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_buy_retain as retain
import ark_overflow_build as build
from ark_early_point import audit, branch, collect, digest, expansion, read, require, _inputs, _amount

GRANTS = {17:1,18:2,25:1,26:2}
TRAINING = {
    "retain-early":("f48c9c486bd1a3512f0e1604c482d6db71acd227dd72c5b21d08580d870830a6",
                    "b4b6d5fbfcae49977f0f812f3edb075f1a87470257672ca9df15a05fabd63df6","results"),
    "retain/replay":("59d928c98362da542d8b96645c418345c9b17a8c07c004d6a2a821c39d1378b7",
                     "ad8df351b74d4fbdd003e1c380a6ecb5182756ee08bf7482441cb1269320b10c","cases"),
}


def capacity(room,temp,held,kind,item):
    require(type(room) is type(temp) is int and 0<=room<=10 and 0<=temp,
            "Unknown unit capacity")
    return (kind==8 and item in GRANTS and held==[2] and room<temp+GRANTS[item])


def warning(inputs,family,j):
    ti,tf,kinds,ptr,_,_,items,_ = inputs
    item = items[j]
    room,temp = _amount(tf[0][9],10),_amount(tf[0][26],5)
    cards = [(u[1],u[11]) for u in ti if u[0]==1]
    held = [(c,z) for c,z in cards if c in family]
    require(sum(z==3 for c,z in cards)==temp,"Unverified temporary units")
    if not capacity(room,temp,[z for c,z in held],kinds[j],item):
        return None
    unit,token = ptr[j]
    require(0<unit<len(ti) and 0<token<len(ti) and ti[unit][0]==1 and ti[token][:2]==(4,item),
            "Unbound item")
    return dict(room=room,temp=temp,code=held[0][0],item=item,grant=GRANTS[item])


def alternate(inputs,family):
    _,_,kinds,_,_,scores,_,_ = inputs
    require(len(kinds)==len(scores) and kinds.count(0)==1,"No unique End")
    return max((i for i,k in enumerate(kinds) if 0<=k<=8 and k!=2 and
                not warning(inputs,family,i)),key=scores.__getitem__)


def first(folder,task):
    from itertools import accumulate
    # The initial fork list examines only the treated player's observations and choices,
    # never team outcomes, subsequent cleanup or the identity of a future loss.
    off = list(accumulate((n for n, in struct.iter_unpack("<i",(folder/"kc.i32").read_bytes())),initial=0))
    steps = (folder/"a.i16").read_bytes()
    rounds = (folder/"round.i16").read_bytes()
    kinds = (folder/"ct.u8").read_bytes()
    items = (folder/"cI.u16").read_bytes()
    prev = task["first"]["round"]
    for i in range(task["first"]["step"]+1,len(off)-1):
        rnd, = struct.unpack_from("<h",rounds,2*i)
        if rnd<prev or rnd>14:
            break
        prev = rnd
        selected, = struct.unpack_from("<h",steps,2*i)
        j = off[i]+selected
        require(off[i]<=j<off[i+1],"Illegal pre-fork action")
        if kinds[j]!=8 or struct.unpack_from("<H",items,2*j)[0] not in GRANTS:
            continue
        inputs = _inputs(folder,i)
        risk = warning(inputs,task["family"],selected)
        if risk:
            return dict(round=rnd,step=i,count=len(inputs[2]),expected=selected,
                        alternative=alternate(inputs,task["family"]),risk=risk)
    return None


def schedule(batch):
    rows = []
    for key,(stamp,report,_) in TRAINING.items():
        home = batch/key
        require(digest(home/"frozen.json")==stamp and digest(home/"report.json")==report,
                "Wrong training branch")
        for t in read(home/"frozen.json")["tasks"]:
            retain.validate(t)
            src = home/str(t["seed"])
            rows.append(dict(group=key,task=t,change=first(src,t)))
    # Some R12 openings also qualify earlier. Pair and report each experiment separately.
    return rows


def destination(out,r):
    return out/("early" if r["group"]=="retain-early" else "late")/str(r["task"]["seed"])


def invocation(src,dst,exe,sha,task):
    settings = read(src/"plan.json")
    require(json.loads(settings["settings"]["ARK_BUY_RETAIN"])==task
            and settings["settings"]["SH_NO_AUTOSELL"]=="1","Wrong baseline plan")
    settings["args"][:2] = [str(exe),str(dst)]
    settings["settings"]["SH_PREP_DUMP"] = str(dst/"boards.jsonl")
    settings["engine"] = sha
    return settings


def run(batch,mode,jobs):
    rows = schedule(batch)
    out = batch/"overflow"
    exe = build.build(verify=True)
    plan = dict(rows=rows,script=digest(Path(__file__)),engine=digest(exe),
                trainingOnly=True,verifiedLive=False,deviceInputs=0)
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    expansion.seal(out/"frozen.json",plan,mode)
    todo = [r for r in rows if r["change"] is not None]
    print("Interrupted openings",len(todo),"of",len(rows),flush=True)
    def one(r):
        t = r["task"]
        src = batch/r["group"]/str(t["seed"])
        dst = destination(out,r)
        spec = invocation(src,dst,exe,plan["engine"],t)
        if mode=="launch" or mode=="resume" and not dst.exists():
            collect.run(dst,spec)
        audit.match(read(dst/"plan.json"),spec,"Altered trial")
        audit.check_log(dst,1)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n,_ in enumerate(pool.map(one,todo),1):
            if n%10==0 or n==len(todo):
                print("Checked",n,flush=True)
    return rows


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("batch",type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,5),default=3)
    args = cli.parse_args()
    run(args.batch.resolve(),"launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
