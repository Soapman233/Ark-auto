"""Freeze a legal purchase. Compare the exact same purchase with and without immediate fielding."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_guard_build as engine
import ark_guard_point as point
from ark_guard_point import audit, digest, expansion, labels, read, require
from ark_life_pairs import collect, pairs, path


def spec(home,dst,exe,sha,q,deploy):
    c, = q["choices"]
    label = labels.point.receipt(q,c)
    plan = pairs.spec_for(home,dst,label,exe,sha)
    config = dict(seed=q["seed"],round=q["round"],step=q["step"],code=c["code"],tier=c["tier"],
                  slot=c["slot"],families=point.families(),deploy=deploy)
    plan["settings"]["ARK_GUARD_FIELD"] = json.dumps(config)
    return plan,label


def one(home,dst,exe,sha,q,deploy,mode):
    plan,label = spec(home,dst,exe,sha,q,deploy)
    if mode=="launch" or (mode=="resume" and not dst.exists()):
        collect.run(dst,plan)
    audit.match(read(dst/"plan.json"),plan,"Unexpected guard plan")
    audit.check_log(dst,1,label)


def prepare(source,batch,split):
    tasks,openings = point.schedule(source,batch,split)
    exe = engine.build(verify=True)
    return dict(tasks=tasks,openings=openings,split=split,engine=digest(exe),
                control=digest(batch/split/"frozen.json"),scripts={p.name:digest(p) for p in
                [Path(__file__),Path(point.__file__)]},independent=False,verifiedLive=False,
                deviceInputs=0,arms=["refresh","buy","deploy"],unit="opening"),exe


def run(source,batch,split,root,mode,jobs):
    out = root/"pairs"
    frozen,exe = prepare(source,batch,split)
    if mode=="launch":
        for name in ("pairs","field"):
            (root/name).mkdir(parents=True,exist_ok=False)
    expansion.seal(out/"frozen.json",frozen,mode)
    tasks = frozen["tasks"]
    print("Eligible",len(tasks),"of",len(frozen["openings"]),flush=True)
    def play(t):
        q,deploy = t
        dst = path(root/"field" if deploy else out,q,q["choices"][0])
        one(batch/split/str(q["seed"]),dst,exe,frozen["engine"],q,deploy,mode)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n,_ in enumerate(pool.map(play,[(q,d) for q in tasks for d in (False,True)]),1):
            if n%20==0 or n==len(tasks)*2:
                print("Checked",n,flush=True)
    expansion.seal(out/"complete.json",dict(plan=digest(out/"frozen.json"),count=len(tasks)*2),mode)
    return frozen


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("batch",type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    a = cli.parse_args()
    run(a.source.resolve(),a.batch.resolve(),"train",a.batch.resolve(),
        "launch" if a.launch else "resume" if a.resume else "verify",a.jobs)
