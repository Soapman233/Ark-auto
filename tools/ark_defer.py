"""Training arm only. Defer the greedy resale exactly one decision after deployment."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from math import isfinite
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_defer_build as builder
from ark_guard_check import run, retain, verify_move
from ark_guard_run import audit, labels, point, read, require, expansion, digest

FROZEN = "86bf49db0ad97f4f082ceffc24c8b16b97b8cd43e6eefa9cbfb92af21149032e"


def alternative(data,code,rnd):
    ti,_,kinds,ptr,ids,lg,_,_ = data
    n = len(kinds)
    require(n==len(lg)==len(ids)==len(ptr) and all(map(isfinite,lg)) and kinds.count(0)==1
            and ti[0][3:5]==(rnd,1),"Unexpected decision")
    a = max(range(n),key=lg.__getitem__)
    p,other = ptr[a]
    require(kinds[a]==2 and ids[a]==code and 0<p<len(ti) and other==-1
            and ti[p][:2]==(1,code) and ti[p][11]==1 and sum(t[:2]==(1,code) for t in ti)==1,
            "Sale must refer to the newly fielded unit")
    b = max((i for i,k in enumerate(kinds) if 0<=k<=8 and k!=2),key=lg.__getitem__)
    return dict(expected=a,alternative=b,count=n,kind=retain.KINDS[kinds[b]])


def same_sale(row,uid,code,rnd):
    before,after = row
    if before["round"]!=rnd or json.loads(before["act"])!=dict(kind="sell",uid=uid):
        return False
    require(before["act"]==after["act"] and after["round"]==rnd and after["ok"]
            and [uid,code,1] in before["cards"] and not any(u==uid for u,_,_ in after["cards"])
            and after["sold"]==before["sold"]+1,"Unconfirmed immediate sale")
    return True


def candidate(folder,q,c):
    moves = retain.raw(folder,b"ARK_DEPLOY ")
    if not moves:
        return "noDeployment",None
    final = moves[-1]
    require(1<=len(moves)<=2 and final["step"]==q["step"]+len(moves)
            and final["seed"]==q["seed"] and final["round"]==q["round"]
            and final["code"]==c["code"],"Deployment sequence mismatch")
    uid = json.loads(final["appliedChoice"])["uid"]
    j = final["step"]+1
    _,actions,_ = retain.receipts(folder,q["seed"])
    verify_move(*actions[j-1],"field",c["code"],uid)
    require(actions[j-1][0]["act"]==final["appliedChoice"] and actions[j-1][0]["round"]==q["round"],
            "Unverified deployment")
    if j not in actions or actions[j][0]["round"]!=q["round"]:
        return "noNextEconomicStep",None
    if not same_sale(actions[j],uid,c["code"],q["round"]):
        return "other:"+json.loads(actions[j][0]["act"])["kind"],None
    mark = alternative(point._inputs(folder,j),c["code"],q["round"])
    return "sold",dict(seed=q["seed"],step=j,round=q["round"],uid=uid,code=c["code"],**mark)


def select(root):
    file = root/"pairs/frozen.json"
    require(digest(file)==FROZEN,"Only assessment 133 training pairs")
    frozen = read(file)
    tasks = frozen["tasks"]
    require(frozen["split"]=="train" and not frozen["independent"] and not frozen["deviceInputs"]
            and len(tasks)==len({q["seed"] for q in tasks})==147
            and all(133910000<=q["seed"]<133910300 for q in tasks),"Unexpected training split")
    audit.match(read(root/"pairs/complete.json"),dict(plan=FROZEN,count=294),"Incomplete pairs")
    original = run.engine.build(verify=True)
    require(digest(original)==frozen["engine"],"Changed field engine")
    status = Counter()
    selected = []
    for q in tasks:
        c, = q["choices"]
        src = run.path(root/"field",q,c)
        home = root/"train"/str(q["seed"])
        run.one(home,src,original,frozen["engine"],q,True,"verify")
        outcome,mark = candidate(src,q,c)
        status[outcome]+=1
        if mark:
            selected.append(dict(q=q,mark=mark))
    return dict(plan=FROZEN,trainingOnly=True,counts=dict(status),selected=selected)


def trial(root,mode,jobs,*,select_only=False):
    require(jobs in (1,2),"Limited trial concurrency")
    dst = root/"defer"
    data = select(root)
    print(data["counts"],flush=True)
    if select_only:
        return data
    exe = builder.build(verify=True)
    sha = digest(exe)
    data.update(engine=sha,selector=digest(Path(__file__)))
    if mode!="verify":
        dst.mkdir(exist_ok=True)
    expansion.seal(dst/"frozen.json",data,mode)
    def play(row):
        q,mark = row["q"],row["mark"]
        path = dst/"cases"/str(q["seed"])
        run.one(root/"train"/str(q["seed"]),path,exe,sha,q,True,mode)
        e, = retain.raw(path,b"ARK_DEFER ")
        audit.match({k:e[k] for k in mark if k!="kind"}, {k:v for k,v in mark.items() if k!="kind"},
                    "Unexpected intervention")
        require(json.loads(e["appliedChoice"])["kind"]==mark["kind"],"Wrong replacement")
        return q["seed"]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i,s in enumerate(pool.map(play,data["selected"]),1):
            print("Checked",i,s,flush=True)
    return data


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("--resume",action="store_true")
    cli.add_argument("--select-only",action="store_true")
    cli.add_argument("--jobs",type=int,choices=(1,2),default=2)
    args = cli.parse_args()
    trial(args.root.resolve(),"resume" if args.resume else "verify",args.jobs,select_only=args.select_only)
