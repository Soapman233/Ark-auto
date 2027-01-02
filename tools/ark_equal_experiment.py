"""Leave one team composition out within training, keeping every opening in the denominator."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_equal_audit as audit
import ark_equal_features as features
import ark_equal_policy as policy
import ark_equal_risk as risk
import ark_move_policy
from ark_equal_audit import collect, guard, require, digest, read, seal
from ark_equal_policy import FLAGS, GROUPS, RULE, INPUTS

ARMS = ("original","direct","bond","raw","supported","protected","emulator","low","deadline","unresolved")


def inputs(home,q):
    """Validate both the pre-transaction stock and the chosen card before any outcome is read."""
    tokens = collect.offer._inputs(home,q["step"])[0]
    if audit.overflow_count(tokens):
        return None
    return features.features(home,q)


def observations(batch,out,frozen):
    result = []
    for q in frozen["tasks"]:
        row = inputs(batch/"train"/str(q["seed"]),q)
        result.append(dict(seed=q["seed"],x=row))
    return result


def gates(q,x):
    views = {name:risk.scenario(q,device="adb" if name=="emulator" else "pc") for name in
             ("protected","emulator","low","deadline","unresolved")}
    views["low"]["scores"] = dict.fromkeys(risk.SCORES,.95)
    views["deadline"].update(initialMs=59000,elapsedMs=1000,hudMs=58000)
    views["unresolved"]["unresolvedSale"] = True
    out = {}
    for key,v in views.items():
        v["deployed"] = int(x[INPUTS.index("deployed")])
        decision = risk.assess(q,v)
        if q["room"]<RULE["reserveSlots"] and decision["status"]=="eligible":
            decision = dict(decision,status="rejected",reason="lastSlot")
        out[key] = decision
    return out


def compare(model,q,x):
    """No team, opening, game result or held-out label is consumed by prediction."""
    guardrails = gates(q,x)
    scores = policy.predict(model,x)
    selected = {k:policy.select(scores,v) for k,v in guardrails.items()}
    primary = guardrails["protected"]
    evidence = policy.select(scores,dict(primary,cost=0.))["change"]
    changes = dict(original=False,direct=True,bond=x[INPUTS.index("bondDelta")]>0,
                   raw=bool(scores and scores["delta"]>0),supported=evidence,
                   **{k:d["change"] for k,d in selected.items()})
    require(tuple(changes)==ARMS and not changes["deadline"] and not changes["unresolved"],
            "Stopped or late mandatory hold changed")
    return dict(changes=changes,scores=scores,checks=selected)


def join(frozen,observed,labels,baseline):
    original = {r["seed"]:r for r in baseline["rows"]}
    require(len(original)==len(baseline["rows"])==frozen["openings"] and
            all(not v["fallback"] for v in original.values()),"Unexpected originals")
    examples = []
    for q,x,row in zip(frozen["tasks"],observed,labels["rows"],strict=True):
        seed = q["seed"]
        require(row["seed"]==seed==x["seed"] and q["cohort"]==row["cohort"]==original[seed]["cohort"]
                and row["inventoryConflict"] is (x["x"] is None),"Unbound decision or inventory")
        require(all(row["original"][k] is original[seed][k] for k in ("win","hid","hcl")),
                "Changed control outcome")
        if row["fallback"] or row["inventoryConflict"]:
            require("effects" not in row,"Quarantine used as a label")
            continue
        effects = audit.effects(row["original"],row["changed"])
        require(effects==row["effects"],"Inconsistent targets")
        examples.append(dict(seed=seed,cohort=row["cohort"],x=x["x"],effects=effects))
    return examples


def measures(forecasts,labels,base,arm,team=None):
    results = {r["seed"]:r for r in labels["rows"] if "effects" in r}
    subset = {s for s,p in forecasts.items() if p["changes"][arm]}
    require(set(results)==set(forecasts) and len(results)==len(forecasts),"Missing held-out estimate")
    n = Counter()
    for g in base["rows"]:
        if team is not None and team!=g["cohort"]:
            continue
        s = g["seed"]
        n["openings"]+=1
        if s in results:
            n["eligible"]+=1
            n["changed"]+=int(s in subset)
            row = results[s]["changed" if s in subset else "original"]
            buy = row["buy"]
            n.update(sold=int(buy["sold"]),last=len(buy["lastCoreSales"]),end=int(buy["final"]),
                     fielded=int(buy["fielded"]),kept=int(buy["kept"]),steps=row["steps"],
                     cores14=row["cores14"],full14=int(row["full14"]),alive14=int(row["alive14"]))
        else:
            row = g
        for key in ("hcl","win","hid"):
            n[key]+=int(row[key])
            n[key+"Gain"]+=int(row[key] and not g[key])
            n[key+"Loss"]+=int(g[key] and not row[key])
    return dict(n)


def train(batch,out,pin,save):
    frozen = read(out/"frozen.json",audit.PLAN)
    observed = observations(batch,out,frozen)
    labels = read(out/"verified.json",pin)
    base = read(batch/"train"/"verified.json",collect.TRAIN)
    require(labels["plan"]==audit.PLAN and all(labels[k] is v for k,v in FLAGS.items())
            and labels["sources"][Path(audit.__file__).name]==digest(Path(audit.__file__)),
            "Unsupported training report")
    rows = join(frozen,observed,labels,base)
    models = {team:policy.ensemble(rows,team) for team in GROUPS}
    code = [Path(x.__file__) for x in (policy,features,risk,ark_move_policy,collect.offer)]+[Path(__file__)]
    data = dict(**FLAGS,primary="protected",plan=audit.PLAN,labels=pin,source=collect.TRAIN,
                synthetic=True,sources={x.name:digest(x) for x in code},groups=models,
                full=policy.ensemble(rows),inputs=list(INPUTS),arms=list(ARMS))
    model_pin = seal(out/"models.json",data,save)
    tasks = {t["seed"]:t for t in frozen["tasks"]}
    pred = {}
    for r in rows:
        s = r["seed"]
        view = {k:v for k,v in tasks[s].items() if k not in ("seed","cohort","block")}
        pred[s] = compare(models[r["cohort"]],view,r["x"])
    pred_pin = seal(out/"held-teams.json",dict(**FLAGS,model=model_pin,forecasts=pred),save)
    def metrics(group=None):
        return {k:measures(pred,labels,base,k,group) for k in ARMS}
    reasons = Counter(row["checks"]["protected"]["reason"] for row in pred.values())
    summary = dict(**FLAGS,predictions=pred_pin,synthetic=True,results=metrics(),reasons=reasons,
                   teams={g:metrics(g) for g in GROUPS},eligible=len(rows))
    score = seal(out/"scores.json",summary,save)
    print("model",model_pin,"\nheld teams",pred_pin,"\nscore",score,"\nreasons",reasons)
    for k,v in summary["results"].items():
        print(k,*(name+"="+str(v[name]) for name in ("changed","win","hid","hcl","hclGain","hclLoss",
                                                       "sold","last","end","cores14","full14")))


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("batch",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--verified",required=True)
    parser.add_argument("--save",action="store_true")
    args = parser.parse_args()
    train(args.batch.resolve(),args.out.resolve(),args.verified,args.save)
