"""Diagnostic training curriculum for the first R13 swap. No population win-rate inference."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_hidden_audit import audit, branch, build, collect, digest, raw, read, require


def options(scores, strength, chosen):
    require(len(scores)==len(strength) and len(scores)>=2 and
            chosen==max(range(len(scores)),key=scores.__getitem__), "Not greedy")
    rest=[i for i in range(len(scores)) if i!=chosen]
    return dict(runner=max(rest,key=scores.__getitem__),
                strength=max(rest,key=lambda i:(strength[i],scores[i])))


def sample(source,root):
    plan=collect.freeze(source,"train")
    audit.match(read(root/"frozen.json"),plan,"Use the training set only")
    engine=build(verify=True)
    losses,wins=[],[]
    for group in plan["groups"]:
        seed=group["seed"]
        folder=root/str(seed)
        audit.match(read(folder/"plan.json"),collect.invocation(engine,folder,plan,group),"Wrong base")
        audit.check_log(folder,1)
        games,result=branch.team(read(folder/"games.json")["games"],seed)
        sw=[r for r in games[0]["real"].get("sw",[]) if r["r"]==13 and r["k"]==0 and r["n"]>=2]
        if not sw or not result["hid"]:
            continue
        rec,=sw
        n=games[0]["n"]
        def vec(file,t):
            data=(folder/file).read_bytes()
            return struct.unpack_from("<"+str(n)+t,data)
        kc=vec("kc.i32","i")
        ct=(folder/"ct.u8").read_bytes()
        offset=0
        for step,rnd in enumerate(vec("round.i16","h")):
            if rnd==13 and ct[offset]==15:
                break
            offset+=kc[step]
        else:
            raise ValueError("Missing first swap")
        count=kc[step]
        require(count==rec["n"] and ct[offset:offset+count]==bytes([15])*count,"Mixed candidates")
        scores=struct.unpack_from("<"+str(count)+"f",(folder/"lg.f32").read_bytes(),offset*4)
        arms=options(scores,rec["ds"],rec["a"])
        (wins if result["hcl"] else losses).append(dict(**group,step=step,round=13,count=count,
                    expected=rec["a"],arms=arms,baseline=result["hcl"]))
    selected=[]
    for loss in losses:
        win=min((g for g in wins if g["cohort"]==loss["cohort"]),
                key=lambda g:(abs(loss["seed"]-g["seed"]),g["seed"]))
        wins.remove(win)
        selected.extend((loss,win))
    require(len({g["seed"] for g in selected})==len(selected),"A reused opening")
    return selected


def one(root,out,engine,sha,case,index,launch):
    import numpy as np
    seed=case["seed"]
    source=root/str(seed)
    spec=read(source/"plan.json")
    mark={k:case[k] for k in ("round","step","count","expected")}
    mark["alternative"]=index
    dst=out/(str(seed)+"-"+str(index))
    spec["args"][:2]=[str(engine),str(dst)]
    spec["settings"].update(SH_PREP_DUMP=str(dst/"boards.jsonl"),ARK_OFFLINE_BRANCH=json.dumps({str(seed):mark}))
    spec["engine"]=sha
    if launch:
        collect.run(dst,spec)
    audit.match(read(dst/"plan.json"),spec,"Wrong branch")
    end=json.loads((dst/"engine.log").read_bytes().splitlines()[-1])
    require(end["games"]==4 and end["errors"]==end["gen"]["errors"]==end["gen"]["fallback"]==0,
            "Invalid branch")
    ev,=raw(dst,b"ARK_BRANCH ")
    for key,i in (("original",mark["expected"]),("appliedChoice",index)):
        action=json.loads(ev.pop(key))
        require(action["kind"]==("swap" if i else "stay"),"Not a roster swap")
    audit.match(ev,dict(mark,seed=seed,band="band_bonus"),"Wrong replacement")
    bands=spec["settings"]["ECON_COOP_BANDS"].split(",")
    before,old=audit.trajectory(source,[seed],bands,np)
    after,new=audit.trajectory(dst,[seed],bands,np,plan=mark)
    audit.confirm_prefix(old[seed][1],new[seed][1],mark)
    audit.check_peers(before,after,before.games,after.games,13)
    games,result=branch.team(after.games,seed)
    def first(s):
        return next(r for r in s[seed][0]["real"]["sw"] if r["r"]==13 and r["k"]==0)
    a,b=first(old),first(new)
    require(b["a"]==index and a["a"]==mark["expected"] and
            all(a[k]==b[k] for k in ("in","out","n","ds","dv","ud")),"Swap mismatch")
    return dict(seed=seed,index=index,arms=[k for k,v in case["arms"].items() if v==index],
                original=case["baseline"],unitIn=b["in"][index],unitOut=b["out"][index],**result)


def run(source,root,out,launch,jobs):
    groups=sample(source,root)
    engine,sha=audit.offline_engine()
    plan=dict(groups=groups,engine=sha,script=digest(Path(__file__)),control=digest(root/"frozen.json"),
              trainingOnly=True,selectedOnOutcome=True,verifiedLive=False,deviceInputs=0)
    if launch:
        out.mkdir(parents=True,exist_ok=False)
        branch.save(out/"frozen.json",plan)
    audit.match(read(out/"frozen.json"),plan,"Different curriculum")
    tasks=[(g,i) for g in groups for i in sorted(set(g["arms"].values()))]
    print(len(groups),"openings",len(tasks),"replays",flush=True)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows=list(pool.map(lambda t:one(root,out,engine,sha,*t,launch),tasks))
    totals={}
    for arm in ("runner","strength"):
        cohort=[x for x in rows if arm in x["arms"]]
        require(len(cohort)==len(groups),"Incomplete cohort")
        totals[arm]=dict(main=sum(x["win"] for x in cohort),entry=sum(x["hid"] for x in cohort),
                recovered=sum(x["hcl"] and not x["original"] for x in cohort),
                lost=sum(x["original"] and not x["hcl"] for x in cohort))
    result=dict(plan=digest(out/"frozen.json"),totals=totals,results=rows)
    if launch:
        branch.save(out/"report.json",result)
    audit.match(read(out/"report.json"),result,"Different results")
    print(totals)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","root","out"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--launch",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=3)
    a=cli.parse_args()
    run(a.source.resolve(),a.root.resolve(),a.out.resolve(),a.launch,a.jobs)
