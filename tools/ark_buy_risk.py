"""Vary only execution evidence at frozen development decisions. Never operate a game."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_buy_value import advise, choose, Evidence
from ark_buy_fit import audit,branch,digest,read,require

BLOCKS = ("low","identity","missingTime","timeout","reserve","unsettled","sale","stale","otherTurn")


def cases(obs):
    slot,code,price,gold,room = [obs[k] for k in ("slot","code","price","gold","room")]
    def test(conf=1.,duration=1.,verified=True,**kwargs):
        evidence = {name:Evidence(conf,duration,verified) for name in ("refresh","end","buy")}
        options = dict(shelf=(slot,code,price,gold,room),own=True,settled=True,sale_free=True,
                       remaining=26.,reserve=6.,evidence=evidence)
        return dict(options,**kwargs)
    return dict(clear=test(),lessCertain=test(.96),tight=test(remaining=8.),both=test(.96,remaining=8.),
                low=test(.94),identity=test(verified=False),missingTime=test(duration=None),
                timeout=test(duration=20.),reserve=test(remaining=6.),unsettled=test(settled=False),
                sale=test(sale_free=False),stale=test(shelf=(slot,code+1,price,gold,room)),otherTurn=test(own=False))


def evaluate(root,save):
    folder = root/"development"
    forecast = read(folder/"forecast.json")
    model = read(root/"value.json")
    report = read(folder/"report.json")
    require(forecast["weights"]==digest(root/"value.json") and report["forecast"]==digest(folder/"forecast.json")
            and report["cases"]==digest(folder/"cases.json"),"Changed development inputs")
    rows = []
    for row in read(folder/"cases.json"):
        obs,s = row["obs"],row["seed"]
        plan = forecast["decisions"][str(s)]
        audit.match(choose(model,obs),plan,"Prediction drift")
        results = {k:advise(model,obs,**v) for k,v in cases(obs).items()}
        require(all(results[k]["decision"]!="review" for k in BLOCKS),"Unsafe review")
        rows.append(dict(seed=s,proposed=plan["arm"],checks=results))
    require(len(rows)==len(forecast["tasks"]) and rows,"Missing development points")
    totals = {key:dict(Counter(row["checks"][key]["decision"] for row in rows))
              for key in rows[0]["checks"]}
    record = dict(model=forecast["weights"],report=digest(folder/"report.json"),
                  syntheticEvidence=True,deviceInputs=0,verifiedLive=False,checks=totals,rows=rows)
    path = folder/"risk.json"
    if save:
        branch.save(path,record)
    audit.match(read(path),record,"Risk test changed")
    print(totals)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("--save",action="store_true")
    a = cli.parse_args()
    evaluate(a.root.resolve(),a.save)
