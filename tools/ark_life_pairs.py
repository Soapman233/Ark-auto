"""Run matched low-life Refresh / End / Level / individual operator buys. No devices."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_life_point as point
from ark_life_point import audit, branch, collect, digest, expansion, pairs, read, require

PILOT = "c20f3e60af300ab72e28e9a06824e3a8fdb7474532a148b5d96e7f754e36aea2"


def path(out,q,c):
    return out/f'{q["seed"]}-{c["index"]}'


def one(src,out,q,c,exe,sha,mode):
    dst = path(out,q,c)
    label = point.receipt(q,c)
    spec = pairs.spec_for(src,dst,label,exe,sha)
    if mode=="launch" or (mode=="resume" and not dst.exists()):
        collect.run(dst,spec)
    audit.match(read(dst/"plan.json"),spec,"Changed branch")
    audit.check_log(dst,1,label)
    return dst


def launch(source,prior,root,pilot,out,mode,jobs):
    tasks,folders = point.schedule(source,prior,root,"train")
    require(digest(pilot)==PILOT,"Unexpected pilot")
    index = read(pilot)["first"]["low"]
    require(len(index)==len(tasks)==122,"Wrong training selection")
    for r,q in zip(index,tasks):
        end, = [c for c in q["choices"] if c["kind"]=="end"]
        audit.match(r,{k:q[k] if k!="alternative" else end["index"] for k in r},"Selection drift")
    todo = [(q,c) for q in tasks for c in q["choices"]]
    counts = dict(Counter(c["kind"] for _,c in todo))
    require(counts==dict(buy=446,end=122,level=65),"Incomplete legal set")
    exe,sha = audit.offline_engine()
    frozen = dict(tasks=tasks,counts=counts,pilot=PILOT,engine=sha,trainingOnly=True,
                  verifiedLive=False,deviceInputs=0,openings=len(folders),
                  code={p.name:digest(p) for p in (Path(__file__),Path(point.__file__))})
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    expansion.seal(out/"frozen.json",frozen,mode)
    print("Openings",len(tasks),counts,flush=True)
    def run(pair):
        q,c = pair
        return one(folders[q["seed"]],out,q,c,exe,sha,mode)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i,_ in enumerate(pool.map(run,todo),1):
            if i%30==0 or i==len(todo):
                print("Checked",i,flush=True)
    return tasks,folders


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","prior","root","pilot","out"):
        cli.add_argument(name,type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=5)
    args = cli.parse_args()
    launch(args.source.resolve(),args.prior.resolve(),args.root.resolve(),args.pilot.resolve(),args.out.resolve(),
           "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
