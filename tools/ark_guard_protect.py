"""Apply the same dynamic protection after the original refresh or the same purchase."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_shield as shield
import ark_shield_build as engine
from ark_guard_run import audit, collect, digest, expansion, labels, path, read, require


def folders(batch,root,split,q,buy):
    home = batch/split/str(q["seed"])
    c = q["choices"][0] if buy else None
    return home,path(root/"pairs",q,c) if buy else home,c


def run(batch,split,root,buy,mode,jobs):
    frozen = root/"pairs/frozen.json"
    plan = read(frozen)
    require(plan["split"]==split and plan["control"]==digest(batch/split/"frozen.json"),
            "Changed guard split")
    if buy:
        require(read(root/"pairs/complete.json")==dict(plan=digest(frozen),count=2*len(plan["tasks"])),
                "Missing purchase receipts")
    exe = engine.build(verify=True)
    sha = digest(exe)
    out = root/("safe-buy" if buy else "safe-refresh")
    changes = []
    for q in plan["tasks"]:
        home,src,c = folders(batch,root,split,q,buy)
        audit.check_log(src,1,labels.point.receipt(q,c) if c else None)
        mark = shield.first(src,q,c)
        if mark:
            changes.append(dict(seed=q["seed"],mark=mark))
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    schedule = dict(source=digest(frozen),engine=sha,buy=buy,changes=changes,verifiedLive=False,deviceInputs=0)
    expansion.seal(out/"frozen.json",schedule,mode)
    print("Changed",len(changes),flush=True)
    todo = {q["seed"]:q for q in plan["tasks"]}
    def play(record):
        seed = record["seed"]
        q = todo[seed]
        home,_,c = folders(batch,root,split,q,buy)
        dst = out/str(seed)
        spec = shield.invocation(home,dst,exe,sha,q,c)
        if mode=="launch" or (mode=="resume" and not dst.exists()):
            collect.run(dst,spec)
        audit.match(read(dst/"plan.json"),spec,"Unexpected shield plan")
        audit.check_log(dst,1,labels.point.receipt(q,c) if c else None)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n,_ in enumerate(pool.map(play,changes),1):
            if n%20==0 or n==len(changes):
                print("Replayed",n,flush=True)
    expansion.seal(out/"complete.json",dict(plan=digest(out/"frozen.json"),count=len(changes)),mode)
    return schedule


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("batch",type=Path)
    cli.add_argument("arm",choices=("buy","refresh"))
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    a = cli.parse_args()
    run(a.batch.resolve(),"train",a.batch.resolve(),a.arm=="buy",
        "launch" if a.launch else "resume" if a.resume else "verify",a.jobs)
