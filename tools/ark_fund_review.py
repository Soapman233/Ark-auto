"""Audit development replays, including cases in which the funding model abstained."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_fund_trial as trial
from ark_fund_trial import experiment, FLAGS, ROOT, old, guard, stock, collect, point, policy, replay
from ark_fund_trial import MATCH, require, read, seal, digest
from ark_fund_audit import ledger, prior

PLAN = "d211f767c23633c9776c884653466845ccdef81633136e7909d342386cb9538f"


def check(base,plan,actor,t,row):
    import numpy as np
    q = t["q"]
    seed,side = q["seed"],q["base"]
    before = row[side]
    dst = base/ROOT/str(seed)
    origin = base/old.run.ROOT/side/str(seed)
    cmd = trial.spec(base,plan,actor,t)
    MATCH(guard.read(dst/"plan.json"),cmd,"Wrong intervention")
    require(not stock.check_launch(dst,None) and not row["fallback"] and not before["fallback"]
            and row["seed"]==seed and row["cohort"]==q["cohort"] and all(row[k] is before[k]
            for k in ("win","hid","hcl")) and all(digest(origin/name)==before[key]
            for name,key in (("games.json","games"),("boards.jsonl","boards"),("engine.log","log"))),
            "Changed control or fallback")
    cores = replay.shield.families()
    normal,elite = replay.formation.catalog()[2][q["code"]]
    holds,ops,finish = prior.receipts(dst,seed)
    require(not holds and normal==q["code"] and normal!=elite,"Wrong operator or policy")
    proof,changes = ledger(dst,t,collect.events(dst,t),ops,cores,elite)
    bands = cmd["settings"]["ECON_COOP_BANDS"].split(",")
    trace,sections = guard.audit.trajectory(dst,[seed],bands,np,changes=changes)
    game,steps = sections[seed]
    require(game["start"]==0 and game["real"]["coop"]["seat"]==0,"Wrong seat")
    control,baseline = guard.audit.trajectory(origin,[seed],bands,np)
    if changes:
        step,j,k = changes[0]
        guard.audit.confirm_prefix(baseline[seed][1],steps,dict(step=step,expected=j,alternative=k,
                                   count=steps[step]["count"],round=q["round"]))
    else:
        replay.scout.same_inputs(dst,origin,control=True)
    guard.audit.check_peers(control,trace,control.games,trace.games,q["round"])
    replay.settlement(dst,trace.games)
    replay.formation.verify(dst,q,trace,ops,finish,dict.fromkeys(ops,0),[],cores)
    team,score = guard.point.controls.branch.team(trace.games,seed)
    require(team[0]["band"]=="band_bonus","Wrong owner")
    info = prior.prior.describe(q,ops,finish,elite,cores)
    uid = proof["merge"]["uid"]
    follow = [(a,b) for j,(a,b) in ops.items() if j>=q["step"] and a["round"]==q["round"]]
    sale = any(json.loads(a["act"])==dict(kind="sell",uid=uid) and b["ok"] for a,b in follow)
    over = any(b["overflow"] for _,b in follow) or any(r["overflow"] for r in finish[q["round"]].values())
    return dict(seed=seed,cohort=q["cohort"],changes=changes,proof=proof,**score,**info,resold=sale,
                overflow=over,log=digest(dst/"engine.log"),boards=digest(dst/"boards.jsonl"),
                games=digest(dst/"games.json"))


def review(base,jobs,save):
    root = base/ROOT
    done = guard.read(root/"complete.json")
    plan,pin,actor = trial.prepare(base,False)
    require(pin==PLAN and len(plan["tasks"])==153,"Changed forecasts")
    original = read(base/old.run.ROOT/"verified.json",trial.CONTROL)
    controls = original["rows"]
    index = {r["seed"]:r for r in controls}
    forecasts = {t["q"]["seed"]:t["forecast"] for t in plan["tasks"]}
    require(len(index)==len(controls)==500 and not any(r["fallback"] for r in controls)
            and set(index)=={g["seed"] for g in read(base/old.run.ROOT/"control/frozen.json",old.run.PLAN)["groups"]}
            and {p.name for p in root.iterdir() if p.is_dir()}==set(map(str,forecasts)),"Incomplete controls")
    def one(t):
        seed = t["q"]["seed"]
        try:
            return check(base,plan,actor,t,index[seed])
        except Exception as exc:
            raise ValueError(f"Invalid funding opening {seed}") from exc
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one,plan["tasks"]))
    MATCH(done,dict(plan=pin,rows=[dict(seed=r["seed"],fallback=0,steps=len(r["proof"]["sold"])+2)
                                    for r in rows]),"Missing branch")
    paths = {}
    for t,r in zip(plan["tasks"],rows,strict=True):
        q,s = t["q"],r["seed"]
        require(q["seed"]==s,"Wrong match")
        o = index[s]
        paths[s] = dict(original=o[q["base"]],level=o["level"],merge=o["merge"],fund=r)
    def summary(team=None):
        return {k:experiment.report(controls,paths,forecasts,k,team) for k in experiment.ARMS}
    result = summary()
    reasons = {d:dict(Counter(f["decisions"][d]["reason"] for f in forecasts.values())) for d in experiment.DEVICES}
    primary = result[plan["primary"]]
    passed = (primary["hcl"]>max(result[k]["hcl"] for k in ("original","level","merge","eligiblePC","fund"))
              and all(primary[k]>=result["original"][k] for k in ("win","hid"))
              and primary["last"]<=result["original"]["last"])
    record = dict(**FLAGS,plan=pin,model=trial.MODEL,rows=rows,summary=result,reasons=reasons,
                  teams={k:summary(k) for k in policy.GROUPS},runner=digest(Path(__file__)),
                  promotion=False,developmentGate=passed)
    print(seal(root/"verified.json",record,save),passed)
    print(reasons)
    for k,v in result.items():
        print(k,*[v[n] for n in ("changed","pairWins","pairEntry","pairHidden","hcl","last","sales","resold")],
              len(v["gain"]),len(v["loss"]))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=5)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    review(args.base.resolve(),args.jobs,args.save)
