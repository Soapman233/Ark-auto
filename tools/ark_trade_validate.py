"""Freeze decisions before playing target actions on the previous 100 development controls."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from alpha040_branch import save
from alpha040_lineups import digest, read, require
import ark_pair_audit as audit
import ark_trade_value as value
import ark_trade_trial as trial
import ark_followup_validate as validation

CONTEXTS = "5c3912f58b33112329d41018c180dc3fa5a9b9e158624020ecb79e2201a9d065"
POLICIES = ("observe","raw","merge","guarded")


def forecast(source,selection,controls,model):
    net = read(model)
    require(net["algorithm"]==digest(Path(value.__file__)) and len(net["reports"])==2,
            "Unexpected model")
    # Reuse only first-step contexts, which will be independently rederived
    # from engine tensors when scoring. The selector never receives these rows.
    archive = controls.parent/"report.json"
    require(digest(archive)==CONTEXTS,"Wrong archived opening contexts")
    cases = trial.freeze(source,selection,controls,"development",trial.build(verify=True))
    rows = []
    for group,record in zip(cases["cases"],read(archive)["rows"],strict=True):
        require(group["seed"]==record["seed"] and group["cohort"]==record["cohort"],"Wrong opening")
        state = group["state"]
        context = record["details"].get("observe",{}).get("context")
        require((state is None)==(context is None),"Missing first sale")
        decision = value.rank(net,state,context)
        rows.append(dict(seed=group["seed"],state=state,context=context,decision=decision))
    return dict(model=digest(model),validator=digest(Path(__file__)),plan=cases,rows=rows,
                validationOnly=True,offline=True,deployed=False,verifiedLive=False,deviceInputs=0)


def policy_rows(rows):
    result = {}
    for k in POLICIES:
        data,counts = [],Counter()
        for row in rows:
            choice = row["choices"][k]
            a,b = row["observe"],row["observe"] if choice=="observe" else row["arms"][choice]
            counts[choice if choice in ("observe","field") else "buy"]+=1
            counts["changed"]+=int(b.get("changed",False))
            counts["upgradeDelta"] += (b.get("targets",{}).get("sameRoundFieldedUpgrades",0)
                                     -a.get("targets",{}).get("sameRoundFieldedUpgrades",0))
            data.append(dict(outcome=dict(observe=a["outcome"],learned=b["outcome"]),choice=dict(reason=k)))
        scores = validation.score(data)["scores"]
        result[k] = dict(counts=dict(counts),scores=scores)
    return result


def score(predictions,report):
    require(report["split"]=="development" and report["trainingOnly"] is False
            and report["deviceInputs"]==0 and report["verifiedLive"] is False
            and len(report["rows"])==100,"Not the complete development split")
    cases, quarantine = [],[]
    for p,r in zip(predictions["rows"],report["rows"],strict=True):
        for key in ("seed","context","state"):
            audit.match(p[key],r[key],"Changed decision prefix")
        d = p["decision"]
        matchable = set(r["arms"])
        require(matchable==set(d["scores"]) and all(d[k]=="observe" or d[k] in matchable
                for k in POLICIES[1:]),"Missing intervention")
        case = dict(r,choices=dict(observe="observe",**{k:d[k] for k in POLICIES[1:]}))
        cases.append(case)
        if any(x["layoutFallbacks"] for x in [r["observe"],*r["arms"].values()]):
            quarantine.append(r["seed"])
    clean = [c for c in cases if c["seed"] not in quarantine]
    return dict(qualified=len(clean),quarantined=quarantine,strict=policy_rows(clean),
                scheduled=policy_rows(cases),rows=cases)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for k in ("source","selection","controls","model","predictions"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--score",type=Path,nargs=2,metavar=("REPORT","OUT"))
    cli.add_argument("--pin")
    opt = cli.parse_args()
    source,selection,controls,model = (p.resolve() for p in (opt.source,opt.selection,opt.controls,opt.model))
    predictions = forecast(source,selection,controls,model)
    if not opt.score:
        require(not opt.pin and not opt.predictions.exists(),"Existing predictions")
        save(opt.predictions,predictions)
        print("Frozen",digest(opt.predictions))
    else:
        path,out = opt.score
        require(digest(opt.predictions)==opt.pin and not out.exists(),"Changed predictions")
        audit.match(read(opt.predictions),predictions,"Policy drift")
        report = read(path)
        require(digest(path.parent/"development/frozen.json")==report["plan"],"Wrong simulation")
        audit.match(read(path.parent/"development/frozen.json"),predictions["plan"],"Changed launch plan")
        result = score(predictions,report)
        save(out,dict(result,offline=True,deployed=False,verifiedLive=False,deviceInputs=0,
                      model=digest(model),validationOnly=True,forecast=opt.pin,report=digest(path)))
        print(digest(out),result["qualified"],result["quarantined"],result["strict"])
