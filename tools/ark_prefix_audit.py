"""Reconcile funding prefixes with real simulator proposals, wallet, seller UID and four seats."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_prefix_collect as batch
from ark_prefix_collect import FLAGS, ROOT, first, guard, stock, seal, digest, read, MATCH, require, replay, point

PLAN = "5c1d31703ebbc822f7be9684c78a8d20eac2301fa2271b308c35b5ad5a931793"


def verify_branch(task,n,dst,spec,full,baseline):
    import numpy as np
    q = task["q"]
    seed = q["seed"]
    start,end = q["step"],q["step"]+n
    require(1<=n<=task["offer"]["gap"] and baseline["seed"]==seed and
            all(digest(full/name)==baseline[key] for name,key in
                (("games.json","games"),("boards.jsonl","boards"),("engine.log","log"))),"Reference drift")
    MATCH(guard.read(dst/"plan.json"),spec,"Changed invocation")
    require(not stock.check_launch(dst,None),"Quarantine layout fallback")
    events = replay.shield.retain.raw(dst,b"ARK_FUND ")
    MATCH(events,batch.collect.events(full,task)[:n+1],"Changed choices before handoff")
    holds,ops,finish = first.audit.prior.receipts(dst,seed)
    _,old,_ = first.audit.prior.receipts(full,seed)
    require(not holds and ops[end+1][0]["round"]==q["round"],"Missing follow-up")
    core = replay.shield.families()
    sales = []
    for j,evt in enumerate(events):
        i = start+j
        a,b = ops[i]
        MATCH(ops[i],old[i],"Different native sale receipt")
        data = point._inputs(dst,i)
        chosen,count = point.step(q,data,j,core)
        require(chosen==evt["selected"] and count==evt["options"] and point.proposal(data)==evt["expected"],
                "Not the declared decision")
        if j:
            sales.append(first.audit.validate_sale(a,b,data,chosen))
    require(len(set(sales))==n and sales==[s["uid"] for s in baseline["proof"]["sold"][:n]],
            "Wrong funding UID")
    changes = tuple(tuple(x) for x in baseline["changes"])
    early = tuple(x for x in changes if x[0]<=end)
    require(early and early[-1][0]==end and len(early)<len(changes),"Unnecessary run")
    bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
    control,pairs = guard.audit.trajectory(full,[seed],bands,np,changes=changes)
    current,sections = guard.audit.trajectory(dst,[seed],bands,np,changes=early)
    game,trace = sections[seed]
    step,expected,selected = changes[len(early)]
    require(game["start"]==0 and game["real"]["coop"]["seat"]==0 and step>end,"Wrong handoff")
    # The full route forces the next change. This branch must use the original legal proposal there.
    guard.audit.confirm_prefix(trace,pairs[seed][1],dict(step=step,expected=expected,alternative=selected,
                               round=q["round"],count=trace[step]["count"]))
    guard.audit.check_peers(control,current,control.games,current.games,q["round"])
    replay.settlement(dst,current.games)
    replay.formation.verify(dst,q,current,ops,finish,dict.fromkeys(ops,0),[],core)
    team,score = guard.point.controls.branch.team(current.games,seed)
    require(team[0]["band"]=="band_bonus","Wrong owner")
    elite = replay.formation.catalog()[2][q["code"]][1]
    info = first.audit.prior.prior.describe(q,ops,finish,elite,core)
    follow = [(json.loads(a["act"]),b) for i,(a,b) in ops.items() if i>=start and a["round"]==q["round"]]
    resold = any(a["kind"]=="sell" and a["uid"] in info["created"] and b["ok"] for a,b in follow)
    over = any(b["overflow"] for _,b in follow) or any(r["overflow"] for r in finish[q["round"]].values())
    return dict(seed=seed,n=n,cohort=q["cohort"],fallback=0,**score,**info,resold=resold,overflow=over,
                sold=sales,changes=early,diverged=step,log=digest(dst/"engine.log"),
                boards=digest(dst/"boards.jsonl"),games=digest(dst/"games.json"))


def verify(base,jobs,save):
    root = base/ROOT
    done = guard.read(root/"complete.json")
    plan,src,actor = batch.register(base)
    MATCH(read(root/"frozen.json",PLAN),plan,"Unregistered rollouts")
    full = base/batch.collect.ROOT
    prior = {r["seed"]:r for r in read(full/"verified.json",first.VERIFIED)["rows"]}
    tasks = list(batch.work(plan,src))
    expected = {(str(t["q"]["seed"]),str(n)) for t,n in tasks}
    require(expected=={(p.name,d.name) for p in root.iterdir() if p.is_dir() for d in p.iterdir() if d.is_dir()}
            and {s for s,n in expected}=={p.name for p in root.iterdir() if p.is_dir()},"Wrong paths")
    def one(pair):
        t,n = pair
        seed = t["q"]["seed"]
        try:
            dst,cmd = batch.spec(base,src,actor,plan["actor"],t,n)
            return verify_branch(t,n,dst,cmd,full/str(seed),prior[seed])
        except Exception as exc:
            raise ValueError(f"Invalid funding prefix {seed}/{n}") from exc
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,tasks):
            rows.append(row)
            if len(rows)%25==0:
                print(len(rows),flush=True)
    MATCH(done,dict(plan=PLAN,rows=[{k:r[k] for k in ("seed","n","fallback")} for r in rows]),
          "Unverified run or fallback")
    print(seal(root/"verified.json",dict(**FLAGS,plan=PLAN,rows=rows,runner=digest(Path(__file__))),save))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=5)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    verify(args.base.resolve(),args.jobs,args.save)
