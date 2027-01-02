"""Train on 391 alternatives. Only the held team's predictions enter each comparison."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_fund_audit as audit
import ark_fund_policy as policy
from ark_fund_audit import FLAGS, ROOT, collect, digest, point, prior, read, replay, require, seal, stock
from ark_paired import paired

VERIFIED = "073a87c4528ba6d81345f76f4d063c587616844446d89576de48440fee295034"
DEVICES = ("pc","adb")
STRESS = ("late","weak","unknown","stopped")
ARMS = ("original","level","merge","fund","raw","eligiblePC","eligibleADB",*DEVICES,*STRESS)


def gifts():
    path = replay.formation.board.CHESS
    book = read_json(path)
    triggers = read_json(path.with_name("garrisons.json"))
    codes,_,families = replay.formation.catalog()
    out = {}
    for key,code in codes.items():
        if key not in book or not book[key].get("goldenId") or code!=families[code][0]:
            continue
        elite = book[key]["goldenId"]
        require(codes[elite]==families[code][1],"Unbound elite")
        rules = (triggers[k] for k in book[elite]["garrisonIds"])
        out[code] = sum(k["bb"]["count"] for k in rules if k["eventType"]=="SERVER_GAIN"
                        and k["effectType"] in ("SERVER_POOL_EQUIP","SERVER_GAIN_EQUIP"))
    require({k:n for k,n in out.items() if n}=={67:2,89:2,91:2,103:2,129:1,137:2,141:2,297:2},
            "Unrecognized gear rewards")
    return out


def read_json(path):
    import json
    return json.loads(path.read_bytes())


def dataset(base):
    folder = base/ROOT
    plan = read(folder/"frozen.json",audit.PIN)
    data = read(folder/"verified.json",VERIFIED)
    require(plan["ledger"]==collect.TRAIN and plan["source"]==prior.PIN and data["plan"]==audit.PIN
            and all(d[k] is v for d in (plan,data) for k,v in FLAGS.items())
            and data["runner"]==digest(Path(audit.__file__)) and all(
                digest(Path(__file__).with_name(k))==v for k,v in plan["scripts"].items()),"Evidence drift")
    old = read(base/prior.collect.ROOT/"verified.json",collect.TRAIN)
    prior_rows = {r["seed"]:r for r in old["rows"]}
    controls = read(base/"assessment142/train/verified.json",stock.TRAIN)["rows"]
    original = {r["seed"]:r for r in controls}
    cores,gear = replay.shield.families(),gifts()
    samples,paths = [],{}
    for task,outcome in zip(plan["tasks"],data["rows"],strict=True):
        q = task["q"]
        seed = q["seed"]
        prev = prior_rows[seed]
        baseline = prev[q["base"]]
        require(seed==outcome["seed"] and seed not in paths and not outcome["fallback"] and not prev["fallback"]
                and q["cohort"]==prev["cohort"]==outcome["cohort"]==original[seed]["cohort"]
                and all(baseline[k] is original[seed][k] for k in ("win","hid","hcl")),"Unpaired trajectory")
        obs = point._inputs(base/"assessment142/train"/str(seed),q["step"])
        x = policy.features(task,obs,cores,gear)
        samples.append(dict(seed=seed,cohort=q["cohort"],x=x,
                            labels=policy.level.effects(dict(level=outcome,merge=baseline))))
        paths[seed] = dict(original=baseline,level=prev["level"],merge=prev["merge"],fund=outcome)
    require(len(original)==len(controls)==1200 and len(prior_rows)==476 and len(paths)==391,"Incomplete sample")
    return samples,paths,controls


def forecast(model,x):
    value = policy.predict(model,x)
    views = {k:policy.scenario(k if k in DEVICES else "pc") for k in (*DEVICES,*STRESS)}
    views["late"]["left"] = 5000
    views["weak"]["scores"]["seller"] = .94
    views["unknown"]["reconciled"] = False
    views["stopped"]["stopped"] = True
    decisions = {k:policy.choose(x,value,v) for k,v in views.items()}
    choices = dict(original="original",level="level",merge="merge",fund="fund",
                   raw="fund" if value["delta"]>0 else "original",
                   eligiblePC="fund" if decisions["pc"]["feasible"] else "original",
                   eligibleADB="fund" if decisions["adb"]["feasible"] else "original",
                   **{k:v["arm"] for k,v in decisions.items()})
    require(all(choices[k]=="original" and not decisions[k]["feasible"] for k in STRESS),"Unsafe stress result")
    return dict(value=value,decisions=decisions,choices=choices)


def report(controls,paths,forecasts,arm,team=None):
    stats = Counter()
    before,after = [],[]
    changes = dict(gain=[],loss=[])
    for row in controls:
        if team and row["cohort"]!=team:
            continue
        seed = row["seed"]
        v = row
        if seed in paths:
            choice = forecasts[seed]["choices"][arm]
            v = paths[seed][choice]
            stats.update(pairs=1,changed=int(v is not paths[seed]["original"]),last=v["last"],sales=v["sales"],
                         resold=int(v["resold"]),actions=v["actions"],fielded=int(v["fielded"]),
                         pairWins=int(v["win"]),pairEntry=int(v["hid"]),pairHidden=int(v["hcl"]))
        stats.update(openings=1,win=int(v["win"]),hid=int(v["hid"]),hcl=int(v["hcl"]))
        before.append(row["hcl"])
        after.append(v["hcl"])
        if v["hcl"]!=row["hcl"]:
            changes["gain" if v["hcl"] else "loss"].append(seed)
    return dict(stats,**changes,paired=paired(before,after))


def experiment(base,save):
    samples,paths,controls = dataset(base)
    folds = {k:policy.train(samples,k) for k in policy.GROUPS}
    deps = (Path(__file__),Path(policy.__file__),Path(policy.level.__file__),
            Path(__file__).with_name("ark_move_policy.py"),Path(__file__).with_name("desktop_clock.py"),
            Path(__file__).with_name("desktop_joint.py"))
    model = dict(**FLAGS,archive=VERIFIED,folds=folds,full=policy.train(samples),
                 scripts={p.name:digest(p) for p in deps})
    dest = (base/ROOT).parent/"model"
    forecasts = {r["seed"]:forecast(folds[r["cohort"]],r["x"]) for r in samples}
    def summary(team=None):
        return {k:report(controls,paths,forecasts,k,team) for k in ARMS}
    result = summary()
    reasons = {d:dict(Counter(f["decisions"][d]["reason"] for f in forecasts.values())) for d in DEVICES}
    if save:
        dest.mkdir(exist_ok=False)
    pin = seal(dest/"model.json",model,save)
    evidence = dict(**FLAGS,model=pin,summary=result,teams={k:summary(k) for k in policy.GROUPS},
                    heldOut="one complete team at a time",promotion=False,synthetic=True,reasons=reasons,
                    forecasts={str(s):f for s,f in forecasts.items()})
    print(pin,seal(dest/"results.json",evidence,save))
    print(reasons)
    for k,v in result.items():
        print(k,*[v[n] for n in ("changed","pairWins","pairEntry","pairHidden","hcl","last","sales","resold")],
              len(v["gain"]),len(v["loss"]))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    experiment(args.base.resolve(),args.save)
