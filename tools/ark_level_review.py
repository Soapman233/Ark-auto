"""Audit the separate development set including abstentions and score the frozen recommendation."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_level_replay as run
from ark_level_replay import trial,guard,stock,collect,replay,experiment,history,require,digest,seal,MATCH,audit

PREDICTIONS = "8a7eec93e79081b2bab40dbefbc82dae42d97772dd7282da6bb3bc8d1c5edf1c"


def check(root,plan,actors,group,task):
    import numpy as np
    seed = group["seed"]
    home = root/"control"/str(seed)
    status = history.check(home,actors["control"],plan,group)
    result = {k:status[k] for k in ("seed","cohort","win","hid","hcl","record","frames","settlement","fallback")}
    if not task:
        return result
    q = dict(**group,**task["point"])
    cores = replay.shield.families()
    normal,elite = replay.formation.catalog()[2][q["code"]]
    require(normal==q["code"] and elite!=normal,"Missing elite")
    step = q["step"]
    for side in sorted(run.SIDES,key=lambda k:k!=q["base"]):
        control = side==q["base"]
        dst = root/side/str(seed)
        spec = run.spec(root,plan,actors,q,side)
        MATCH(guard.read(dst/"plan.json"),spec,"Wrong simulator")
        label = None if control else collect.label(q)
        fallback = stock.check_launch(dst,label)
        bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
        trace,sections = guard.audit.trajectory(dst,[seed],bands,np,plan=label and label["plan"])
        game,steps = sections[seed]
        require(game["start"]==0 and game["real"]["coop"]["seat"]==0,"Wrong seat")
        replay.settlement(dst,trace.games)
        holds,ops,finish = audit.receipts(dst,seed)
        point = run.point
        MATCH(point.select(step,point._inputs(dst,step),cores),task["point"],"Different choice set")
        require(not holds and ops[step+1][0]["round"]==q["round"],"Unexpected follow-up")
        proof = audit.delivery(q,ops,side,elite,point._amount(point._inputs(dst,step+1)[1][0][3],6))
        team,score = guard.point.controls.branch.team(trace.games,seed)
        require(team[0]["band"]=="band_bonus","Wrong owner")
        before = {k:v for k,v in ops[step][0].items() if k!="act"}
        if control:
            replay.scout.same_inputs(dst,home,control=True)
            require(all(score[k] is status[k] for k in ("win","hid","hcl")),"Control drift")
            original,prefix,opening = trace,steps,before
        else:
            MATCH(before,opening,"Unmatched cash or cards")
            guard.audit.confirm_prefix(prefix,steps,collect.mark(q))
            guard.audit.check_peers(original,trace,original.games,trace.games,q["round"])
        rounds = replay.formation.verify(dst,q,trace,ops,finish,dict.fromkeys(ops,0),[],cores)
        info = audit.prior.describe(q,ops,finish,elite,cores)
        follow = [(json.loads(a["act"]),b) for i,(a,b) in ops.items()
                  if i>=step and a["round"]==q["round"] and b["ok"] is True]
        result[side] = dict(**score,**info,fallback=fallback,receipt=proof,
            leveled=any(a["kind"]=="level" for a,b in follow),overflow=any(b["overflow"] for a,b in follow),
            resold=any(a["kind"]=="sell" and a["uid"] in info["created"] for a,b in follow),
            cores14=rounds["14"].get("cores",0),log=digest(dst/"engine.log"),
            boards=digest(dst/"boards.jsonl"),games=digest(dst/"games.json"))
    return result


def review(base,jobs,save):
    root,plan,actors,tasks,pin = run.prepare(base,False)
    require(pin==PREDICTIONS and len(tasks)==189,"Changed decisions")
    index = {t["group"]["seed"]:t for t in tasks}
    groups = plan["groups"]
    require(len(index)==len(tasks) and len(groups)==trial.SIZE,"Missing opening")
    def one(group):
        try:
            return check(root,plan,actors,group,index.get(group["seed"]))
        except Exception as exc:
            raise ValueError(f"Invalid development opening {group['seed']}") from exc
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,groups):
            rows.append(row)
            if len(rows)%50==0:
                print(len(rows),flush=True)
    for name in ("control",*run.SIDES):
        expected = index if name!="control" else [r["seed"] for r in rows]
        MATCH(sorted(d.name for d in (root/name).iterdir() if d.is_dir()),sorted(map(str,expected)),"Wrong folders")
    bad = [r["seed"] for r in rows if r["fallback"]]
    MATCH(guard.read(root/"control/complete.json"),dict(plan=run.PLAN,executions=trial.SIZE,fallbacks=bad),
          "Incomplete controls")
    pairs = {r["seed"]:r for r in rows if r["seed"] in index}
    arms = [dict(seed=s,fallback=[k for k in run.SIDES if r[k]["fallback"]]) for s,r in pairs.items()]
    MATCH(guard.read(root/"complete.json"),dict(predictions=pin,rows=arms),"Incomplete comparison")
    forecasts = {s:t["forecast"] for s,t in index.items()}
    def report(arm,team=None):
        result = experiment.report(rows,pairs,forecasts,arm,team)
        result["overflow"] = sum(int(row[forecasts[s]["choices"][arm]]["overflow"])
                                 for s,row in pairs.items() if team is None or row["cohort"]==team)
        return result
    totals = {arm:report(arm) for arm in experiment.ARMS}
    teams = {team:{arm:report(arm,team) for arm in experiment.ARMS} for team in trial.move.GROUPS}
    primary,original = totals[plan["primaryScenario"]],totals["original"]
    passed = (not bad and not any(r["fallback"] for r in arms)
              and primary["hcl"]>max(totals[k]["hcl"] for k in ("original",*run.SIDES))
              and all(primary[k]>=original[k] for k in ("win","hid"))
              and primary["last"]<=original["last"])
    proof = dict(**trial.FLAGS,plan=run.PLAN,forecasts=pin,runner=digest(Path(__file__)),rows=rows,
                 summary=totals,teams=teams,developmentGate=passed,promotion=False)
    print(seal(root/"verified.json",proof,save),passed)
    for k,r in totals.items():
        print(k,*[r[name] for name in ("changed","merges","win","hid","hcl","last","resold","overflow","actions")],
              len(r["gain"]),len(r["loss"]))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=4)
    cli.add_argument("--save",action="store_true")
    args=cli.parse_args()
    review(args.base.resolve(),args.jobs,args.save)
