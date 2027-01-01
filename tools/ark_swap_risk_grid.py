"""Stress-test a frozen offline recommendation using synthetic visual and clock evidence."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_swap_cost_dev as dev
from ark_swap_cost import Evidence, advise, choose
from ark_swap_complete import audit,branch,digest,read,require


def grid(uids):
    common=dict(own=True,remaining=28,reserve=8,sale_free=True,rewards_clear=True,
                verified_uids=uids,evidence=Evidence(1.,3.,True))
    for name,patch in (
            ("clear",{}),("lessCertain",dict(evidence=Evidence(.96,3.,True))),
            ("tight",dict(remaining=12)),("both",dict(remaining=12,evidence=Evidence(.96,3.,True))),
            ("lowConfidence",dict(evidence=Evidence(.94,3.,True))),("deadline",dict(remaining=11)),
            ("reserve",dict(remaining=8)),("unknownLatency",dict(evidence=Evidence(1.,None,True))),
            ("sale",dict(sale_free=None)),("reward",dict(rewards_clear=False)),
            ("changed",dict(verified_uids=uids[::-1])),("turn",dict(own=False))):
        yield name,dict(common,**patch)


def evaluate(source,prior,latest,root,save):
    frozen=dev.forecast(source,prior,latest,root)
    audit.match(read(root/"compare/forecast.json"),frozen,"Changed frozen choices")
    model=read(root/"cost-model.json")
    records={g["seed"]:g["sample"] for g in
             map(json.loads,(root/"dev/desktop.jsonl").read_bytes().splitlines())}
    totals={name:Counter() for name,_ in grid((1,2))}
    rows=[]
    for g in frozen["cases"]:
        seed=g["seed"]
        idx=g["arms"]["cost"]
        if not idx:
            continue
        obs=dev.fit.snapshot.bind(prior/"development"/str(seed),seed,records[seed])
        require(choose(model,obs)["index"]==idx,"Different original decision")
        target=obs["options"][idx]
        ids=target["incoming"]["uid"],target["outgoing"]["uid"]
        results={}
        for name,kw in grid(ids):
            answer=advise(model,obs,**kw)
            results[name]=answer
            if answer["decision"]=="review":
                require(name in ("clear","lessCertain","tight","both") and answer["index"]==idx,
                        "Accepted a blocked observation or a different identity")
            totals[name][answer.get("reason","review")]+=1
        rows.append(dict(seed=seed,index=idx,results=results))
    report=dict(script=digest(Path(__file__)),forecast=digest(root/"compare/forecast.json"),
                cases=len(frozen["cases"]),proposals=len(rows),results=rows,
                totals={k:dict(v) for k,v in totals.items()},syntheticEvidence=True,
                verifiedLive=False,offline=True,deviceInputs=0)
    out=root/"risk-grid.json"
    if save:
        require(not out.exists(),"Existing evidence")
        branch.save(out,report)
    audit.match(read(out),report,"Different evidence")
    print(len(rows),report["totals"])


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","prior","latest","root"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--save",action="store_true")
    a=cli.parse_args()
    evaluate(a.source.resolve(),a.prior.resolve(),a.latest.resolve(),a.root.resolve(),a.save)
