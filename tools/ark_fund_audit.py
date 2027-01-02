"""Verify every sale, item risk and final merge in the bounded funding experiment."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_fund_collect as collect
from ark_fund_collect import prior, guard, read, seal, digest, MATCH, stock, point, replay, require, FLAGS, ROOT

PIN = "bb96061daeb39aa84b352169d4e3507d1e3613ec91a8cfd8def49fb5ccf8b49e"


def validate_sale(a,b,inputs,choice):
    uid = prior.prior.bound_sale(a,inputs,choice)
    require(any(u==uid and z==2 for u,_,z in a["cards"]) and b["ok"] is True
            and b["cards"]==[c for c in a["cards"] if c[0]!=uid]
            and b["gold"]==a["gold"]+1 and b["sold"]==a["sold"]+1 and b["room"]==a["room"]+1
            and not b["offers"] and not b["overflow"],"Unsettled sale or unannounced trade")
    return uid


def ledger(dst,task,events,ops,cores,elite):
    q = task["q"]
    start,gap = q["step"],task["offer"]["gap"]
    require(len(events)==gap+2,"Incomplete plan")
    keys = ("gold","room","sold","cards","offers","overflow")
    sold,changes = [],[]
    for i,event in enumerate(events):
        step = start+i
        data = point._inputs(dst,step)
        if i==0:
            MATCH(point.select(q,data,cores),task["offer"],"Different decision features")
        expected = point.proposal(data)
        selected,count = point.step(q,data,i,cores)
        a,b = ops[step]
        MATCH(event,dict(seed=q["seed"],round=q["round"],step=step,options=count,
                         count=len(data[2]),expected=expected,selected=selected,act=a["act"],
                         gold=point._amount(data[1][0][1],20)),"Different action or option count")
        require(a["round"]==b["round"]==q["round"] and a["gold"]==event["gold"]
                and a["room"]==point._amount(data[1][0][9],10) and not a["offers"] and not a["overflow"]
                and b["ok"] is True and (i==0 or all(a[k]==ops[step-1][1][k] for k in keys)),
                "Unexplained inventory change")
        if selected!=expected:
            changes.append((step,expected,selected))
        if i==0:
            prior.delivery(q,ops,"level",elite,point._amount(point._inputs(dst,step+1)[1][0][3],6))
        elif i<=gap:
            uid = validate_sale(a,b,data,selected)
            card,f = point.source(data,selected,2)
            other = any(t[0]==2 and t[1]==card[1] and g[10] and not g[5] for t,g in zip(data[0],data[1]))
            sold.append(dict(uid=uid,code=card[1],pair=f[2]>.5,otherMerge=other))
        else:
            # The previous merge checker expects level four. Here the tier must
            # remain five, with an actual next observation incl. the new wallet.
            after = point._inputs(dst,step+1)
            require(after[0][0][3]==q["round"] and point._amount(after[1][0][3],6)==5
                    and point._amount(after[1][0][1],20)==b["gold"]==0,"Missing post-merge read")
            MATCH(json.loads(a["act"]),dict(kind="buy",idx=q["slot"]),"Wrong purchase")
            old = {u:k for u,k,z in a["cards"]}
            new = {u:k for u,k,z in b["cards"]}
            added, = new.keys()-old.keys()
            consumed = {u for u,k in old.items() if k==q["code"]}
            require(added not in {s["uid"] for s in sold} and new[added]==elite and elite not in old.values()
                    and len(consumed)==q["x"][10] and consumed==old.keys()-new.keys()
                    and all(new[k]==old[k] for k in old.keys() & new.keys())
                    and a["gold"]==q["price"] and a["sold"]==b["sold"],"Unconfirmed merge")
            receipt = dict(uid=added,consumed=sorted(consumed),rewards=b["offers"],overflow=b["overflow"],
                           onBoard=any(u==added and z==1 for u,k,z in b["cards"]))
    require(len({r["uid"] for r in sold})==gap,"Repeated sale")
    return dict(sold=sold,merge=receipt),tuple(changes)


def check(base,plan,actor,task,original):
    import numpy as np
    q = task["q"]
    seed,start = q["seed"],q["step"]
    dst = base/ROOT/str(seed)
    origin = prior.collect.path(base,q,q["base"])
    spec = collect.spec(base,plan,actor,task)
    MATCH(guard.read(dst/"plan.json"),spec,"Wrong launch")
    fallback = stock.check_launch(dst,None)
    events = collect.events(dst,task)
    cores = replay.shield.families()
    holds,ops,finish = prior.receipts(dst,seed)
    require(not holds,"Unexpected sale policy")
    normal,elite = replay.formation.catalog()[2][q["code"]]
    require(normal==q["code"] and normal!=elite,"Wrong operator")
    proof,changes = ledger(dst,task,events,ops,cores,elite)
    bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
    current,sections = guard.audit.trajectory(dst,[seed],bands,np,changes=changes)
    game,trace = sections[seed]
    require(game["start"]==0 and game["real"]["coop"]["seat"]==0,"Wrong seat")
    require(original["seed"]==seed and all(digest(origin/name)==original[q["base"]][key]
            for name,key in (("games.json","games"),("boards.jsonl","boards"),("engine.log","log"))),
            "Changed control")
    control,baseline = guard.audit.trajectory(origin,[seed],bands,np)
    prefix = baseline[seed][1]
    if changes:
        step,j,k = changes[0]
        guard.audit.confirm_prefix(prefix,trace,dict(step=step,expected=j,alternative=k,
                                   count=trace[step]["count"],round=q["round"]))
    else:
        replay.scout.same_inputs(dst,origin,control=True)
    guard.audit.check_peers(control,current,control.games,current.games,q["round"])
    replay.settlement(dst,current.games)
    rounds = replay.formation.verify(dst,q,current,ops,finish,dict.fromkeys(ops,0),[],cores)
    team,score = guard.point.controls.branch.team(current.games,seed)
    require(team[0]["band"]=="band_bonus","Wrong owner")
    info = prior.prior.describe(q,ops,finish,elite,cores)
    uid = proof["merge"]["uid"]
    follow = [(a,b) for j,(a,b) in ops.items() if j>=start and a["round"]==q["round"]]
    sale = any(json.loads(a["act"])==dict(kind="sell",uid=uid) and b["ok"] for a,b in follow)
    seen = any(any(u==uid and z==1 for u,k,z in b["cards"]) for a,b in follow)
    placed = any(u==uid and z==1 for u,k,z in finish[q["round"]]["end"]["cards"])
    over = any(b["overflow"] for _,b in follow) or any(r["overflow"] for r in finish[q["round"]].values())
    return dict(seed=seed,cohort=q["cohort"],fallback=fallback,changes=changes,proof=proof,
                **score,**info,cores14=rounds["14"].get("cores",0),resold=sale,neverFieldedSale=sale and not seen,
                overflow=over,placed=placed,log=digest(dst/"engine.log"),boards=digest(dst/"boards.jsonl"),
                games=digest(dst/"games.json"))


def verify(base,jobs,save):
    root = base/ROOT
    require((root/"complete.json").is_file(),"Wait for all registered games to settle")
    plan,actor = collect.register(base)
    MATCH(read(root/"frozen.json",PIN),plan,"Unregistered plan")
    old = read(base/prior.collect.ROOT/"verified.json",collect.TRAIN)
    originals = {r["seed"]:r for r in old["rows"]}
    def one(task):
        seed = task["q"]["seed"]
        try:
            return check(base,plan,actor,task,originals[seed])
        except Exception as exc:
            raise ValueError(f"Invalid funding trial {seed}") from exc
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,plan["tasks"]):
            rows.append(row)
            if len(rows)%25==0:
                print(len(rows),flush=True)
    require(len(rows)==391 and {p.name for p in root.iterdir() if p.is_dir()}=={str(r["seed"]) for r in rows},
            "Wrong replay set")
    MATCH(guard.read(root/"complete.json"),dict(plan=PIN,rows=[dict(seed=r["seed"],fallback=r["fallback"],
          steps=len(r["proof"]["sold"])+2) for r in rows]),"Missing receipts")
    print(seal(root/"verified.json",dict(**FLAGS,plan=PIN,runner=digest(Path(__file__)),rows=rows),save))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=5)
    cli.add_argument("--save",action="store_true")
    args=cli.parse_args()
    verify(args.base.resolve(),args.jobs,args.save)
