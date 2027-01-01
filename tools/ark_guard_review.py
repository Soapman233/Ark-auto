"""Offline replay only. Combine original decisions with one-frame evidence without authorizing input."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
from time import perf_counter_ns
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_guard_fit import audit, digest, expansion, read, require, value
from ark_life_review import frame
from ark_policy import Evidence

# Synthetic execution costs are deliberately separate from the simulator and recognition timings.
COST = {"refresh":1.,"buy":1.7,"safe-buy":1.7,"safe-refresh":1.,"deploy":3.5}
FAULTS = ("changed","spectating","uncertain","expired","late","unmeasured","pending",
          "sale","unknownSale","budget","deadline","stale","conflict","unverified","invalid")


def inspect(pick, row, metadata, *, own, settled, pendingSale, same, reserve, duration, identity):
    """All fields including expected geometry must come from an independent re-read.
    This function can only return a review status. Fixed prices have no visual score.
    """
    try:
        proof = frame(row,**metadata)
        if proof is None:
            return "recheck"
        for slot in row["prepEvidence"]["slots"]:
            if slot.get("identityConflict") is not None:
                return "recheck"
            if slot["sold"] is False and slot.get("priceSource")!="Screen.ShopCardPrice":
                return "recheck"
        return value.review(pick,own=own,same=same,settled=settled,pendingSale=pendingSale,
                            seconds=proof["seconds"],age=proof["age"],reserve=reserve,
                            evidence=Evidence(proof["confidence"],duration,identity))
    except (TypeError,KeyError,IndexError,ValueError,ArithmeticError):
        return "recheck"


def scenarios(pick):
    def options(score=1.,identity=True,conflict=False,duration=COST[pick["plan"]],**kwargs):
        return dict(dict(own=True,same=True,settled=True,pendingSale=False,seconds=26,
                    reserve=6,age=.1,evidence=Evidence(score,duration,identity,conflict=conflict)),**kwargs)
    return dict(clear=options(),tight=options(seconds=9),light=options(.96),both=options(.96,seconds=9),
                changed=options(same=False),spectating=options(own=False),uncertain=options(.9499),
                expired=options(seconds=None),late=options(seconds=7),unmeasured=options(duration=None),
                pending=options(settled=False),sale=options(pendingSale=True),unknownSale=options(pendingSale=None),
                budget=options(reserve=26),deadline=options(duration=19.9),stale=options(age=1),
                conflict=options(conflict=True),unverified=options(identity=False),invalid=options(float("nan")))


def replay(batch,save,bench):
    frozen = read(batch/"forecast.json")
    model = read(batch/"model.json")
    require(frozen["weights"]==digest(batch/"model.json") and model["data"]==digest(batch/"verified.json")
            and model["sources"][Path(value.__file__).name]==digest(Path(value.__file__)),
            "Unbound forecast")
    counts = {}
    rows = []
    cases = []
    for q,pick in zip(frozen["control"]["tasks"],frozen["forecast"],strict=True):
        audit.match(dict(seed=q["seed"],**value.choose(model,q)),pick,"Unexpected plan")
        options = scenarios(pick)
        results = {name:value.review(pick,**args) for name,args in options.items()}
        require(all(results[k]!="review" for k in FAULTS),"Unsafe review")
        for name,result in results.items():
            counts.setdefault(name,Counter())[result] += 1
        rows.append(dict(seed=q["seed"],results=results))
        cases.append((q,options["clear"]))
    report = dict(forecast=digest(batch/"forecast.json"),input="synthetic",verifiedLive=False,
                  deviceInputs=0,counts={k:dict(v) for k,v in counts.items()},rows=rows)
    expansion.seal(batch/"risk.json",report,"launch" if save else "verify")
    print({k:counts[k] for k in ("clear","tight","light","both")},len(FAULTS)*len(rows))
    if bench:
        times = []
        for _ in range(10):
            for q,options in cases:
                start = perf_counter_ns()
                value.review(value.choose(model,q),**options)
                times.append(perf_counter_ns()-start)
        times.sort()
        print("Scoring and synthetic check, ns",len(times),times[len(times)//2],times[(95*len(times)-1)//100])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("batch",type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--bench",action="store_true")
    a = cli.parse_args()
    replay(a.batch.resolve(),a.save,a.bench)
