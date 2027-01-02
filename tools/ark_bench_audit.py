"""Verify the withdrawal receipt, replacement, subsequent sales, team results and paired prefix."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_bench_trial as trial
import ark_reoffer_audit as previous
from ark_bench_trial import ROOTS, SOURCES, FLAGS, guard, point, require, read, digest, seal, replay, MATCH
from ark_merge_audit import bound_sale


def delivery(q,uid,a,b,withdraw):
    """Pins to one slot and UID. A withdrawn summoner may also free a hidden hand slot."""
    code = q["code"]
    MATCH(json.loads(a["act"]),dict(kind="bench" if withdraw else "sell",uid=uid),"Wrong command")
    require(type(uid) is int and uid>0 and b["ok"] is True and a["round"]==b["round"]==q["round"]
            and a["room"]==q["x"][3]>0 and a["gold"]==q["x"][2]
            and [uid,code,1] in a["cards"] and not trial.previous.blocked(a)
            and b["sold"]==a["sold"]+int(not withdraw)
            and b["gold"]==a["gold"]+(0 if withdraw else q["x"][7]),"Wrong payment or identity")
    expected = [c for c in a["cards"] if c[0]!=uid]
    if withdraw:
        expected.append([uid,code,2])
        require(not trial.previous.blocked(b),"Blocked after withdrawal")
    MATCH(sorted(b["cards"]),sorted(expected),"Card disappeared, duplicated or moved unexpectedly")
    freed = b["room"]-a["room"]+int(withdraw)
    require(0<=freed<=10-a["room"]-q["x"][14] and 0<=b["room"]<=10,"Unexplained slot change")
    return freed


def describe(q,uid,ops,finish,cores):
    step,rnd = q["step"],q["round"]
    a,b = ops[step]
    status = previous.observed(dict(q,first=dict(step=step)),uid,ops,finish,cores)
    board = {u for u,k,z in a["cards"] if z==1}
    hand = {u for u,k,z in a["cards"] if z==2}
    first = sale = None
    counts = dict(actions=0,buys=0,rerolls=0,bench=0,deploy=0,sells=0)
    for i,(before,after) in ops.items():
        if i<step or before["round"]!=rnd:
            continue
        cmd = json.loads(before["act"])
        kind = cmd["kind"]
        counts["actions"] += int(kind!="end")
        if not after["ok"]:
            continue
        key = {"buy":"buys","sell":"sells","refresh":"rerolls","bench":"bench","field":"deploy"}.get(kind)
        if key:
            counts[key] += 1
        if kind=="sell" and cmd["uid"]==uid:
            require(sale is None and after["sold"]==before["sold"]+1
                    and any(u==uid for u,k,z in before["cards"])
                    and not any(u==uid for u,k,z in after["cards"]),"Unconfirmed repeat sale")
            sale = i-step
        if i>step and first is None and kind=="field":
            new = cmd["uid"]
            require(any(u==new and z==1 for u,k,z in after["cards"]),"Deployment not observed")
            first = dict(delay=i-step,uid=new,fromHand=new in hand,returning=new in board,target=new==uid)
    return dict(**status,**counts,first=first,delayToSale=sale,overflow=b["overflow"],
                regained=any(u in hand and z==1 for u,k,z in finish[rnd]["end"]["cards"]))


def compare(base,plan,actor,q,control):
    import numpy as np
    seed,step = q["seed"],q["step"]
    split = plan["split"]
    home = base/SOURCES[split]/str(seed)
    cores = replay.shield.families()
    result = dict(seed=seed,cohort=q["cohort"],fallback={},veto=False)
    uid = None
    for side in ("original","bench"):
        withdraw = side=="bench"
        dst,n,ops,finish = trial.visit(base,plan,actor,q,"verify",uid)
        result["fallback"][side] = n
        args = guard.read(dst/"plan.json")
        change = trial.change(q,uid)["plan"] if withdraw else None
        run,sections = guard.audit.trajectory(dst,[seed],args["settings"]["ECON_COOP_BANDS"].split(","),np,plan=change)
        game,trace = sections[seed]
        require(game["start"]==0 and game["real"]["coop"]["seat"]==0,"Wrong seat")
        replay.settlement(dst,run.games)
        _,score = guard.point.controls.branch.team(run.games,seed)
        data = point._inputs(dst,step)
        MATCH(point.select(step,data,cores),{k:v for k,v in q.items() if k not in ("cohort","block","seed","reuse")},
              "Candidate drift")
        a,b = ops[step]
        if not withdraw:
            replay.scout.same_inputs(dst,home,control=True)
            require(all(score[k] is control[k] for k in score),"Changed baseline")
            if trial.previous.blocked(a):
                return dict(result,uid=json.loads(a["act"])["uid"],veto=True,original=score)
            uid = bound_sale(a,data,q["expected"])
            result["uid"] = uid
            old,original,snapshot = run,trace,previous.unchanged(a)
        else:
            guard.audit.confirm_prefix(original,trace,change)
            guard.audit.check_peers(old,run,old.games,run.games,q["round"])
            MATCH(previous.unchanged(a),snapshot,"Changed pre-action state")
        freed = delivery(q,uid,a,b,withdraw)
        if withdraw:
            require(freed==result["original"]["freed"],"Unmatched token cleanup")
        rounds = replay.formation.verify(dst,q,run,ops,finish,dict.fromkeys(ops,0),[],cores)
        info = describe(q,uid,ops,finish,cores)
        result[side] = dict(**score,**info,freed=freed,cores14=rounds["14"].get("cores",0),
                            log=digest(dst/"engine.log"),games=digest(dst/"games.json"),
                            boards=digest(dst/"boards.jsonl"))
    return result


def verify(base,split,pin,save,jobs):
    plan,actor = trial.register(base,split)
    root = base/ROOTS[split]
    MATCH(read(root/"frozen.json",pin),plan,"Changed registration")
    controls = {r["seed"]:r for r in trial.control(base,split)[2]}
    def one(q):
        try:
            return compare(base,plan,actor,q,controls[q["seed"]])
        except Exception as e:
            raise ValueError(f"Invalid comparison {q['seed']}") from e
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one,plan["tasks"]))
    MATCH(guard.read(root/"complete.json"),dict(plan=pin,rows=[
        {k:r[k] for k in ("seed","uid","veto","fallback")} for r in rows]),"Mismatched receipts")
    for side in ("original","bench"):
        expected = [str(q["seed"]) for q,r in zip(plan["tasks"],rows,strict=True)
                    if side in r and not (side=="original" and q["reuse"])]
        found = [d.name for d in (root/side).iterdir()] if (root/side).exists() else []
        MATCH(sorted(found),sorted(expected),"Extra or missing trajectory")
    files = (Path(__file__),Path(previous.__file__),Path(guard.audit.__file__),Path(replay.formation.__file__))
    print(seal(root/"verified.json",dict(**FLAGS[split],plan=pin,rows=rows,
               scripts={f.name:digest(f) for f in files}),save))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("split",choices=SOURCES)
    cli.add_argument("pin")
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=5)
    args = cli.parse_args()
    verify(args.base.resolve(),args.split,args.pin,args.save,args.jobs)
