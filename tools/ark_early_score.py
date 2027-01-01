"""Score the registered early-game trial only after every candidate has finished."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_early_duel as duel
import ark_swap_review as review
from ark_early_duel import audit, branch, digest, expansion, fit, point, read, require

FROZEN = "a7694cf159d0cc3d7f93077bb172e47d992d8d1e09ab1c4fa1ec532c7bcf7bf8"


def outcome(folder,seed):
    # R14 for seat zero only. Other participants' overflow cleanup does not
    # establish, or invalidate, a held card on this seat.
    import json
    board = review.fit.board
    data = read(folder/"games.json")
    _,final = branch.team(data["games"],seed)
    games = board._index(read(folder/"plan.json"),data["games"])
    vocab,cores = board._vocabulary()
    seat = games[seed,board.BAND]
    require(seat["real"]["coop"]["seat"]==0,"Wrong seat")
    seen = []
    names = None
    totals = dict(steps=0,sales=0)
    with (folder/"boards.jsonl").open(encoding="utf-8-sig") as stream:
        for line in stream:
            record = json.loads(line)
            s,us = record["q"]["st"],record["q"]["us"]
            if s["band"]!=board.BAND:
                continue
            r = s["round"]
            require(s["seed"]==seed and r==len(seen)+1,"Missing board")
            seen.append(r)
            if r in point.ROUNDS:
                require(type(us["steps"]) is int and type(us["sells"]) is int and
                        0<=us["sells"]<=us["steps"]<=160,"Invalid economics")
                totals["steps"] += us["steps"]
                totals["sales"] += us["sells"]
            if r==14:
                _,names = board._frame(s,record["a"],seat["real"],set(vocab),cores)
    require(len(seen)==len(seat["real"]["lp"]) and (names is None)==(len(seen)<14),
            "Missing seat preparation")
    return dict(final,core=names,count=None if names is None else len(names),**totals)


def check(root,plan,g,row):
    import numpy as np
    s = g["seed"]
    q,arm = row["q"],row["arm"]
    require(row["seed"]==s and (q is not None or arm=="refresh"),"Wrong opening")
    src,base,dst,spec,label = duel.specs(root,plan,g,q,arm)
    bands = base["settings"]["ECON_COOP_BANDS"].split(",")
    mark = label["plan"] if label else None
    for folder,expected,change in ((src,base,None),(dst,spec,label)):
        audit.match(read(folder/"plan.json"),expected,"Wrong configuration")
        audit.check_log(folder,1,change)
    orig,x = audit.trajectory(src,[s],bands,np)
    trial,y = audit.trajectory(dst,[s],bands,np,plan=mark)
    if label:
        audit.confirm_prefix(x[s][1],y[s][1],mark)
        audit.check_peers(orig,trial,orig.games,trial.games,q["round"])
        audit.match(point.first(dst),point.first(src),"Changed pre-action observation")
    else:
        audit.match(review.previous.game_states(orig.games),review.previous.game_states(trial.games),
                    "Unchanged game drift")
        for name in review.BINARY:
            require(digest(src/name)==digest(dst/name),"Different unchanged tensor "+name)
    before,after = outcome(src,s),outcome(dst,s)
    if not label:
        audit.match(before,after,"Equal actions changed settlement")
    return dict(seed=s,cohort=g["cohort"],eligible=q is not None,changed=bool(label),
                arm=arm,original=before,candidate=after)


def summarize(rows):
    require(len(rows)==duel.PER_TEAM*5 and len({r["seed"] for r in rows})==len(rows),
            "Not the full trial")
    metrics = review.metrics(rows)
    teams = {t:review.metrics([r for r in rows if r["cohort"]==t]) for t in branch.ref.COHORTS}
    require(all(r["openings"]==duel.PER_TEAM for r in teams.values()),"Unbalanced cohorts")
    clear = metrics["hcl"]
    passed = (metrics["changed"]>0 and clear["gains"]>clear["losses"] and clear["lower95"]>0
              and metrics["win"]["delta"]>=0 and metrics["hid"]["delta"]>=0)
    usage = {arm:{k:sum(r[arm][k] for r in rows) for k in ("steps","sales")}
             for arm in ("original","candidate")}
    return dict(paired=metrics,teams=teams,usageR10R11=usage,offline=True,independent=True,
                superiority=passed,verifiedLive=False,releaseAllowed=False,deviceInputs=0)


def run(source,batch,save,jobs):
    folder = batch/"independent"
    plan = duel.freeze(source,batch)
    require(digest(folder/"frozen.json")==FROZEN,"Changed trial")
    audit.match(read(folder/"frozen.json"),plan,"Wrong evaluation")
    expected = {str(g["seed"]) for g in plan["groups"]}
    for name in ("original","candidate"):
        require({p.parent.name for p in (folder/name).glob("*/games.json")}==expected,"Incomplete arm")
    fixed = duel.forecast(folder,plan,read(batch/"early-model.json"))
    audit.match(read(folder/"forecast.json"),fixed,"Different predictions")
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        pairs = zip(plan["groups"],fixed["rows"],strict=True)
        results = list(pool.map(lambda pair:check(folder,plan,*pair),pairs))
    report = dict(summarize(results),plan=FROZEN,forecast=digest(folder/"forecast.json"),
                  verifier=digest(Path(__file__)))
    for name,value in (("pairs",results),("score",report)):
        expansion.seal(folder/(name+".json"),value,"launch" if save else "verify")
    print(report["paired"],report["usageR10R11"],report["superiority"])
    return report


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("batch",type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    args = cli.parse_args()
    run(args.source.resolve(),args.batch.resolve(),args.save,args.jobs)
