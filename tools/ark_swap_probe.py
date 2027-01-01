"""Can an unmodified desktop finish expose the same R13 observations as training?"""
from argparse import ArgumentParser
from collections import Counter
from contextlib import contextmanager
import json
from pathlib import Path
import statistics
import struct
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_hidden_collect import clean_env
from ark_hidden_features import _rows
from ark_hidden_swap import audit, branch, digest, read, require
import ark_swap_probe_build as build
import ark_swap_value as value


@contextmanager
def engine(path,cwd):
    proc=subprocess.Popen([str(path),"coop"],cwd=cwd,env=clean_env(),text=True,encoding="utf8",
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    try:
        ready=json.loads(proc.stdout.readline())
        require(ready["ready"] is True and ready["model"]=="econ-v0.4.0" and ready["mode"]=="coop"
                and ready["missing"]==[],"Engine not ready")
        def ask(q):
            print(json.dumps(q,allow_nan=False),file=proc.stdin,flush=True)
            reply=json.loads(proc.stdout.readline())
            require(reply.get("id")==q["id"] and "out" in reply,"Native inference failed")
            return reply["out"]
        yield ask
    finally:
        proc.stdin.close()
        proc.stdout.close()
        proc.wait(timeout=30)
    require(proc.returncode==0,"Diagnostic engine exited unexpectedly")


def request(folder,seed):
    # Read only the question. Retain the simulator's local inventory, shop and
    # pool counts. These are surrogate observations, never real device frames.
    decoder=json.JSONDecoder()
    with (folder/"boards.jsonl").open(encoding="utf8") as src:
        for line in src:
            text=line.lstrip()
            require(text.startswith('{"q":'),"Unexpected prep record")
            q,_=decoder.raw_decode(text,5)
            st=q["st"]
            if st["band"]=="band_bonus" and st["round"]==13:
                require(st["seed"]==seed,"Wrong opening")
                for name in ("hiddenBossId","uidSeq","rng"):
                    st.pop(name,None)
                st["picks"]=[None]*13+[st["picks"][13]]
                return dict(id=seed,st=st,us=q["us"],search=False,trial=False,summons=False)
    raise ValueError("No R13 request")


def visible(result):
    return {k:result[k] for k in ("swaps","board","links","check")}


def pick(logits):
    require(2<=len(logits)<=8,"Wrong candidate count")
    return max(range(len(logits)),key=logits.__getitem__)


def one(folder,seed,sc,observer):
    obs=value.extract(folder)
    if not obs:
        return None
    q=request(folder,seed)
    plain=sc(q)
    j=obs["step"]
    snapshot=dict(u=_rows(folder,"tmu.i16","360h",j,1)[0],f=_rows(folder,"tmf.f16","192e",j,1)[0])
    sample=observer(dict(q,offlineTeam=snapshot))
    audit.match(visible(plain),visible(sample["native"]),"Native response drift")
    record=sample["first"]
    require(record is not None and record["team"] is False and plain["check"]=={"cap":0,"bonds":[]},
            "Bad reconstruction")
    compare=record["counterfactual"]
    cp=record["cp"]
    n=len(cp)
    best,team=pick(record["logits"]),pick(compare["logits"])
    require(plain["sw"][0]["n"]==n and plain["sw"][0]["a"]==best and len(record["ly"])==144*n
            and len(record["options"])==n and record["options"][0]==dict(kind="stay"),
            "Observation drift")
    # Reconcile the exported token pointers and the exact actions. A unit
    # pointer is local to the decision. A UID is local to the actual instance.
    units={}
    st=q["st"]
    for p in st["hand"]:
        if p and p["k"]=="chess":
            units[p["u"]]=p["id"]
    rows=record["ti"]
    require(rows[:1]==[0] and rows[3:6]==[13,1,0] and cp[0]==[-1,-1],"Unexpected header")
    for pos,(h,b) in enumerate(cp[1:],1):
        action=record["options"][pos]
        require(action["kind"]=="swap" and action["in"] in units and min(h,b)>0
                and rows[12*h+11]==2 and rows[12*b+11]==1,"Bad incoming or outgoing pointer")
    k=sum(z[0] for z in _rows(folder,"kc.i32","i",0,j))
    ptr=[list(t) for t in _rows(folder,"cp.i16","2h",k,obs["count"])]
    shape=n==obs["count"] and cp==ptr
    half=struct.pack("<"+"e"*len(record["ly"]),*record["ly"])
    expected=b"".join(struct.pack("<144e",*line) for line in obs["rows"])
    v=_rows(folder,"value.f32","f",j,1)[0][0]
    return dict(seed=seed,n=n,aligned=shape,layerMatch=half==expected,training=obs["expected"],
                desktop=best,withTeam=team,critic=record["value"],teamCritic=compare["value"],trainingCritic=v,
                teamGap=abs(compare["value"]-record["value"]),
                responseSwaps=plain["swaps"],sample=record)


def run(source,folder,kit,probe,out):
    plan=read(folder/"frozen.json")
    import ark_hidden_collect as collect
    audit.match(plan,collect.freeze(source,"train"),"Only the training split may be probed")
    meta=read(probe/"build.json")
    native=kit/"engines/alpha040"
    original=native/"ark_alpha040.exe"
    require(meta["binary"]==digest(probe/"probe.exe") and meta["probe"]==digest(build.PROBE)
            and meta["entry"]==digest(build.SOURCE) and read(native/"assets.json")["ark_alpha040.exe"]==digest(original),
            "Unknown engine")
    out.mkdir(parents=True,exist_ok=False)
    rows=[]
    with engine(original,native) as sc,engine(probe/"probe.exe",native) as observer, \
            (out/"tokens.jsonl").open("x",encoding="utf8") as stream:
        for g in plan["groups"]:
            r=one(folder/str(g["seed"]),g["seed"],sc,observer)
            if r is not None:
                print(json.dumps(r,separators=(",",":"),allow_nan=False),file=stream)
                r.pop("sample")
                rows.append(r)
    matched=[r for r in rows if r["aligned"]]
    report=dict(trainingOnly=True,offline=True,verifiedLive=False,deviceInputs=0,openings=len(plan["groups"]),
                native=digest(original),probe=meta["binary"],script=digest(Path(__file__)),
                captured=len(rows),aligned=len(matched),layerMatch=sum(r["layerMatch"] for r in matched),
                desktopVsTraining=sum(r["desktop"]!=r["training"] for r in matched),
                restoredVsTraining=sum(r["withTeam"]!=r["training"] for r in matched),
                teamChoiceChanges=sum(r["desktop"]!=r["withTeam"] for r in rows),
                medianCriticGap=statistics.median(r["teamGap"] for r in rows),tokens=digest(out/"tokens.jsonl"))
    branch.save(out/"summary.json",report)
    print(report)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","folder","kit","probe","out"):
        cli.add_argument(k,type=Path)
    a=cli.parse_args()
    run(a.source.resolve(),a.folder.resolve(),a.kit.resolve(),a.probe.resolve(),a.out.resolve())
