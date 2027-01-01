"""Freeze R12 decisions before scoring the existing development openings. Not an independent test."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_buy_fit as fit
from ark_buy_fit import audit,branch,digest,extra,pairs,policy,read,require
from ark_swap_review import paired

ARMS = (*pairs.ARMS,"learned")


def forecast(source,prior,root):
    model = read(root/"value.json")
    data = read(root/"labels.json")
    reports = [root/f/"report.json" for f in ("pairs","extra")]
    require(model["sources"]["reports"]==[digest(f) for f in reports] and
            model["sources"]["names"]==sorted(set(pairs.points.catalog().values())) and
            model["sources"]["code"]=={p.name:digest(p) for p in (Path(fit.__file__),Path(fit.follow.__file__),
                                    Path(policy.__file__),Path(pairs.points.__file__))},"Training drift")
    require([r["seed"] for r in data]==[r["seed"] for f in reports for r in read(f)["results"]],
            "Wrong training set")
    expected,_ = fit.fit(data)
    audit.match(model,dict(expected,sources=model["sources"]),"Altered fit")
    folder = prior/"development"
    tasks = pairs.points.schedule(source,folder,"development")
    selected = {}
    for row in tasks:
        s = row["seed"]
        obs = policy.observation(folder/str(s),row)
        selected[str(s)] = policy.choose(model,obs)
    groups = read(folder/"frozen.json")["groups"]
    seeds = [q["seed"] for q in groups]
    require(len(set(seeds))==len(seeds)==200 and set(seeds).isdisjoint(r["seed"] for r in data),
            "Overlapping or incomplete development split")
    return dict(tasks=tasks,seeds=seeds,decisions=selected,version=model["version"],weights=digest(root/"value.json"),
                control=digest(folder/"frozen.json"),engine=audit.offline_engine()[1],script=digest(Path(__file__)),
                arms=list(ARMS),primary="hcl",unit="opening",independent=False,development=True,
                deviceInputs=0,verifiedLive=False,deployed=False)


def one(home,out,row,decision,exe,sha,mode):
    s = row["seed"]
    arms = {}
    for a in policy.ARMS:
        _,_,ref,other = pairs.trial(home,out,row,a,exe,sha,mode)
        require(arms.setdefault("refresh",ref)==ref,"Inconsistent control")
        arms[a] = other
    trace = fit.dataset(home,out,[row],[dict(seed=s,**arms)])[0]
    trace["selected"] = decision["arm"]
    return trace


def score(cases,controls,arm):
    choices = {}
    for row in cases:
        pick = row["selected"] if arm=="learned" else arm
        choices[row["seed"]] = row["results"][pick]
        require(all(row["results"]["refresh"][k]==v for k,v in controls[row["seed"]].items()),
                "Two baseline results")
    def metric(k):
        return paired([r[k] for r in controls.values()],
                      [choices.get(s,r)[k] for s,r in controls.items()])
    return dict(n=len(controls),eligible=len(choices),changed=sum(r["selected"]!="refresh" for r in cases)
                if arm=="learned" else (0 if arm=="refresh" else len(cases)),
                **{k:metric(k) for k in ("win","hid","hcl")},
                eligibleLastSale=sum(r["lastSale"] is True for r in choices.values()),
                unknownLastSale=sum(r["lastSale"] is None for r in choices.values()),
                eligibleFielded=sum(r["field"] is True for r in choices.values()),
                unknownFielded=sum(r["field"] is None for r in choices.values()),
                eligibleR12Steps=sum(r["steps"] for r in choices.values()))


def run(source,prior,root,mode,jobs):
    out = root/"development"
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    frozen = forecast(source,prior,root)
    extra.seal(out/"forecast.json",frozen,mode)
    home = prior/"development"
    exe,sha = audit.offline_engine()
    require(frozen["engine"]==sha,"Simulator changed")
    controls = {}
    for s in frozen["seeds"]:
        folder = home/str(s)
        audit.check_log(folder,1)
        controls[s] = branch.team(read(folder/"games.json")["games"],s)[1]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        def trial(q):
            return one(home,out,q,frozen["decisions"][str(q["seed"])],exe,sha,mode)
        cases = []
        for row in pool.map(trial,frozen["tasks"]):
            cases.append(row)
            if len(cases)%10==0:
                print("Cases",len(cases),flush=True)
    summary = {a:score(cases,controls,a) for a in ARMS}
    extra.seal(out/"cases.json",cases,mode)
    extra.seal(out/"report.json",dict(forecast=digest(out/"forecast.json"),cases=digest(out/"cases.json"),
               totals=summary,verifiedLive=False,independent=False,deviceInputs=0),mode)
    for a,rec in summary.items():
        print(a,rec["changed"],*[rec[k]["candidate"] for k in ("win","hid","hcl")],rec["eligibleLastSale"])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","prior","root"):
        cli.add_argument(name,type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    args = cli.parse_args()
    run(args.source.resolve(),args.prior.resolve(),args.root.resolve(),
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
