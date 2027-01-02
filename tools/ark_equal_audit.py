"""Verify paired training records and separate explicit sales from automatic cleanup."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from time import monotonic, sleep

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_equal_collect as collect
import ark_equal_receipt as receipts
import ark_guard_rounds as formation
import ark_scout_audit as scout
import ark_shield as shield
from ark_equal_collect import FLAGS, SIDES, guard, digest, read, require, seal
from ark_scout_score import settlement

PLAN = "f06102ae069988bf46d94f6c5d1b0a8fe389de28735771bdc98d252e6110e44b"


def effects(before,after):
    """Keep outcomes separate. Missing is neither a loss nor an intentional sale."""
    return dict(hidden=int(after["hcl"])-int(before["hcl"]),main=int(after["win"])-int(before["win"]),
                entry=int(after["hid"])-int(before["hid"]),end=int(after["buy"]["final"])-int(before["buy"]["final"]),
                sold=int(after["buy"]["sold"])-int(before["buy"]["sold"]),
                last=len(after["buy"]["lastCoreSales"])-len(before["buy"]["lastCoreSales"]),
                core14=after["cores14"]-before["cores14"])


def overflow_count(ti):
    # The observed global overflow field counts operators only. Equipment also
    # uses the reserve queue. Six items cannot fit in its five standard slots.
    return sum(t[0]==4 and t[11]==3 for t in ti)>5


def pair(batch,out,q,frozen,actor):
    import numpy as np
    seed = q["seed"]
    home = batch/"train"/str(seed)
    require(dict(seed=seed,cohort=q["cohort"],block=q["block"],**collect.offer.first(home))==q,
            "Unbound pre-purchase decision")
    extra = overflow_count(collect.offer._inputs(home,q["step"])[0])
    result = dict(seed=seed,cohort=q["cohort"],fallback=[],inventoryConflict=extra)
    games = {}
    decisions = {}
    for side in SIDES:
        folder = out/side/str(seed)
        spec = collect.spec(home,folder,q,side,actor,frozen["actor"])
        guard.audit.match(guard.read(folder/"plan.json"),spec,"Unbound engine")
        mark = collect.label(q) if side=="changed" else None
        if collect.check_launch(folder,mark):
            result["fallback"].append(side)
        bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
        run,trace = guard.audit.trajectory(folder,[seed],bands,np,plan=mark and mark["plan"])
        if not mark:
            scout.same_inputs(folder,home,control=True)
        games[side],decisions[side] = run,trace[seed][1]
        settlement(folder,run.games)
        _,score = guard.point.controls.branch.team(run.games,seed)
        holds,ops,finish = shield.retain.receipts(folder,seed)
        require(not holds,"Unregistered intervention")
        if extra:
            require(ops[q["step"]][0]["overflow"] is True,"Missing reserve overflow in engine")
            result[side] = dict(**score,log=digest(folder/"engine.log"),settlement=digest(folder/"games.json"))
            continue
        buy = receipts.follow(folder,q,side)
        times = shield._timings(run,q,ops,shield.retain.raw(folder,b"ARK_COST "))
        rounds = formation.verify(folder,q,run,ops,finish,times,[],shield.families())
        count = rounds["14"].get("cores",0)
        result[side] = dict(**score,buy=buy,cores14=count,full14=count==4,alive14=rounds["14"]["reached"],
                            steps=sum(i>=q["step"] for i in times),roster14=rounds["14"].get("uid",{}).get("end",[]),
                            log=digest(folder/"engine.log"),settlement=digest(folder/"games.json"),
                            boards=digest(folder/"boards.jsonl"))
    a,b = (games[s] for s in SIDES)
    guard.audit.confirm_prefix(decisions["original"],decisions["changed"],collect.label(q)["plan"])
    guard.audit.check_peers(a,b,a.games,b.games,q["round"])
    if not result["fallback"] and not extra:
        result["effects"] = effects(result["original"],result["changed"])
    return result


def verify(batch,out,save,jobs,watch=False):
    frozen,actor = collect.registration(batch)
    guard.audit.match(read(out/"frozen.json",PLAN),frozen,"Different offers")
    tasks = frozen["tasks"]
    expected = {str(x["seed"]) for x in tasks}
    require(len(tasks)==len(expected)==693,"Wrong sample")
    limit = monotonic()+1800
    def completed(path):
        while watch and not (out/"complete.json").exists() and monotonic()<limit:
            if path is not None and path.exists():
                with path.open("rb") as stream:
                    stream.seek(max(0,path.stat().st_size-2048))
                    chunks = stream.read().splitlines()
                if chunks and chunks[-1].startswith(b'{"out":') and chunks[-1].endswith(b"}"):
                    return
            sleep(2)
    def one(q):
        for side in SIDES:
            completed(out/side/str(q["seed"])/"engine.log")
        try:
            return pair(batch,out,q,frozen,actor)
        except Exception as e:
            raise ValueError(f'Invalid pair {q["seed"]}') from e
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i,row in enumerate(pool.map(one,tasks),1):
            rows.append(row)
            if i%50==0:
                print("checked",i,flush=True)
    completed(None)
    require(all(
        {f.name for f in (out/side).iterdir() if f.is_dir()}==expected for side in SIDES),"Incomplete pairs")
    bad = [[r["seed"],side] for r in rows for side in r["fallback"]]
    guard.audit.match(guard.read(out/"complete.json"),
                      dict(plan=PLAN,executions=2*len(rows),quarantined=bad),"Changed fallback status")
    sources = {p.name:digest(p) for p in (Path(__file__),Path(receipts.__file__),Path(formation.__file__),
               Path(guard.audit.__file__),Path(scout.__file__),Path(shield.__file__))}
    pin = seal(out/"verified.json",dict(**FLAGS,plan=PLAN,sources=sources,rows=rows),save)
    print(pin,len(rows),"pairs, quarantined arms",bad,"inventory conflicts",
          [r["seed"] for r in rows if r["inventoryConflict"]],flush=True)
    for k in ("hidden","entry","main","sold","last","end","core14"):
        y = [r["effects"][k] for r in rows if "effects" in r]
        print(k,"higher",sum(d>0 for d in y),"lower",sum(d<0 for d in y),"sum",sum(y))


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("batch",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--save",action="store_true")
    parser.add_argument("--watch",action="store_true",help="Wait for outstanding training jobs")
    parser.add_argument("--jobs",type=int,choices=range(1,9),default=4)
    args = parser.parse_args()
    verify(args.batch.resolve(),args.out.resolve(),args.save,args.jobs,args.watch)
