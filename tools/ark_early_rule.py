"""Secondary ablation, always end the first eligible economy phase. No tuning or model selection."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_early_score as score
from ark_early_score import audit, branch, digest, duel, expansion, read, require, review


def rule_rows(data,extra):
    comparison = []
    for r in data:
        same = not r["eligible"] or r["arm"]=="end"
        alt = r["candidate"] if same else extra[r["seed"]]
        comparison.append(dict(seed=r["seed"],cohort=r["cohort"],eligible=r["eligible"],
                               changed=not same,original=alt,candidate=r["candidate"]))
    require(len(extra)==sum(r["changed"] for r in comparison),"Wrong rule coverage")
    return comparison


def run(source,batch,mode,jobs):
    root = batch/"independent"
    plan = duel.freeze(source,batch)
    require(digest(root/"frozen.json")==score.FROZEN,"Expected the registered trial")
    audit.match(plan,read(root/"frozen.json"),"Trial changed")
    fixed = duel.forecast(root,plan,read(batch/"early-model.json"))
    audit.match(fixed,read(root/"forecast.json"),"Forecast changed")
    pending = [r for r in fixed["rows"] if r["q"] and r["arm"]!="end"]
    out = root/"ablation"
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    record = dict(weight=duel.WEIGHTS,primary=score.FROZEN,policy=["always-end-if-eligible","end-if-first-opportunity-is-R11"],
                  role="secondary",forecast=digest(root/"forecast.json"),script=digest(Path(__file__)),
                  seeds=[r["seed"] for r in pending])
    expansion.seal(out/"frozen.json",record,mode)
    exe,sha = audit.offline_engine()
    require(sha==plan["challenger"],"Wrong ablation engine")
    def one(r):
        s,q = r["seed"],r["q"]
        home = root/"original"/str(s)
        result = duel.early.evaluate(home,out,q,q["end"],exe,sha,mode)
        outcome = score.outcome(out/duel.early.bound(q,"end"),s)
        require(all(outcome[k]==v for k,v in result["alternative"].items()),"Rule result drift")
        return s,outcome
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        extra = dict(pool.map(one,pending))
    frozen = read(root/"pairs.json")
    require([r["seed"] for r in frozen]==[r["seed"] for r in fixed["rows"]]
            and all(a["arm"]==b["arm"] and a["eligible"]==(b["q"] is not None)
                    for a,b in zip(frozen,fixed["rows"])),"Unequal prediction set")
    audit.match(score.summarize(frozen)["paired"],read(root/"score.json")["paired"],"Changed trial results")
    rows = rule_rows(frozen,extra)
    late = []
    for comp,base,pred in zip(rows,frozen,fixed["rows"],strict=True):
        r11 = pred["q"] is not None and pred["q"]["round"]==11
        original = comp["original"] if r11 else base["original"]
        late.append(dict(comp,original=original,changed=base["arm"]!=("end" if r11 else "refresh")))
    data = dict(ruleToLearned=review.metrics(rows),lateToLearned=review.metrics(late),
                lateUsage={k:sum(r["original"][k] for r in late) for k in ("steps","sales")},
                secondary=True,deviceInputs=0,verifiedLive=False,
                operations={a:{k:sum(r[a][k] for r in rows) for k in ("steps","sales")}
                            for a in ("original","candidate")},rows=rows)
    expansion.seal(out/"comparison.json",data,mode)
    print(data["ruleToLearned"],data["operations"])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("batch",type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    args = cli.parse_args()
    run(args.source.resolve(),args.batch.resolve(),
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
