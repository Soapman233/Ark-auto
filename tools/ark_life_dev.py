"""Lock model and transparent reference policies before replaying all development forks."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_life_fit as fit
from ark_life_fit import audit, branch, digest, expansion, labels, point, policy, read, replay, require
from ark_swap_review import paired

ARMS = ("refresh","end","level","highest","stabilize","learned")


def fixed(o):
    policy.validate(o)
    cards = [c for c in o["choices"] if c["kind"]=="buy" and o["room"]>0]
    end, = [c["index"] for c in o["choices"] if c["kind"]=="end"]
    level = next((c["index"] for c in o["choices"] if c["kind"]=="level"),None)
    def top(items):
        # Visible choices only. Do not break ties with terminal or network scores.
        card = max(items,key=lambda c:(c["tier"],c["merge"],c["medic"] and not o["healers"],
                                      c["normal"]>0,-c["price"],-c["slot"]),default=None)
        return card["index"] if card is not None else None
    return dict(refresh=None,end=end,level=level,highest=top(cards),
                stabilize=top([c for c in cards if c["tier"]>=4]))


def freeze(source,prior,root,batch):
    model = fit.load_model(batch)
    tasks,folders = point.schedule(source,prior,root,"development")
    require(set(folders).isdisjoint(q["seed"] for q in read(batch/"pairs/frozen.json")["tasks"]),
            "Training and development overlap")
    forecasts = []
    for q in tasks:
        o = policy.observation(q)
        prediction = policy.choose(model,o)
        picks = dict(fixed(o),learned=prediction["index"])
        forecasts.append(dict(seed=q["seed"],prediction=prediction,picks=picks))
    record = dict(openings=list(folders),tasks=tasks,forecasts=forecasts,engine=audit.offline_engine()[1],
                  model=digest(batch/"model.json"),script=digest(Path(__file__)),arms=list(ARMS),
                  primary="hcl",seat=0,unit="opening",verifiedLive=False,deviceInputs=0,independent=False)
    return record,folders


def result(row,index):
    if index is None:
        return row["original"]
    matches = [v for c,v in zip(row["q"]["choices"],row["alternatives"],strict=True)
               if c["index"]==index]
    require(len(matches)==1,"Unbound choice")
    return matches[0]


def control(home,s):
    audit.check_log(home,1)
    games = read(home/"games.json")["games"]
    return dict(**branch.team(games,s)[1],r14=len(games[0]["real"]["lp"])>=14)


def score(rows,predictions,controls,name):
    selected = {}
    count = Counter()
    for row,p in zip(rows,predictions,strict=True):
        q = row["q"]
        s = q["seed"]
        require(s not in selected and s in controls and p["seed"]==s and
                all(row["original"][k]==v for k,v in controls[s].items()),"Bad development case")
        i = p["picks"][name]
        selected[s] = result(row,i)
        kind = "refresh" if i is None else next(c["kind"] for c in q["choices"] if c["index"]==i)
        count[kind] += 1
    def metric(k):
        return paired([v[k] for v in controls.values()],[selected.get(s,v)[k] for s,v in controls.items()])
    summary = dict(n=len(controls),eligible=len(rows),choices=dict(count),changed=len(rows)-count["refresh"],
                   **{k:metric(k) for k in ("win","hid","hcl","r14")})
    if rows:
        summary["nextSeat"] = paired([row["original"]["nextSeat"] for row in rows],
                                     [v["nextSeat"] for v in selected.values()])
    summary["economic"] = dict(steps=sum(v["steps"] for v in selected.values()),
                               sales=sum(v["sales"] for v in selected.values()),
                               coreSales=sum(len(v["coreSales"]) for v in selected.values()),
                               offeredSales=sum(len(v["offeredSales"]) for v in selected.values()),
                               r14Cores=dict(Counter(str(v["cores14"]) for v in selected.values())))
    return summary


def run(source,prior,root,batch,mode,jobs):
    out = batch/"development"
    plan,folders = freeze(source,prior,root,batch)
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    expansion.seal(out/"forecast.json",plan,mode)
    tasks = plan["tasks"]
    todo = [(q,c) for q in tasks for c in q["choices"]]
    print("Opportunities",len(tasks),"forks",len(todo),Counter(p["prediction"]["kind"]
          for p in plan["forecasts"]),flush=True)
    exe,sha = audit.offline_engine()
    require(sha==plan["engine"],"Changed simulator")
    def play(t):
        q,c = t
        replay.one(folders[q["seed"]],out,q,c,exe,sha,mode)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n,_ in enumerate(pool.map(play,todo),1):
            if n%20==0:
                print("Completed",n,flush=True)
        rows = list(pool.map(lambda q:labels.example(folders[q["seed"]],out,q),tasks))
    expansion.seal(out/"cases.json",rows,mode)
    controls = {s:control(home,s) for s,home in folders.items()}
    summary = {a:score(rows,plan["forecasts"],controls,a) for a in ARMS}
    report = dict(independent=False,forecast=digest(out/"forecast.json"),cases=digest(out/"cases.json"),
                  summary=summary,deviceInputs=0,verifiedLive=False)
    expansion.seal(out/"report.json",report,mode)
    print(summary["learned"])
    return report


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","prior","root","batch"):
        cli.add_argument(name,type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=5)
    args = cli.parse_args()
    run(args.source.resolve(),args.prior.resolve(),args.root.resolve(),args.batch.resolve(),
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
