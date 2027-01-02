"""Bind each simulated purchase or upgrade to the same board, funds and full settlement."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_level_collect as collect
import ark_merge_audit as prior
from ark_level_collect import FLAGS, ROOT, SIDES, MATCH, digest, guard, point, read, require, seal, stock
from ark_sale_collect import receipts
from ark_merge_audit import replay

PIN = "1674cebcd23c0805ed185e3d407b5c5dcb363e93befd137c641a725faa1575bc"


def delivery(q,ops,side,elite,next_level):
    a,b = ops[q["step"]]
    level = side=="level"
    price = q["levelPrice" if level else "price"]
    action = dict(kind="level") if level else dict(kind="buy",idx=q["slot"])
    MATCH(json.loads(a["act"]),action,"Wrong first action")
    require(side in SIDES and a["round"]==b["round"]==q["round"] and b["ok"] is True
            and a["room"]==q["x"][3]>0 and a["gold"]==q["x"][2] and a["gold"]-b["gold"]==price
            and not a["offers"] and not a["overflow"] and a["sold"]==b["sold"]
            and next_level==4+int(level),"Unconfirmed cash or level")
    old = {u:k for u,k,z in a["cards"]}
    new = {u:k for u,k,z in b["cards"]}
    require(len(old)==len(a["cards"]) and len(new)==len(b["cards"]),"Ambiguous UID")
    uid = None
    if level:
        require(a["cards"]==b["cards"] and a["room"]==b["room"],"Upgrade changed inventory")
    else:
        ingredients = {u for u,k in old.items() if k==q["code"]}
        uid, = new.keys()-old.keys()
        require(new[uid]==elite and elite not in old.values() and old.keys()-new.keys()==ingredients
                and len(ingredients)==q["x"][10]>0 and all(new[i]==old[i] for i in old.keys() & new.keys()),
                "Unconfirmed merge")
    return dict(uid=uid,price=price,after=b["gold"],offers=b["offers"],overflow=b["overflow"])


def pair(base,plan,actor,q):
    import numpy as np
    seed,step = q["seed"],q["step"]
    home = base/"assessment142/train"/str(seed)
    values = dict(seed=seed,cohort=q["cohort"],fallback=[])
    cores = replay.shield.families()
    normal,elite = replay.formation.catalog()[2][q["code"]]
    require(normal==q["code"] and normal!=elite,"Missing elite")
    for side in sorted(SIDES,key=lambda s:s!=q["base"]):
        control = side==q["base"]
        dst = collect.path(base,q,side)
        spec = collect.invocation(home,dst,q,side,actor,plan["actor"])
        MATCH(guard.read(dst/"plan.json"),spec,"Wrong run")
        label = None if control else collect.label(q)
        if stock.check_launch(dst,label):
            values["fallback"].append(side)
        bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
        run,sections = guard.audit.trajectory(dst,[seed],bands,np,plan=label and label["plan"])
        game,trace = sections[seed]
        require(game["start"]==0 and game["real"]["coop"]["seat"]==0,"Unexpected policy seat")
        replay.settlement(dst,run.games)
        holds,ops,finish = receipts(dst,seed)
        now = point.select(step,point._inputs(dst,step),cores)
        MATCH(now,{k:v for k,v in q.items() if k not in ("seed","block","cohort","reuse")},"Decision drift")
        before = {k:v for k,v in ops[step][0].items() if k!="act"}
        require(not holds and ops[step+1][0]["round"]==q["round"],"Unbound follow-up")
        lv = point._amount(point._inputs(dst,step+1)[1][0][3],6)
        proof = delivery(q,ops,side,elite,lv)
        if control:
            replay.scout.same_inputs(dst,home,control=True)
            baseline,history,opening = run,trace,before
        else:
            MATCH(before,opening,"Changed board or funds")
            guard.audit.confirm_prefix(history,trace,collect.mark(q))
            guard.audit.check_peers(baseline,run,baseline.games,run.games,q["round"])
        rounds = replay.formation.verify(dst,q,run,ops,finish,dict.fromkeys(ops,0),[],cores)
        team,score = guard.point.controls.branch.team(run.games,seed)
        require(team[0]["band"]=="band_bonus","Wrong team")
        info = prior.describe(q,ops,finish,elite,cores)
        actions = [json.loads(a["act"]) for i,(a,b) in ops.items()
                   if i>=step and a["round"]==q["round"] and b["ok"] is True]
        sold = [a["uid"] for a in actions if a["kind"]=="sell"]
        values[side] = dict(**score,**info,receipt=proof,leveled=any(a["kind"]=="level" for a in actions),
                            resold=bool(set(sold)&set(info["created"])),cores14=rounds["14"].get("cores",0),
                            log=digest(dst/"engine.log"),boards=digest(dst/"boards.jsonl"),
                            games=digest(dst/"games.json"))
    return values


def audit(base,jobs,save):
    root = base/ROOT
    plan,actor = collect.register(base)
    MATCH(read(root/"frozen.json",PIN),plan,"Unregistered inputs")
    tasks = plan["tasks"]
    def one(q):
        try:
            return pair(base,plan,actor,q)
        except Exception as e:
            raise ValueError(f"Invalid pair {q['seed']}") from e
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,tasks):
            rows.append(row)
            if len(rows)%25==0:
                print(len(rows),flush=True)
    for side in SIDES:
        expected = {str(q["seed"]) for q in tasks if not (q["reuse"] and side==q["base"])}
        MATCH(sorted(f.name for f in (root/side).iterdir() if f.is_dir()),sorted(expected),"Stale replay")
    MATCH(guard.read(root/"complete.json"),
          dict(plan=PIN,rows=[dict(seed=r["seed"],fallback=r["fallback"]) for r in rows]),"Incomplete")
    sources = {f.name:digest(f) for f in (Path(__file__),Path(prior.__file__),Path(replay.formation.__file__),
               Path(guard.audit.__file__),Path(replay.scout.__file__),Path(replay.shield.__file__))}
    print(seal(root/"verified.json",dict(**FLAGS,plan=PIN,sources=sources,rows=rows),save))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=4)
    cli.add_argument("--save",action="store_true")
    args=cli.parse_args()
    audit(args.base.resolve(),args.jobs,args.save)
