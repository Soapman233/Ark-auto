"""Reconstruct a compatible training screen. Benchmark the bounded Rust preview, offline."""
from argparse import ArgumentParser
from collections import Counter
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter_ns

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_scout_policy as policy
from ark_scout_audit import board, observation
from ark_scout_collect import audit, branch, build, collect, digest, read, require
from ark_scout_single import restrict

SOURCE = Path(__file__).with_suffix(".rs")
FIELDS = ("round band lp funds pendingFunds shop stage factions bossId hiddenBossId typeSlots picks boss hidden "
          "pair disabled staticOff banned layers bondCountBonus effects bounties rc capBonus capMin commandMarks "
          "prepsEnded tempDue econAcc econBounty cap bonds command diy").split()


def link(target):
    """Use the already audited isolated simulator. No game or desktop runtime."""
    deps=build(verify=True).parent/"deps"
    args=["rustc","--edition","2021","-L","dependency="+str(deps)]
    for name in ("stronghold_rs","serde_json"):
        lib,=deps.glob("lib"+name+"-*.rlib")
        args.extend(["--extern",name+"="+str(lib)])
    target.mkdir(exist_ok=True,parents=True)
    exe=target/"ark_scout_direct.exe"
    require(not exe.exists(),"Use an empty output folder")
    subprocess.run(args+["-C","codegen-units=1","-C","opt-level=3","-C","lto=fat",
                         "-C","link-arg=/STACK:33554432","--out-dir",str(target),str(SOURCE)],check=True)


def summons(pieces,final):
    """Rebind split stacks by owner/type and the UID in the visible final board.

    Only complete, homogeneous stacks are supported. Never infer an ID
    from the sequence or transfer a token between operators of the same name.
    """
    sources={}
    counts=Counter()
    for p in pieces:
        if p["k"]!="token":
            continue
        key=p["id"],p.get("o")
        copies=p.get("n",1)
        require(type(copies) is int and copies>0 and key[1] in final and final[key[1]][2]=="chess"
                and not p.get("it"),"Unbound summon")
        body={k:v for k,v in p.items() if k not in ("u","n","d")}
        require(sources.setdefault(key,body)==body,"Mixed summon stack")
        counts[key]+=copies
    demand=Counter((p[3],p[4]) for p in final.values() if p[2]=="token")
    require(counts==demand,"Unresolved summons or partial stacks")
    return sources


def seat(frame,own):
    st=frame["q"]["st"]
    require(st["round"]==15 and st["hidden"] is True and st["pair"] is True and st["lp"]>0,
            "Only four active R15 seats")
    final=board(frame["a"]["board"])
    bench=[p for p in st["hand"]+st["temp"] if p]
    pieces=[p for _,p in st["board"]]+bench
    by_uid={p["u"]:p for p in pieces}
    require(len(pieces)==len(by_uid) and
            {p["u"] for _,p in st["board"] if p["k"]=="chess"}==
            {u for u,p in final.items() if p[2]=="chess"},"Changed operators")
    tokens=summons(pieces,final) if own else {}
    placed=[]
    for uid,(pos,direction,kind,key,owner) in final.items():
        if not own and kind=="token":
            continue
        if kind=="token":
            require(uid not in by_uid or (by_uid[uid]["k"],by_uid[uid]["id"],by_uid[uid].get("o"))
                    ==(kind,key,owner),"Changed summon identity")
            p=dict(tokens[(key,owner)],u=uid,n=1)
        else:
            p=by_uid[uid]
        require((p["k"],p["id"],p.get("o"))==(kind,key,owner),"Unknown piece")
        item=dict(p,d=direction)
        if not own:
            item.pop("u")
            if "it" in item:
                item["it"]=[{k:v for k,v in x.items() if k!="u"} for x in item["it"]]
        placed.append([pos,item])
    if not own:
        return dict(lp=st["lp"],level=st["shop"]["level"],band=st["band"],layers=st["layers"],
                    board=placed,diy=st.get("diy",[]))
    require(st["band"]=="band_bonus","Wrong controlled seat")
    out={k:st[k] for k in FIELDS if k in st}
    out.update(seed=0x53434f55,uidSeq=4000000,econLinks=frame["a"]["links"],board=placed,
               counters={k:v for k,v in st["counters"].items() if k!="command:ally"})
    for zone in ("hand","temp"):
        out[zone]=[p if not p or (p["u"] not in final and p["k"]!="token") else None for p in st[zone]]
    return out


def request(home,workers,ms):
    require(type(workers) is int and 1<=workers<=4 and type(ms) is int and 0<=ms<=120000,
            "Unbounded compute")
    frames=[r for r in map(json.loads,(home/"boards.jsonl").read_bytes().splitlines())
            if r["q"]["st"]["round"]==15]
    require(len(frames)==4,"Only complete R15 records")
    data=dict(own=seat(frames[0],True),others=[seat(r,False) for r in frames[1:]],
              workers=workers,budgetMs=ms)
    encoded=json.dumps(data).encode()
    require(encoded.count(b'"seed"')==1 and not any(k in encoded for k in
            (b'"rng"',b'"pool"',b'"stats"',b'"trials"',b'"pairs"',b'"command:ally"')),
            "Unmasked information")
    return data


