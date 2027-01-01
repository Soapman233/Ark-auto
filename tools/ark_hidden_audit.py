"""Bind R15 forks to greedy trajectories. Independently replay changed outcomes."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from math import isfinite
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_hidden_collect as collect
from ark_hidden_collect import audit, branch, build, digest, previous, read, require
from ark_hidden_features import extract


def raw(folder, prefix):
    return [json.loads(line[len(prefix):]) for line in (folder/"engine.log").read_bytes().splitlines()
            if line.startswith(prefix)]


def confirm(folder, games, result, pairs, option):
    real = games[0]["real"]
    require(result["hid"] and result["hcl"] is option["victory"],"Hidden outcome mismatch")
    require(all(g["real"]["coop"]["pairs"][-1]==[15,pairs] for g in games),"Pair changed")
    require(abs(real["hc"]-option["share"])<=.000051,"Shared damage mismatch")
    require(abs(real["coop"]["teamLp"]-option["teamLp"])<.00001,"Team LP mismatch")
    if option["victory"]:
        require(abs(real["coop"]["hcSec"]-option["seconds"])<=.00501,"Winner time mismatch")
    for seat,g in enumerate(games):
        require(abs(g["real"]["coop"]["hcDmg"]-option["damage"][seat])<=.00000051,"Seat damage changed")
    answers = []
    for line in (folder/"boards.jsonl").read_bytes().splitlines():
        record = json.loads(line)
        st = record["q"]["st"]
        if st["round"]==15 and st["band"]=="band_bonus":
            answers.append(record["a"]["board"])
    require(answers==[option["board"]],"Selected layout differs from applied board")


def validate(sample,row,result):
    opts = sample["options"]
    require(result["hid"] and sample["seed"]==row["seed"] and sample["chosen"]==row["expected"]
            and len(opts)==row["n"] and 2<=len(opts)<=5,"Wrong decision")
    require(0 in {s for pair in sample["pairs"] for s in pair},"Seat eliminated")
    def roster(o):
        return sorted((p[0],p[4]) for p in o["board"] if p[3]=="chess")
    for index,o in enumerate(opts):
        require(type(o["index"]) is int and o["index"]==index and type(o["victory"]) is bool
                and 0<=o["share"]<=1 and isfinite(o["seconds"]) and o["seconds"]>0
                and len(o["damage"])==4 and all(isfinite(x) and x>=0 for x in o["damage"])
                and isfinite(o["teamLp"]) and 0<=o["teamLp"] and roster(o)==roster(opts[0])
                and len(roster(o))==row["common"]["deployed"],"Bad alternative")
    require(opts[row["expected"]]["victory"] is result["hcl"],"Baseline drift")


def trajectory(folder,spec,changes=None):
    import numpy as np
    seed = int(spec["args"][4])
    bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
    audit.match(read(folder/"plan.json"),spec,"Launch drift")
    run, parts = audit.trajectory(folder,[seed],bands,np,changes=changes)
    games,result = branch.team(run.games,seed)
    return games,result,parts[seed][1]


def opening(root,engine,plan,group):
    seed = group["seed"]
    folder = root/str(seed)
    spec = collect.invocation(engine,folder,plan,group)
    games,result,trace = trajectory(folder,spec)
    skips = (folder/"engine.log").read_bytes().count(b"ARK_HIDDEN_SKIP hand")
    samples = raw(folder,b"ARK_HIDDEN ")
    row = extract(folder)
    require(len(samples)+skips==int(row is not None),"Missing or extra layout fork")
    fallback = previous.layout_fallbacks(folder)
    case = dict(**group,**result,fallback=fallback,skipped=skips)
    if samples:
        sample, = samples
        validate(sample,row,result)
        step = row["step"]
        require(step==len(trace)-1 and trace[step]["round"]==15 and trace[step]["count"]==row["n"]
                and trace[step]["action"]==row["expected"],"Not the last decision")
        options = sample["options"]
        confirm(folder,games,result,sample["pairs"],options[row["expected"]])
        if not fallback:
            case["decision"]=row
            case["outcomes"]=[{k:o[k] for k in ("victory","seconds","share")} for o in options]
    return case


def differential(case):
    return [i for i,o in enumerate(case.get("outcomes",[])) if o["victory"]!=case["hcl"]]


def recheck(root,out,engine,sha,case,index,launch):
    seed = case["seed"]
    row = case["decision"]
    src = root/str(seed)
    spec = read(src/"plan.json")
    original = row["expected"]
    mark = dict(step=row["step"],round=15,count=row["n"],expected=original,alternative=index)
    dst = out/(str(seed)+"-"+str(index))
    spec["args"][:2] = [str(engine),str(dst)]
    spec["engine"]=sha
    spec["settings"].update(SH_PREP_DUMP=str(dst/"boards.jsonl"),ARK_OFFLINE_BRANCH=json.dumps({str(seed):mark}))
    if launch:
        collect.run(dst,spec)
    games,result,_ = trajectory(dst,spec,((row["step"],original,index),))
    event, = raw(dst,b"ARK_BRANCH ")
    for key,k in (("original",original),("appliedChoice",index)):
        audit.match(json.loads(event.pop(key)),dict(kind="layout",idx=k),"Unexpected replacement")
    audit.match(event,dict(mark,band="band_bonus",seed=seed),"Unexpected intervention")
    terminal=json.loads((dst/"engine.log").read_bytes().splitlines()[-1])
    require(terminal["games"]==4 and terminal["errors"]==terminal["gen"]["errors"]==terminal["gen"]["fallback"]==0,
            "Full replay failed")
    # A single final action changes. All four seats' features, choices offered
    # and logits must match the original execution, including later teammates.
    for name in ("ti.i16","tf.f16","ct.u8","cA.u16","cB.u16","cI.u16","cY.u8","cp.i16","cd.f16",
                 "ly.f16","tmu.i16","tmf.f16","tp.f16","round.i16","tn.u8","kc.i32","lg.f32"):
        require(digest(src/name)==digest(dst/name),"Trajectory drift: "+name)
    sample, = raw(src,b"ARK_HIDDEN ")
    confirm(dst,games,result,sample["pairs"],sample["options"][index])
    return dict(seed=seed,action=index,**result)


def verify(source,root,split,out,launch):
    plan=collect.freeze(source,split)
    audit.match(read(root/"frozen.json"),plan,"Wrong plan")
    exe=build(verify=True)
    cases=[]
    for group in plan["groups"]:
        try:
            cases.append(opening(root,exe,plan,group))
        except Exception:
            print("Failed seed",group["seed"],flush=True)
            raise
    reruns=[(case,j) for case in cases for j in differential(case)]
    engine,sha=audit.offline_engine()
    if launch:
        out.mkdir(parents=True,exist_ok=False)
    with ThreadPoolExecutor(max_workers=3) as pool:
        checks=list(pool.map(lambda x:recheck(root,out,engine,sha,*x,launch),reruns))
    print(split,len(cases),len(checks),"full replays",flush=True)
    return cases


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","root","out"):
        cli.add_argument(k,type=Path)
    cli.add_argument("split",choices=collect.SPLITS)
    cli.add_argument("--launch",action="store_true")
    a=cli.parse_args()
    verify(a.source.resolve(),a.root.resolve(),a.split,a.out.resolve(),a.launch)
