"""Four-seat masked combat previews at the last hidden-boss layout only."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_guard_collect as prior
from ark_guard_collect import audit, branch, collect, digest, expansion, read, require
from ark_scout_build import build

# Reuse training only. No reuse of an observed development or independent split.
SPLITS = {"train": (134910000, 60), "development": (134920000, 60)}


def frozen(source, split, engine):
    base = prior.freeze(source, "train")
    blocks = base["groups"][:5]
    start, n = SPLITS[split]
    groups = [dict(g,seed=start+5*i+g["block"]) for i in range(n) for g in blocks]
    if split == "train":
        groups = base["groups"]+groups
    used = {g["seed"] for g in groups}
    reserved = read(source/"config.json")["reserved"]
    other = [p for name,p in {**{("old",k):v for k,v in prior.SPLITS.items()},
                               **SPLITS}.items() if name!=split]
    require(len(used)==len(groups) and all(not any(a<=s<a+m for a,m in reserved)
        and not any(a<=s<a+5*m for a,m in other) for s in range(start,start+n*5)), "Overlap")
    return dict(base,split=split,groups=groups,engine=digest(engine),round=15,
                runner=digest(Path(__file__)),selection="post-layout masked combat previews",
                trials=6,intervention="labels" if split=="train" else "observe")


def invocation(engine,folder,plan,group,action=None):
    spec = collect.invocation(engine,folder,plan,group)
    if action is not None:
        require(type(action) is int and 1<=action<=10,"Not a change")
    spec["settings"]["ARK_SCOUT"] = str(action) if action is not None else plan["intervention"]
    return spec


def play(engine,folder,plan,group,mode,action=None):
    spec = invocation(engine,folder,plan,group,action)
    if mode=="launch" or (mode=="resume" and not folder.exists()):
        collect.run(folder,spec)
    audit.match(read(folder/"plan.json"),spec,"Changed launch")
    if collect.previous.layout_fallbacks(folder):
        return group["seed"]
    audit.check_log(folder,1)
    return None


def run(source,out,split,mode,jobs):
    engine = build(verify=True)
    plan = frozen(source,split,engine)
    if mode=="launch":
        out.mkdir(parents=True, exist_ok=False)
    expansion.seal(out/"frozen.json",plan,mode)
    def one(group):
        return play(engine,out/str(group["seed"]),plan,group,mode)
    bad = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i,seed in enumerate(pool.map(one,plan["groups"]),1):
            if seed is not None:
                bad.append(seed)
            if i%20 == 0:
                print(split,i,"layout fallbacks",bad,flush=True)
    expansion.seal(out/"checked.json",dict(plan=digest(out/"frozen.json"),quarantined=bad),mode)
    return plan,bad


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("split",choices=SPLITS)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--launch",action="store_true")
    modes.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,13),default=6)
    args=cli.parse_args()
    run(args.source.resolve(),args.root.resolve(),args.split,
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
