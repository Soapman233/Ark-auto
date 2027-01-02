"""Learn whether the next individual hand sale improves the complete four-seat result."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_prefix_audit as audit
import ark_prefix_policy as policy
from ark_prefix_audit import FLAGS,ROOT,first,guard,stock,seal,digest,read,MATCH,require,replay,point

VERIFIED = "da22601e99664100feb7788ef88fff120be9f6830eb529a5aca79268cc036e00"
ORDER = "d9d83955aa53894ad258dc6120e0d38b8cdcea90593b9754b87e94144204d2a3"
ARMS = ("original","level","merge","fund","one","swap","last","two","allSales",
        "rawAfterLevel","raw","pc","adb","order","combined","eligible","late","weak","unsettled")


def observations(folder,t,cores,gifts):
    q = t["q"]
    pre = policy.prior.features(t,point._inputs(folder,q["step"]),cores,gifts)
    seq = []
    for i in range(1,t["offer"]["gap"]+1):
        seq.append(policy.observe(q,point._inputs(folder,q["step"]+i),i,cores,pre))
    return dict(pre=pre,seq=seq)


def reconstruct(t,routes,prior,full,extra):
    q = t["q"]
    seed,gap = q["seed"],t["offer"]["gap"]
    require(seed==prior["seed"]==full["seed"] and q["cohort"]==prior["cohort"]==full["cohort"]
            and len(routes)==gap+2 and not prior["fallback"] and not full.get("fallback"),"Unmatched prefix")
    paths = dict(original=prior[q["base"]],level=prior["level"],merge=prior["merge"],fund=full)
    for i,j in enumerate(routes):
        require(j in (0,gap+1) or 1<=j<=i,"Invalid reuse")
        arm = prior["level"] if j==0 else full if j==gap+1 else extra[seed,j]
        if j not in (0,gap+1):
            require(arm["seed"]==seed and arm["n"]==j and arm["cohort"]==q["cohort"] and not arm["fallback"],
                    "Unbound prefix")
        paths[str(i)] = arm
    require(all(paths[str(gap+1)][k]==full[k] for k in ("win","hid","hcl","last","actions","sales")),
            "Original greedy suffix differs from the rollout")
    return paths


def labels(obs,paths):
    result = []
    for i,decision in enumerate(obs["seq"],1):
        a,b = paths[str(i)],paths[str(i-1)]
        require((decision["expected"]==decision["alternate"])==(a is b),"Wrong step or duplicate outcome")
        if a is not b:
            result.append(dict(x=decision["x"],labels=policy.level.effects(dict(level=a,merge=b))))
    return result


def forecast(net,obs,base,order):
    pre,seq = obs["pre"],obs["seq"]
    firstState = policy.state(seq[0]["x"])
    gap = len(seq)
    require(base in ("level","merge") and order in ("level","merge") and gap==firstState["shortfall"],
            "Wrong opening decision")
    choices = dict(original="original",level="level",merge="merge",fund="fund",one="1",
                   swap=str(firstState["sale"]),last=str(firstState["last"]),two=str(min(2,gap)),
                   allSales=str(gap),order=order)
    # Every candidate walks only its own prefix. Once it returns control, no
    # observation from the remainder of the funding path may affect it.
    def choose(device,mode):
        view = policy.prior.scenario(device)
        if mode=="late":
            view["left"] = 5000
        if mode=="weak":
            view["scores"]["seller"] = .94
        if mode=="unsettled":
            view["reconciled"] = False
        trace = []
        for i,decision in enumerate(seq):
            x = decision["x"]
            if decision["expected"]==decision["alternate"]:
                trace.append(dict(reason="same"))
                continue
            val = policy.predict(net,x)
            act = policy.choose(pre,x,val,view)
            ok = (act["arm"]=="fund" if mode=="protected" else val["delta"]>0 if mode=="raw"
                  else act["feasible"])
            trace.append(dict(value=val,decision=act,change=ok))
            if not ok:
                return str(i),trace
        return str(gap),trace
    details = {}
    for key in ("rawAfterLevel","pc","adb","eligible","late","weak","unsettled","combined"):
        start = "level" if key=="rawAfterLevel" else order if key=="combined" else base
        mode = "raw" if key=="rawAfterLevel" else "protected" if key in ("pc","adb","combined") else key
        pick,trace = choose("adb" if key=="adb" else "pc",mode) if start=="level" else ("merge",[])
        if key in ("late","weak","unsettled"):
            require(not any(v.get("change") for v in trace),"Unprotected intervention")
        choices[key],details[key] = pick,trace
    choices["raw"] = choices["rawAfterLevel"] if base=="level" else "merge"
    return dict(choices=choices,details=details)


def reports(controls,paths,forecasts,team=None):
    return {arm:first.report(controls,paths,forecasts,arm,team) for arm in ARMS}


def display(result):
    for k,v in result.items():
        print(k,*[v[n] for n in ("changed","pairWins","pairEntry","pairHidden","hcl","last","actions","sales")],
              len(v["gain"]),len(v["loss"]))


def experiment(base,save):
    root = base/ROOT
    plan = read(root/"frozen.json",audit.PLAN)
    data = read(root/"verified.json",VERIFIED)
    require(data["plan"]==audit.PLAN and data["runner"]==digest(Path(audit.__file__)) and
            plan["parent"]==first.VERIFIED and all(d[k] is v for d in (plan,data) for k,v in FLAGS.items())
            and all(digest(Path(__file__).with_name(k))==v for k,v in plan["scripts"].items()),"Archive drift")
    folder = base/audit.batch.collect.ROOT
    tasks = read(folder/"frozen.json",first.audit.PIN)["tasks"]
    fund = read(folder/"verified.json",first.VERIFIED)["rows"]
    old = read(base/first.prior.collect.ROOT/"verified.json",first.collect.TRAIN)["rows"]
    order = read(base/"assessment155/model/results.json",ORDER)["forecasts"]
    controls = read(base/"assessment142/train/verified.json",stock.TRAIN)["rows"]
    level = {r["seed"]:r for r in old}
    original = {r["seed"]:r for r in controls}
    extras = {(r["seed"],r["n"]):r for r in data["rows"]}
    cores,gifts = replay.shield.families(),first.gifts()
    samples,inputs,paths = [],{},{}
    for t,ref,item in zip(tasks,fund,plan["tasks"],strict=True):
        q = t["q"]
        seed = q["seed"]
        require(seed==item["seed"] and seed not in paths,"Duplicate start")
        obs = observations(folder/str(seed),t,cores,gifts)
        steps = paths[seed] = reconstruct(t,item["routes"],level[seed],ref,extras)
        require(all(steps["original"][k]==original[seed][k] for k in ("win","hid","hcl")),"Original drift")
        samples.append(dict(seed=seed,cohort=q["cohort"],steps=labels(obs,steps)))
        inputs[seed] = obs,q
    require(len(inputs)==391 and len(extras)==220 and len(original)==len(controls)==1200
            and sum(len(r["steps"]) for r in samples)==532,"Incomplete credit assignment")
    folds = {k:policy.train(samples,k) for k in policy.GROUPS}
    deps = [Path(__file__),Path(policy.__file__),Path(policy.prior.__file__),Path(policy.level.__file__),
            Path(__file__).with_name("ark_move_policy.py"),Path(__file__).with_name("desktop_clock.py")]
    model = dict(**FLAGS,full=policy.train(samples),folds=folds,archive=VERIFIED,
                 scripts={p.name:digest(p) for p in deps})
    forecasts = {s:forecast(folds[q["cohort"]],obs,q["base"],order[str(s)]["choices"]["pc"])
                 for s,(obs,q) in inputs.items()}
    result = reports(controls,paths,forecasts)
    dst = root.parent/"model"
    if save:
        dst.mkdir(exist_ok=False)
    pin = seal(dst/"model.json",model,save)
    record = dict(**FLAGS,model=pin,synthetic=True,promotion=False,summary=result,
                  teams={g:reports(controls,paths,forecasts,g) for g in policy.GROUPS},
                  holdout="entire team at a time",forecasts={str(k):v for k,v in forecasts.items()})
    print(pin,seal(dst/"results.json",record,save))
    display(result)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    experiment(args.base.resolve(),args.save)
