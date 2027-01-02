"""Verify identical first sales and distinguish actual merges, placements and wins."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_merge_collect as collect
import ark_equal_audit as replay
from ark_merge_collect import FLAGS, SIDES, MATCH, digest, guard, point, read, require, seal, stock

PIN = "a64eef8c6bdd0708c1b33ec0c343a378e00ab2c4b9cb393b99ec0b2a2515d928"


def bound_sale(row,inputs,choice):
    """A same-code duplicate must bind to the correct slot, not just the name."""
    ti,_,kinds,ptr,ids = inputs[:5]
    cards = sorted(row["cards"],key=lambda c:c[2])
    units = [(i,t[1],t[11]) for i,t in enumerate(ti) if t[0]==1]
    require([(c,z) for i,c,z in units]==[(c,z) for u,c,z in cards] and kinds[choice]==2
            and len({u for u,c,z in cards})==len(cards) and not row["overflow"] and not row["offers"],
            "Invalid pre-sale inventory")
    p = ptr[choice][0]
    uid, = [u for (i,c,z),(u,_,_) in zip(units,cards,strict=True) if i==p and c==ids[choice]]
    MATCH(json.loads(row["act"]),dict(kind="sell",uid=uid),"Wrong UID")
    return uid


def delivery(q,ops,elite):
    a,b = ops[q["step"]]
    code = q["code"]
    ingredients = [u for u,k,z in a["cards"] if k==code]
    old = {u:k for u,k,z in a["cards"]}
    new = {u:k for u,k,z in b["cards"]}
    added = [u for u in new.keys()-old.keys() if new[u]==elite]
    require(len(old)==len(a["cards"]) and len(new)==len(b["cards"])
            and a["gold"]-b["gold"]==q["price"] and b["ok"] is True
            and json.loads(a["act"])==dict(kind="buy",idx=q["slot"])
            and not a["offers"] and not a["overflow"] and a["room"]>0
            and len(added)==1 and not any(k==elite for k in old.values())
            and len(ingredients)==q["x"][14]>0 and old.keys()-new.keys()==set(ingredients)
            and not any(new[u]!=old[u] for u in old.keys() & new.keys()),
            "Unproven debit or merge")
    return dict(uid=added[0],consumed=ingredients,rewards=b["offers"],overflow=b["overflow"],
                onBoard=any(u==added[0] and z==1 for u,k,z in b["cards"]))


def describe(q,ops,finish,elite,cores):
    start,rnd = q["step"],q["round"]
    extra = sold = last = picks = 0
    created = set()
    for step,(a,b) in ops.items():
        if step<start or a["round"]!=rnd:
            continue
        action = json.loads(a["act"])
        kind = action["kind"]
        extra += int(kind!="end")
        if b["ok"] is not True:
            continue
        picks += int(kind=="offer")
        old = {u:k for u,k,z in a["cards"]}
        new = {u:k for u,k,z in b["cards"]}
        created.update(u for u in new.keys()-old.keys() if new[u]==elite)
        if kind=="sell":
            uid = action["uid"]
            require(uid not in new and uid in old and b["sold"]==a["sold"]+1,"Unproven sale")
            sold += 1
            family = cores.get(old[uid])
            last += int(bool(family) and sum(c in family for c in old.values())==1)
    def on_board(end):
        return any(k==elite and z==1 for u,k,z in end["cards"])
    end = finish[rnd]["end"]
    final = finish[max(finish)]["end"]
    return dict(created=sorted(created),fielded=on_board(end),held=any(k==elite for u,k,z in end["cards"]),
                final=on_board(final),actions=extra,picks=picks,sales=sold,last=last)


def pair(base,plan,actor,q):
    import numpy as np
    seed,step = q["seed"],q["step"]
    home = base/"assessment142/train"/str(seed)
    values = dict(seed=seed,cohort=q["cohort"],fallback=[])
    cores = replay.shield.families()
    normal,elite = replay.formation.catalog()[2][q["code"]]
    require(normal==q["code"] and normal!=elite,"Missing elite")
    for side in SIDES:
        dst = base/"assessment153/merge"/side/str(seed)
        spec = collect.spec(home,dst,q,side,actor,plan["actor"])
        MATCH(guard.read(dst/"plan.json"),spec,"Wrong run")
        action,ops,finish = collect.action(dst,q,side)
        prior = point._inputs(dst,step-1)
        now = point._inputs(dst,step)
        choose = point.select(step,prior,now,cores)
        MATCH(choose,{k:v for k,v in q.items() if k not in ("seed","block","cohort")},"Changed decisions")
        sold = bound_sale(ops[step-1][0],prior,point.proposal(prior))
        if side=="original":
            original,first = action,ops[step-1]
            if q["kind"]==2:
                bound_sale(ops[step][0],now,q["expected"])
            elif q["kind"]==1:
                require(action["idx"]==point.source(now,q["expected"],1)[0][5]-1,"Wrong original buy")
        else:
            MATCH(ops[step-1],first,"Changed sale, reward or hand capacity")
            values["delivery"] = delivery(q,ops,elite)
        label = None if side=="original" else collect.label(q,original)
        if stock.check_launch(dst,label):
            values["fallback"].append(side)
        bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
        run,sections = guard.audit.trajectory(dst,[seed],bands,np,plan=label and label["plan"])
        game,trace = sections[seed]
        require(game["start"]==0 and game["real"]["coop"]["seat"]==0,"Unexpected policy seat")
        replay.settlement(dst,run.games)
        if side=="original":
            replay.scout.same_inputs(dst,home,control=True)
            baseline,history = run,trace
        else:
            guard.audit.confirm_prefix(history,trace,collect.mark(q))
            guard.audit.check_peers(baseline,run,baseline.games,run.games,q["round"])
        # Native sales record ownership but no wall time.
        rounds = replay.formation.verify(dst,q,run,ops,finish,dict.fromkeys(ops,0),[],cores)
        team,score = guard.point.controls.branch.team(run.games,seed)
        require(team[0]["band"]=="band_bonus","Wrong team")
        info = describe(q,ops,finish,elite,cores)
        values[side] = dict(**score,**info,sold=sold,action=action,cores14=rounds["14"].get("cores",0),
                            log=digest(dst/"engine.log"),boards=digest(dst/"boards.jsonl"),
                            games=digest(dst/"games.json"))
    return values


def audit(base,jobs,save):
    root = base/"assessment153/merge"
    plan,actor = collect.register(base)
    MATCH(read(root/"frozen.json",PIN),plan,"Unregistered inputs")
    tasks = plan["tasks"]
    def one(q):
        try:
            return pair(base,plan,actor,q)
        except Exception as e:
            raise ValueError(f"Invalid post-sale pair {q['seed']}") from e
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,tasks):
            rows.append(row)
            if len(rows)%25==0:
                print(len(rows),flush=True)
    for side in SIDES:
        require({f.name for f in (root/side).iterdir() if f.is_dir()}=={str(q["seed"]) for q in tasks},
                "Missing or unexpected replay")
    MATCH(guard.read(root/"complete.json"),
          dict(plan=PIN,rows=[dict(seed=r["seed"],fallback=r["fallback"]) for r in rows]),"Incomplete")
    sources = {f.name:digest(f) for f in (Path(__file__),Path(replay.formation.__file__),
               Path(guard.audit.__file__),Path(replay.scout.__file__),Path(replay.shield.__file__))}
    print(seal(root/"verified.json",dict(**FLAGS,plan=PIN,sources=sources,rows=rows),save))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=4)
    cli.add_argument("--save",action="store_true")
    args=cli.parse_args()
    audit(args.base.resolve(),args.jobs,args.save)