def measure(exe,env,data):
    env={**collect.clean_env(),**{k:v for k,v in env.items() if k.startswith(("SH_","ECON_"))
         and k not in ("SH_PREP_DUMP","SH_DETAIL","ECON_COOP_BANDS","ECON_SALT","ECON_GEN")}}
    env.update(OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",RAYON_NUM_THREADS="1",CUDA_VISIBLE_DEVICES="")
    encoded=json.dumps(data).encode()
    start=perf_counter_ns()
    cpu=None
    with subprocess.Popen([str(exe)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          cwd=exe.parent,env=env) as proc:
        try:
            out,err=proc.communicate(encoded,timeout=max(.1,data["budgetMs"]/1000))
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return dict(timeout=True,wallUs=(perf_counter_ns()-start)//1000,result=None)
        wall=(perf_counter_ns()-start)//1000
        require(proc.returncode==0,"Preview failed "+err.decode(errors="replace")[-600:])
        if os.name=="nt":
            times=[ctypes.c_ulonglong() for _ in range(4)]
            ok=ctypes.windll.kernel32.GetProcessTimes(ctypes.c_void_p(int(proc._handle)),
                                                      *[ctypes.byref(x) for x in times])
            if ok:
                cpu=(times[2].value+times[3].value)//10
    result=json.loads(out)
    if wall>=data["budgetMs"]*1000 or result["result"] is None:
        return dict(timeout=True,wallUs=wall,cpuUs=cpu,result=None)
    return dict(result,timeout=False,wallUs=wall,cpuUs=cpu)


def confirm(result,reference,model):
    """Match each actually simulated trial. A partial board cannot win the vote."""
    if result["timeout"]:
        require(result["result"] is None,"Late selection")
        return dict(status="expired")
    actual=result["result"]
    rows=[o for o in reference["options"] if o["kind"] in ("keep","single")]
    require(reference["ways"]==6 and reference["life"]==actual["life"]
            and len(actual["trials"])==len(actual["boards"])
            and (len(actual["boards"])==len(rows) or
                 len(rows)==1 and all(t[1] for t in rows[0]["trials"]))
            and actual["boards"][:len(rows)]==[r["board"] for r in rows],"Wrong preview board")
    complete=[]
    mapping=[]
    probes=0
    for j,trial in enumerate(actual["trials"]):
        require(len(trial)==6,"Wrong trial count")
        need=set(range(6))
        if j:
            base=rows[0]["trials"]
            need={k for k,p in enumerate(base) if not p[1]}
            if any(rows[j]["trials"][k][1] for k in need):
                for k,p in enumerate(base):
                    if p[1]:
                        need.add(k)
                        if not rows[j]["trials"][k][1]:
                            break
        require(need=={k for k,x in enumerate(trial) if x is not None},"Wrong probe schedule")
        for k,x in enumerate(trial):
            if x is not None:
                require(j<len(rows) and x==rows[j]["trials"][k],"Preview diverged")
                probes+=1
        if None not in trial:
            complete.append(dict(rows[j],trials=trial))
            mapping.append(j)
    require(mapping and mapping[0]==0,"Missing original")
    forecast=policy.choose(model,dict(ways=6,options=complete))
    index=mapping[forecast["index"]]
    expected=restrict(model,reference)
    require(index==expected["index"] and probes==expected["probes"],"Different pruning or decision")
    return dict(status="verified",index=index,probes=probes,complete=mapping)


def check(root,target,seed,workers,budget,mode):
    exe=target/"ark_scout_direct.exe"
    train=root/"train"
    plan=read(train/"frozen.json")
    g,=[g for g in plan["groups"] if g["seed"]==seed]
    require(plan["split"]=="train" and plan["engine"]==digest(build(verify=True)),"Training only")
    home=train/str(seed)
    data=request(home,workers,budget)
    out=target/f"{seed}-{workers}-{budget}.json"
    if mode=="run":
        result=measure(exe,plan["banks"][g["cohort"]],data)
        branch.save(out,dict(offline=True,deviceInputs=0,source=digest(SOURCE),exe=digest(exe),
                             request=data,response=result))
    receipt=read(out)
    require(receipt["exe"]==digest(exe) and receipt["source"]==digest(SOURCE),"Changed preview engine")
    audit.match(receipt["request"],data,"Changed request")
    result=receipt["response"]
    model=read(root/"model.json")
    require(model["policy"]==digest(Path(policy.__file__)),"Unbound scorer")
    decision=confirm(result,observation(home),model)
    print(json.dumps(dict(seed=seed,workers=workers,budgetMs=budget,wallUs=result["wallUs"],
                          cpuUs=result.get("cpuUs"),**decision)),flush=True)


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("target",type=Path)
    parser.add_argument("mode",choices=("link","run","verify"))
    parser.add_argument("--seed",type=int)
    parser.add_argument("--workers",type=int,choices=range(1,5),default=2)
    parser.add_argument("--budget-ms",type=int,default=60000)
    args=parser.parse_args()
    if args.mode=="link":
        link(args.target.resolve())
    else:
        check(args.root.resolve(),args.target.resolve(),args.seed,args.workers,args.budget_ms,args.mode)
