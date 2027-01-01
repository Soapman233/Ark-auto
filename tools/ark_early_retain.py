"""Schedule conditional last-copy protection on every early training buy, including non-sales."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_buy_retain as retain
import ark_buy_retain_build as builder
import ark_early_pairs as early
from ark_early_pairs import audit, collect, digest, expansion, point, read, require


def task(q):
    c = point.offer(q,q["alternative"])
    name,normal,elite = retain._book()[2][c["code"]]
    require(name==c["name"],"Unknown first choice")
    return dict(seed=q["seed"],first=point.label(q,c["index"])["plan"],
                code=c["code"],slot=c["slot"],family=[normal,elite])


def run(source,prior,root,batch,mode,jobs):
    qlist,folders = point.plans(source,prior,root,"train")
    pairs = batch/"pairs"
    require(point.key(qlist)==early.PIN and len(qlist)==232,"Changed early selection")
    audit.match(read(pairs/"frozen.json")["tasks"],qlist,"Unexpected training population")
    out = batch/"retain-early"
    exe = builder.build(verify=True)
    sha = digest(exe)
    tasks = [task(q) for q in qlist]
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    plan = dict(tasks=tasks,engine=sha,source=digest(pairs/"frozen.json"),seat=0,untilRound=14,
                cap=retain.CAP,trainingOnly=True,deviceInputs=0,verifiedLive=False)
    expansion.seal(out/"frozen.json",plan,mode)
    print("Full sequence count",len(tasks),flush=True)
    def one(t):
        dst = out/str(t["seed"])
        home = folders[t["seed"]]
        spec = retain.invocation(home,dst,exe,sha,t)
        if mode=="launch" or (mode=="resume" and not dst.exists()):
            collect.run(dst,spec)
        audit.match(read(dst/"plan.json"),spec,"Unexpected retention settings")
        audit.check_log(dst,1)
        if mode in ("verify","report"):
            buy = pairs/f'{t["seed"]}-{t["first"]["alternative"]}'
            return retain.verify(t,buy,dst,home)
    results = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i,r in enumerate(pool.map(one,tasks),1):
            results.append(r)
            if i%20==0 or i==len(tasks):
                print("Checked",i,flush=True)
    if mode in ("verify","report"):
        data = dict(plan=digest(out/"frozen.json"),pairs=digest(pairs/"report.json"),
                    validator=digest(Path(retain.__file__)),results=results)
        expansion.seal(out/"report.json",data,"launch" if mode=="report" else mode)
    return results


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","prior","root","batch"):
        cli.add_argument(name,type=Path)
    select = cli.add_mutually_exclusive_group()
    for option in ("launch","resume","report"):
        select.add_argument("--"+option,action="store_const",const=option,dest="mode")
    cli.add_argument("--jobs",type=int,choices=range(1,6),default=4)
    args = cli.parse_args()
    run(args.source.resolve(),args.prior.resolve(),args.root.resolve(),args.batch.resolve(),
        args.mode or "verify",args.jobs)
