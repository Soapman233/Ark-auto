"""Freeze withdrawal probabilities before scoring the separate development set."""
from argparse import ArgumentParser
from collections import Counter
from math import fsum
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_bench_policy as policy
import ark_bench_trial as trial
from ark_bench_trial import ROOTS, FLAGS, require, digest, read, seal

PINS = {"train":"ff88b8628e01ef8f876b4ad3e3d2e36a6a16af5f76282a69d4b873156625ac67",
        "development":"b21a385a14db6cafbe34bfb03a57b41ffb04d26cd230418e4ad7e72b663b56de"}
TRAIN = "e1bda067da5e2d0ec12b8faefea8e34bc28ddb811d6b37fa4a380bb6265daf0f"
STRESS = ("weak","late","wrongUid","unsettled","stale","full")
ARMS = ("original","bench","fixed","retention","pc","adb",*STRESS)


def check(data,split):
    require(all(data.get(k) is v for k,v in FLAGS[split].items())
            and all(digest(Path(__file__).with_name(k))==h for k,h in data["scripts"].items()),
            "Wrong split or changed source")


def samples(plan,verified):
    split = plan["split"]
    check(plan,split)
    check(verified,split)
    require(verified["plan"]==PINS[split] and plan["features"]==list(policy.FEATURES),"Changed trial")
    out = []
    for q,r in zip(plan["tasks"],verified["rows"],strict=True):
        require(r["seed"]==q["seed"] and r["cohort"]==q["cohort"] and q["x"][0]==q["round"]
                and ("bench" in r)!=r["veto"],"Unmatched game")
        if not (r["veto"] or any(r["fallback"].values())):
            out.append(dict(seed=q["seed"],cohort=q["cohort"],x=q["x"],y=policy.labels(r)))
    return out


def predict(net,q,held):
    x = q["x"]
    s = policy.state(x)
    value = policy.predict(net,x,held)
    p = value["prob"]
    # Diagnostics only. The fixed and retention comparisons cannot issue a recommendation.
    choices = dict(original=False,bench=True,fixed=s["room"]>=2 and s["gold"]>=3 and not s["unlocked"],
                   retention=p["rapid"]<policy.RULE["rapid"] and p["fielded"]>=policy.RULE["fielded"])
    cases = {}
    for arm in ("pc","adb",*STRESS):
        view = policy.scenario("adb" if arm=="adb" else "pc")
        if arm=="weak":
            view["scores"]["identity"] = .94
        elif arm in STRESS:
            key = dict(late="left",wrongUid="sameUid",unsettled="reconciled",stale="sameFrame",full="slot")[arm]
            view[key] = 5000 if arm=="late" else False
        decision = policy.choose(x,value,view)
        choices[arm] = decision["change"]
        if arm in STRESS:
            require(not decision["feasible"] and not decision["change"],"Missing safety veto")
        else:
            cases[arm] = decision
    return dict(seed=q["seed"],held=held,pin=q["pin"],value=value,choices=choices,cases=cases)


def metrics(rows,index):
    result = {}
    for k in policy.HEADS:
        values = [(index[r["seed"]]["value"],r["y"][k]) for r in rows]
        def brier(key):
            return round(fsum((v[key][k]-y)**2 for v,y in values)/len(values),8)
        info = dict(n=len(values),positive=sum(y for v,y in values),brier=brier("prob"),constant=brier("base"))
        if k=="rapid":
            mask = [y for v,y in values if v["prob"][k]>=policy.RULE["rapid"]]
            info.update(predicted=len(mask),truePositive=sum(mask))
        result[k] = info
    return result


