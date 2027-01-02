"""Leave whole teams out. Score upgrade timing against the complete original engine."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_level_audit as audit
import ark_level_policy as policy
from ark_level_collect import FLAGS, ROOT, digest, point, require, read, seal, stock

DEVICES = ("pc","adb")
STRESS = ("late","weak","unknown")
ARMS = ("original","level","merge","raw",*DEVICES,*STRESS)


def forecast(net,q):
    x,base = q["x"],q["base"]
    value = policy.predict(net,x,base)
    views = {k:policy.scenario(k if k in DEVICES else "pc") for k in (*DEVICES,*STRESS)}
    views["late"]["left"] = 5000
    views["weak"]["scores"]["upgrade"] = .94
    views["unknown"]["reconciled"] = False
    decisions = {k:policy.choose(x,value,v) for k,v in views.items()}
    choices = dict(original=base,level="level",merge="merge",raw=value["other"] if value["delta"]>0 else base,
                   **{k:v["arm"] for k,v in decisions.items()})
    require(all(choices[k]==base and not decisions[k]["feasible"] for k in STRESS),"Unsafe pressure test")
    return dict(value=value,decisions=decisions,choices=choices)


def report(controls,pairs,forecasts,arm,team=None):
    stats = Counter()
    flips = dict(gain=[],loss=[])
    for row in controls:
        if team and row["cohort"]!=team:
            continue
        seed = row["seed"]
        v = row
        if seed in forecasts:
            f = forecasts[seed]
            key = f["choices"][arm]
            v = pairs[seed][key]
            stats.update(pairs=1,changed=int(key!=f["value"]["base"]),leveled=int(v["leveled"]),
                         resold=int(v["resold"]),merges=int(key=="merge"),held=int(v["held"]),fielded=int(v["fielded"]),
                         final=int(v["final"]),created=int(bool(v["created"])),actions=v["actions"],
                         picks=v["picks"],sales=v["sales"],last=v["last"],cores14=v["cores14"])
        stats.update(openings=1,win=int(v["win"]),hid=int(v["hid"]),hcl=int(v["hcl"]))
        if v["hcl"]!=row["hcl"]:
            flips["gain" if v["hcl"] else "loss"].append(seed)
    return dict(stats,**flips)


def experiment(base,verified,save):
    root = (base/ROOT).parent
    plan = read(root/"level/frozen.json",audit.PIN)
    data = read(root/"level/verified.json",verified)
    require(data["plan"]==audit.PIN and all(d[k] is v for d in (plan,data) for k,v in FLAGS.items())
            and plan["training"]==stock.TRAIN and all(digest(Path(__file__).with_name(k))==v
                for archive in (plan["scripts"],data["sources"]) for k,v in archive.items()),
            "Unbound training evidence")
    controls = read(base/"assessment142/train/verified.json",stock.TRAIN)["rows"]
    original = {r["seed"]:r for r in controls}
    pairs,inputs,samples = {},{},[]
    for q,row in zip(plan["tasks"],data["rows"],strict=True):
        s = q["seed"]
        require(s not in pairs and s==row["seed"] and q["cohort"]==row["cohort"]==original[s]["cohort"]
                and all(row[q["base"]][k] is original[s][k] for k in ("win","hid","hcl")),
                "Mismatched outcome")
        pairs[s] = row
        if row["fallback"]:
            continue
        observation = point._inputs(base/"assessment142/train"/str(s),q["step"])
        require(observation[-1]==q["pin"],"Level observation changed")
        inputs[s] = q
        samples.append(dict(seed=s,cohort=q["cohort"],x=q["x"],labels=policy.effects(row)))
    require(len(controls)==len(original)==1200 and len(pairs)==476,"Wrong training sample")
    folds = {name:policy.train(samples,name) for name in policy.GROUPS}
    model = dict(**FLAGS,archive=verified,full=policy.train(samples),folds=folds,
                 source=digest(Path(policy.__file__)),runner=digest(Path(__file__)))
    dst = root/"model"
    if save:
        dst.mkdir(exist_ok=False)
    pin = seal(dst/"model.json",model,save)
    forecasts = {seed:forecast(folds[q["cohort"]],q) for seed,q in inputs.items()}
    def summarize(team=None):
        return {arm:report(controls,pairs,forecasts,arm,team) for arm in ARMS}
    results = summarize()
    evidence = dict(**FLAGS,model=pin,summary=results,teams={k:summarize(k) for k in policy.GROUPS},
                    heldOut="one complete team at a time",promotion=False,synthetic=True,
                    quarantine=[s for s,r in pairs.items() if r["fallback"]],
                    overflow=[s for s,r in pairs.items() if any(r[k]["receipt"]["overflow"] for k in audit.SIDES)],
                    review=[s for s,f in forecasts.items() if f["decisions"]["pc"]["reason"]=="review"],
                    forecasts={str(s):f for s,f in forecasts.items()})
    print(pin,seal(dst/"results.json",evidence,save))
    for k,row in results.items():
        print(k,*[row[name] for name in ("changed","merges","win","hid","hcl","last","resold","fielded","leveled","actions")],
              len(row["gain"]),len(row["loss"]))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--verified",required=True)
    cli.add_argument("--save",action="store_true")
    args=cli.parse_args()
    experiment(args.base.resolve(),args.verified,args.save)
