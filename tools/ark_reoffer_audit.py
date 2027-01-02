"""Verify the exact UID, both prefixes, all four players, and every final outcome."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from time import monotonic, sleep

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_reoffer_collect as collect
from ark_reoffer_collect import audit, point, ROOT, SOURCE, guard, read, seal, digest, replay, require, MATCH, FLAGS

PIN = "6593ce82908a62c4a124b5db26ef3248e403b22b5e23e704130bd0987e22b381"


def observed(q,uid,ops,finish,cores):
    family = cores[q["code"]]
    rnd = q["round"]
    start = q["first"]["step"]
    def status(r):
        cards = finish[r]["end"]["cards"]
        same = [(k,z) for u,k,z in cards if u==uid]
        require(not same or len(same)==1 and same[0][0]==q["code"],"Reused identity")
        return dict(uid=bool(same),onBoard=bool(same and same[0][1]==1),
                    family=any(k in family for _,k,_ in cards),board=sum(z==1 for _,_,z in cards))
    sold = [a["round"] for step,(a,b) in ops.items() if step>=start and b["ok"]
            and json.loads(a["act"])==dict(kind="sell",uid=uid)]
    latest = max(finish)
    current,final = status(rnd),status(latest)
    require(len(sold)<=1 and (not sold or not final["uid"] and
            (sold[0]!=rnd or not current["uid"])),"Sale followed by same UID")
    return dict(current=current,final=final,finalRound=latest,sold=sold[0] if sold else None,
                remaining=sum(i>=start and a["round"]==rnd for i,(a,b) in ops.items()),
                gold=finish[rnd]["end"]["gold"],room=finish[rnd]["end"]["room"])


def unchanged(before):
    return {k:v for k,v in before.items() if k!="act"}


def check_end(ops,second,uid):
    a,b = ops[second["step"]]
    MATCH(json.loads(a["act"]),dict(kind="end"),"Second change was not End")
    require(a["round"]==second["round"] and b["ok"] and any(u==uid for u,k,z in a["cards"])
            and not a["overflow"] and not a["offers"]
            and all(a[k]==b[k] for k in ("cards","room","gold","sold","offers","overflow"))
            and not any(i>second["step"] and s["round"]==a["round"] for i,(s,_) in ops.items()),
            "Unsettled or repeated End")


def check(base,plan,actor,q):
    def visit(side,changes):
        return collect.branch(base,plan,actor,q,side,changes,"verify")
    return compare(base/SOURCE/str(q["seed"]),q,visit)


def compare(home,q,visit):
    """The development split supplies a separate, registered source and launcher."""
    import numpy as np
    seed,first = q["seed"],q["first"]
    start = first["step"]
    cores = replay.shield.families()
    result = dict(seed=seed,cohort=q["cohort"],fallback={},veto=False,laterVeto=False)
    changes = []
    later = None
    for side in ("original","swap","end"):
        if side=="end":
            if not later:
                break
            changes.append(later["second"])
        if side=="swap":
            changes.append(first)
        dst,n,(ops,finish,events) = visit(side,list(changes))
        result["fallback"][side] = n
        bands = guard.read(dst/"plan.json")["settings"]["ECON_COOP_BANDS"].split(",")
        picks = tuple((m["step"],m["expected"],m["alternative"]) for m in changes)
        run,sections = guard.audit.trajectory(dst,[seed],bands,np,changes=picks)
        game,trace = sections[seed]
        require(game["start"]==0 and game["real"]["coop"]["seat"]==0,"Wrong opening seat")
        replay.settlement(dst,run.games)
        data = point._inputs(dst,start)
        MATCH(point.select(start,data,cores),{k:v for k,v in q.items() if k not in ("seed","block","cohort")},
              "Changed legal set or observation")
        a,b = ops[start]
        if not changes and collect.blocked(a):
            replay.scout.same_inputs(dst,home,control=True)
            _,score = guard.point.controls.branch.team(run.games,seed)
            return dict(result,veto=True,uid=None,later=None,original=dict(**score,log=digest(dst/"engine.log")),
                        overflow=a["overflow"],offers=a["offers"])
        require((a["round"],a["gold"],a["room"])==(q["round"],q["x"][2],q["x"][3])
                and not a["overflow"] and not a["offers"] and b["ok"],"Changed ledger")
        if not changes:
            replay.scout.same_inputs(dst,home,control=True)
            require(not collect.blocked(a),"Blocked sale")
            uid = audit.prior.prior.bound_sale(a,data,first["expected"])
            result["uid"] = uid
            require(b["gold"]==a["gold"]+1 and b["sold"]==a["sold"]+1
                    and not any(u==uid for u,k,z in b["cards"]),"Wrong baseline sale")
        else:
            change = changes[-1]
            step = change["step"]
            guard.audit.confirm_prefix(previous,trace,change)
            guard.audit.check_peers(prior,run,prior.games,run.games,q["round"])
            MATCH(unchanged(ops[step][0]),unchanged(old[step][0]),"Changed prior inventory")
            MATCH(events[-1]["original"],old[step][0]["act"],"Changed original sale")
            MATCH(json.loads(events[-1]["original"]),dict(kind="sell",uid=uid),"Different card")
            sub = audit.validate_sale(a,b,data,first["alternative"])
            require(sub!=uid and any(u==uid for u,k,z in b["cards"]),"Lost protected UID")
            if side=="swap":
                result["sub"] = sub
                later = point.follow(dst,q,ops,uid,cores)
                if later and collect.blocked(ops[later["second"]["step"]][0]):
                    later = None
                    result["laterVeto"] = True
                if later:
                    second = later["second"]
                    pos = second["step"]
                    a2,b2 = ops[pos]
                    require(audit.prior.prior.bound_sale(a2,point._inputs(dst,pos),second["expected"])==uid
                            and b2["ok"] and not any(u==uid for u,k,z in b2["cards"]),"Wrong second proposal")
            else:
                MATCH(events[0],initial,"Altered first action")
                MATCH(point._inputs(dst,step)[-1],later["pin"],"Changed second inputs")
                require(sub==result["sub"],"Different substitute")
                check_end(ops,change,uid)
        rounds = replay.formation.verify(dst,q,run,ops,finish,dict.fromkeys(ops,0),[],cores)
        _,score = guard.point.controls.branch.team(run.games,seed)
        info = observed(q,uid,ops,finish,cores)
        result[side] = dict(**score,**info,cores14=rounds["14"].get("cores",0),
                            log=digest(dst/"engine.log"),games=digest(dst/"games.json"),
                            boards=digest(dst/"boards.jsonl"))
        prior,previous,old = run,trace,ops
        if side=="swap":
            initial = events[0]
    return dict(**result,later=later)


def verify(base,save,jobs,wait):
    root = base/ROOT
    plan,actor = collect.register(base)
    MATCH(read(root/"screened.json",PIN),plan,"Unregistered trials")
    deadline = monotonic()+wait
    def ready(q):
        # A missing rerun is never interpreted as an absent second proposal.
        if wait:
            swap = root/"swap"/str(q["seed"])
            original = root/"original"/str(q["seed"])
            while not (root/"complete.json").exists():
                if not swap.exists() and (original/"engine.log").is_file():
                    try:
                        json.loads((original/"engine.log").read_bytes().splitlines()[-1])["gen"]
                        ops,_,_ = collect.receipt(original,q,[])
                        if collect.blocked(ops[q["first"]["step"]][0]):
                            break
                    except (KeyError,ValueError,IndexError,FileNotFoundError):
                        pass
                if (swap/"engine.log").is_file():
                    try:
                        json.loads((swap/"engine.log").read_bytes().splitlines()[-1])["gen"]
                        ops,_,events = collect.receipt(swap,q,[q["first"]])
                        uid = json.loads(events[0]["original"])["uid"]
                        later = point.follow(swap,q,ops,uid,replay.shield.families())
                        follow = later and not collect.blocked(ops[later["second"]["step"]][0])
                        last = root/"end"/str(q["seed"]) if follow else swap
                        if (last/"engine.log").is_file():
                            json.loads((last/"engine.log").read_bytes().splitlines()[-1])["gen"]
                            break
                    except (KeyError,ValueError,IndexError,FileNotFoundError):
                        pass
                require(monotonic()<deadline,"Timed out waiting for raw runs")
                sleep(3)
        try:
            return check(base,plan,actor,q)
        except Exception as e:
            raise ValueError(f"Failed audit {q['seed']}") from e
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for r in pool.map(ready,plan["tasks"]):
            rows.append(r)
            if len(rows)%20==0:
                print(len(rows),flush=True)
    while wait and not (root/"complete.json").exists() and monotonic()<deadline:
        sleep(1)
    MATCH(guard.read(root/"complete.json"),dict(plan=PIN,rows=[
        {k:r[k] for k in ("seed","uid","later","fallback","veto")} for r in rows]),"Incomplete experiment")
    for side in ("original","swap","end"):
        expected = [str(r["seed"]) for r in rows if side in r]
        MATCH(sorted(p.name for p in (root/side).iterdir()),sorted(expected),"Extra trial")
    files = [Path(m) for m in (__file__,guard.audit.__file__,replay.scout.__file__,replay.formation.__file__)]
    print(seal(root/"verified.json",dict(**FLAGS,plan=PIN,scripts={p.name:digest(p) for p in files},rows=rows),save))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=4)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--wait",type=int,default=0)
    args = cli.parse_args()
    verify(args.base.resolve(),args.save,args.jobs,args.wait)
