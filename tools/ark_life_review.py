"""Replay execution costs and check whether a captured preparation quote can back an observation."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_life_dev as dev
from ark_life_dev import audit, digest, expansion, fit, policy, read, require
from ark_policy import Evidence, number

FAULTS = ("low","late","missingDuration","wrongSlot","notOwner","outstanding","sale","unknownSale",
          "unverified","stale","staleClock","timeNaN","conflict","noTime","changedFunds")


def frame(row,*,command,game,device,mode,stage,rnd,gold,level,expected):
    """Return verified common OCR values only. Additional unit evidence is still required."""
    try:
        sample = row["prepEvidence"]
        require(type(command) is str and command and type(game) is int and device in ("pc","adb")
                and type(rnd) is type(gold) is type(level) is int and mode in ("mode_multi_abyss","mode_multi_funny")
                and type(stage) is str and stage and 1<=rnd<=15 and 1<=level<=6 and gold>=0,
                "Missing session")
        fixed = dict(version=1,source="Screen.ReadPreparation",commandId=command,game=game,device=device,
                     modeId=mode,stageId=stage,round=rnd,funds=gold,level=level)
        require(row["commandId"]==command and type(row["round"]) is int and row["round"]==rnd
                and row["decision"]=="prep" and all(type(sample[k]) is type(v) and sample[k]==v
                for k,v in fixed.items()),"Stale receipt")
        secs,age = sample["seconds"],sample["readAgeMs"]
        require(type(secs) is int and 0<secs<=215 and number(age) and 0<=age<1000,"Stale read")
        scores = [sample[k] for k in ("roundScore","secondsScore","fundsScore")]
        slots = sample["slots"]
        require(len(expected)==len(slots) and 1<=len(slots)<=6,"Incomplete shop")
        for i,(identity,cell) in enumerate(zip(expected,slots)):
            require(type(cell["slot"]) is int and cell["slot"]==i,"Different slot")
            if identity is None:
                require(cell["sold"] is True and cell["source"]=="Screen.ShopSold","Unverified empty slot")
            else:
                kind,code,price = identity
                require(kind in ("item","chess") and type(price) is int and price>=0 and type(code) is str
                        and code and cell["sold"] is False and cell["kind"]==kind and cell["id"]==code
                        and type(cell["price"]) is int and cell["price"]==price and
                        cell["source"] in ("Shop.Face","Screen.ShopCardName"),"Wrong offer")
                scores.append(cell["priceScore"])
            scores.append(cell["score"])
        require(all(number(v) and .95<=v<=1. for v in scores),"Insufficient confidence")
        return dict(confidence=min(scores),seconds=secs,age=age/1000)
    except (TypeError,KeyError,ValueError,IndexError,ArithmeticError):
        return None


def tests(o):
    # All durations and confidence inputs in this replay are deliberately synthetic.
    def case(conf=1.,time=1.,verified=True,conflict=False,**opts):
        ev = {c["index"]:Evidence(conf,time,verified,conflict=conflict) for c in o["choices"]}
        return dict(dict(reread=o,own=True,settled=True,pendingSale=False,seconds=26,reserve=6,
                         evidence=ev,frameAge=.1),**opts)
    return dict(clear=case(),tight=case(seconds=8),light=case(.96),both=case(.96,seconds=8),
                low=case(.949),late=case(time=19.9),missingDuration=case(time=None),
                wrongSlot=case(reread=dict(o,choices=[])),notOwner=case(own=False),
                outstanding=case(settled=False),sale=case(pendingSale=True),unknownSale=case(pendingSale=None),
                unverified=case(verified=False),stale=case(frameAge=1.),staleClock=case(frameAge=None),
                timeNaN=case(seconds=float("nan")),conflict=case(conflict=True),noTime=case(seconds=None),
                changedFunds=case(reread=dict(o,gold=o["gold"]+1)))


def run(batch,save,bench):
    model = fit.load_model(batch)
    folder = batch/"development"
    plan = read(folder/"forecast.json")
    require(plan["model"]==digest(batch/"model.json") and plan["script"]==digest(Path(dev.__file__)),
            "Changed development forecast")
    rows,points = [],[]
    for q,p in zip(plan["tasks"],plan["forecasts"],strict=True):
        o = policy.observation(q)
        audit.match(policy.choose(model,o),p["prediction"],"Changed choice")
        opts = tests(o)
        results = {k:policy.advise(model,o,**v) for k,v in opts.items()}
        require(all(results[k]["decision"]!="review" for k in FAULTS),"Unsafe recommendation")
        points.append((o,opts["clear"]))
        rows.append(dict(seed=q["seed"],results=results))
    counts = {k:dict(Counter(r["results"][k]["decision"] for r in rows)) for k in rows[0]["results"]}
    report = dict(forecast=digest(folder/"forecast.json"),synthetic=True,verifiedLive=False,
                  deviceInputs=0,rows=rows,counts=counts)
    expansion.seal(folder/"risk.json",report,"launch" if save else "verify")
    print(counts)
    if bench:
        times = []
        for _ in range(20):
            for obs,opts in points:
                start = perf_counter_ns()
                policy.advise(model,obs,**opts)
                times.append(perf_counter_ns()-start)
        times.sort()
        print("Scoring and checks only, wall ns",len(times),times[len(times)//2],times[(95*len(times)-1)//100])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("batch",type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--bench",action="store_true")
    a = cli.parse_args()
    run(a.batch.resolve(),a.save,a.bench)
