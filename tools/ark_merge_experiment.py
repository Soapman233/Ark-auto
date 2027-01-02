"""Leave whole teams out. Score an immediate merge against the complete original engine."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_merge_audit as audit
import ark_merge_policy as policy
from ark_merge_collect import FLAGS, digest, point, require, read, seal, stock

DEVICES = ("pc","adb")
STRESS = ("late","weak","unknown")
ARMS = ("original","merge","raw","rule",*DEVICES,*STRESS)


def forecast(net,q,risk):
    x = q["x"]
    value = policy.predict(net,x)
    views = {k:dict(policy.scenario(k if k in DEVICES else "pc"),rackRisk=risk) for k in (*DEVICES,*STRESS)}
    views["late"]["left"] = 18000
    views["weak"]["scores"]["ingredients"] = .94
    views["unknown"]["saleConfirmed"] = False
    decisions = {k:policy.choose(x,value,v) for k,v in views.items()}
    choices = dict(original="original",merge="merge",raw="merge" if value["delta"]>0 else "original",
                   rule="merge" if decisions["pc"]["feasible"] and x[15]>0 else "original",
                   **{k:v["arm"] for k,v in decisions.items()})
    require(all(choices[k]=="original" for k in STRESS),"Unsafe pressure test")
    return dict(value=value,decisions=decisions,choices=choices,rackRisk=risk)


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
            stats.update(pairs=1,merges=int(key=="merge"),held=int(v["held"]),fielded=int(v["fielded"]),
                         final=int(v["final"]),created=int(bool(v["created"])),actions=v["actions"],
                         picks=v["picks"],sales=v["sales"],last=v["last"],cores14=v["cores14"])
        stats.update(openings=1,win=int(v["win"]),hid=int(v["hid"]),hcl=int(v["hcl"]))
        if v["hcl"]!=row["hcl"]:
            flips["gain" if v["hcl"] else "loss"].append(seed)
    return dict(stats,**flips)


def experiment(base,verified,save):
    root = base/"assessment153"
    plan = read(root/"merge/frozen.json",audit.PIN)
    data = read(root/"merge/verified.json",verified)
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
                and all(row["original"][k] is original[s][k] for k in ("win","hid","hcl")),
                "Mismatched outcome")
        pairs[s] = row
        if row["fallback"]:
            continue
        observation = point._inputs(base/"assessment142/train"/str(s),q["step"])
        require(observation[-1]==q["pin"],"Post-sale observation changed")
        inputs[s] = q,policy.rack_risk(observation[0],q["code"],q["x"][14])
        samples.append(dict(seed=s,cohort=q["cohort"],x=q["x"],labels=policy.effects(row)))
    require(len(controls)==len(original)==1200 and len(pairs)==461,"Wrong training sample")
    folds = {name:policy.train(samples,name) for name in policy.GROUPS}
    model = dict(**FLAGS,archive=verified,full=policy.train(samples),folds=folds,
                 source=digest(Path(policy.__file__)),runner=digest(Path(__file__)))
    dst = root/"model"
    if save:
        dst.mkdir(exist_ok=False)
    pin = seal(dst/"model.json",model,save)
    forecasts = {seed:forecast(folds[q["cohort"]],q,risk) for seed,(q,risk) in inputs.items()}
    def summarize(team=None):
        return {arm:report(controls,pairs,forecasts,arm,team) for arm in ARMS}
    results = summarize()
    evidence = dict(**FLAGS,model=pin,summary=results,teams={k:summarize(k) for k in policy.GROUPS},
                    heldOut="one complete team at a time",promotion=False,synthetic=True,
                    quarantine=[s for s,r in pairs.items() if r["fallback"]],
                    overflow=[s for s,r in pairs.items() if r["delivery"]["overflow"]],
                    review=[s for s,f in forecasts.items() if f["rackRisk"]],
                    forecasts={str(s):f for s,f in forecasts.items()})
    print(pin,seal(dst/"results.json",evidence,save))
    for k,row in results.items():
        print(k,*[row[name] for name in ("merges","win","hid","hcl","last","fielded","final","actions")],
              len(row["gain"]),len(row["loss"]))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--verified",required=True)
    cli.add_argument("--save",action="store_true")
    args=cli.parse_args()
    experiment(args.base.resolve(),args.verified,args.save)
