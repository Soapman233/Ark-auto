"""Replay clock, recognition and sale faults at the frozen development opportunities."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_early_dev as dev
from ark_early_dev import audit, branch, digest, fit, policy, read, require

FAULTS = ("late","spent","noDuration","unreadable","otherSeat","noReceipt","salePending",
          "saleUnknown","slotDrift","cardConflict","noIdentity","clockNaN","badConfidence")


def cases(o):
    binding = tuple(o[k] for k in policy.BIND)
    def experiment(conf=1.,seconds=1.,verified=True,conflict=False,**changed):
        evidence = {k:policy.Evidence(conf,seconds,verified,conflict=conflict) for k in ("buy","end")}
        return dict(dict(own=True,settled=True,sale_pending=False,shelf=binding,protected=True,
                         evidence=evidence,remaining=26.,reserve=6.),**changed)
    return dict(clear=experiment(),uncertain=experiment(.96),tight=experiment(remaining=8.),
                both=experiment(.96,remaining=8.),late=experiment(seconds=20.),spent=experiment(remaining=6.),
                noDuration=experiment(seconds=None),unreadable=experiment(.94),otherSeat=experiment(own=False),
                noReceipt=experiment(settled=False),salePending=experiment(sale_pending=True),
                saleUnknown=experiment(sale_pending=None),slotDrift=experiment(shelf=((binding[0]+1)%8,*binding[1:])),
                cardConflict=experiment(conflict=True),noIdentity=experiment(verified=False),
                clockNaN=experiment(remaining=float("nan")),badConfidence=experiment(conf=1.01))


def evaluate(root,mode,bench):
    out = root/"development"
    forecast = read(out/"forecast.json")
    model = read(root/"early-model.json")
    require(model["sources"]==fit.sources(root) and forecast["weights"]==digest(root/"early-model.json")
            and forecast["code"]==digest(Path(dev.__file__)),"Changed forecast")
    rows = []
    for q,d in zip(forecast["tasks"],forecast["picks"],strict=True):
        obs = policy.observation(q)
        audit.match(policy.choose(model,obs),d,"Decision drift")
        results = {k:policy.advise(model,obs,**conditions) for k,conditions in cases(obs).items()}
        require(all(results[k]["decision"]!="review" for k in FAULTS),"Unblocked input")
        rows.append(dict(seed=q["seed"],arm=d["arm"],results=results))
    counts = {k:dict(Counter(r["results"][k]["decision"] for r in rows)) for k in rows[0]["results"]}
    record = dict(observations=len(rows),faults=list(FAULTS),counts=counts,rows=rows,
                  forecast=digest(out/"forecast.json"),syntheticEvidence=True,deviceInputs=0,verifiedLive=False)
    fit.expansion.seal(out/"risk.json",record,mode)
    print(counts)
    if bench:
        observations = [policy.observation(q) for q in forecast["tasks"]]
        tests = [(o,cases(o)["clear"]) for o in observations]
        costs = []
        for _ in range(20):
            for obs,opts in tests:
                start = perf_counter_ns()
                policy.advise(model,obs,**opts)
                costs.append(perf_counter_ns()-start)
        costs.sort()
        print("advisory CPU path only, wall ns",len(costs),costs[len(costs)//2],costs[(95*len(costs)-1)//100])
    return record


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("batch",type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--bench",action="store_true")
    args = cli.parse_args()
    evaluate(args.batch.resolve(),"launch" if args.save else "verify",args.bench)