def summarize(control,verified,forecasts):
    index = {r["seed"]:r for r in verified}
    pred = {r["seed"]:r for r in forecasts}
    require(len({r["seed"] for r in control})==len(control) and len(index)==len(verified)
            and set(index)==set(pred) and len(pred)==len(forecasts)
            and set(pred)<={r["seed"] for r in control},"Invalid denominator")
    totals = {a:Counter() for a in ARMS}
    for c in control:
        seed = c["seed"]
        r = index.get(seed)
        if r:
            require(all(r["original"][k] is c[k] for k in ("win","hid","hcl"))
                    and c["cohort"]==r["cohort"],"Changed baseline")
        for arm,total in totals.items():
            chosen,change = c,False
            if r and not r["veto"] and not any(r["fallback"].values()):
                change = pred[seed]["choices"][arm]
                chosen = r["bench" if change else "original"]
                delay = chosen["delayToSale"]
                total.update(dict(compared=1,actions=chosen["actions"],held=chosen["current"]["uid"],
                                  fielded=chosen["current"]["onBoard"],retained=chosen["final"]["uid"],
                                  resold=change and delay is not None,rapid=change and delay is not None and delay<=2))
            total.update(dict(total=1,change=change,win=chosen["win"],hid=chosen["hid"],hcl=chosen["hcl"],
                              gains=chosen["hcl"] and not c["hcl"],losses=c["hcl"] and not chosen["hcl"]))
    return {k:dict(v) for k,v in totals.items()}


def run(base,split,model,audit,save):
    root = base/ROOTS[split]
    plan = read(root/"frozen.json",PINS[split])
    check(plan,split)
    require(plan["split"]==split and plan["features"]==list(policy.FEATURES),"Wrong experiment")
    files = [Path(__file__)]+[Path(sys.modules[n].__file__) for n in
             ("ark_bench_policy","ark_level_policy","desktop_clock","desktop_joint")]
    scripts = {p.name:digest(p) for p in files}
    path = root/"model"
    if save:
        path.mkdir(exist_ok=False)
    if split=="train":
        require(model is None and audit is None,"Unexpected training inputs")
        audit = TRAIN
        checked = read(root/"verified.json",audit)
        rows = samples(plan,checked)
        full = policy.train(rows)
        folds = {g:policy.train(rows,g) for g in policy.GROUPS}
        model = seal(path/"model.json",dict(**FLAGS[split],plan=PINS[split],archive=audit,
                                           scripts=scripts,full=full),save)
        fold = seal(path/"folds.json",folds,save)
        print("Model",model,flush=True)
        forecasts = [predict(folds[q["cohort"]],q,q["cohort"]) for q in plan["tasks"]]
    else:
        require(model and audit,"Provide the frozen training model and development audit digests")
        weight = read(base/ROOTS["train"]/"model/model.json",model)
        check(weight,"train")
        require(weight["plan"]==PINS["train"] and weight["archive"]==TRAIN and weight["scripts"]==scripts,
                "Wrong model")
        fold = None
        forecasts = [predict(weight["full"],q,None) for q in plan["tasks"]]
    forecast = seal(path/"forecast.json",dict(**FLAGS[split],plan=PINS[split],model=model,folds=fold,
                                              primary="pc",forecasts=forecasts),save)
    print("Predictions",forecast,flush=True)
    if split=="development":
        checked = read(root/"verified.json",audit)
        rows = samples(plan,checked)
    control = trial.control(base,split)[2]
    require(len(control)==plan["openings"],"Changed population")
    results = summarize(control,checked["rows"],forecasts)
    report = dict(**FLAGS[split],model=model,forecast=forecast,plan=PINS[split],audit=audit,folds=fold,
                  primary="pc",openings=len(control),opportunities=len(forecasts),eligible=len(rows),
                  veto=sum(r["veto"] for r in checked["rows"]),
                  fallback=[r["seed"] for r in checked["rows"] if any(r["fallback"].values())],
                  metrics=metrics(rows,{f["seed"]:f for f in forecasts}),results=results)
    print("Report",seal(path/"report.json",report,save))
    print(report["metrics"]["rapid"],report["metrics"]["fielded"],report["fallback"],report["veto"])
    for k in ARMS[:6]:
        print(k,results[k])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("split",choices=ROOTS)
    cli.add_argument("--model")
    cli.add_argument("--audit")
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    run(args.base.resolve(),args.split,args.model,args.audit,args.save)
