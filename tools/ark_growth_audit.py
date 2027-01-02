"""Independent checks of fresh development and training archives. Never infer a victory from a proposal."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_move_growth as growth
import ark_move_audit as checks
from ark_move_experiment import FLAGS
from ark_own_experiment import GROUPS, require, read, seal
from ark_scout_collect import digest, invocation

PINS = {"train":"04f899c9154c972af89e6f8de9b991ccd7ce7e0d5faeffe3a918a64ed6295f26",
        "development":"1c78391d25f29c1f892addc1d7fc1d78e0106315924442efca3998bcfe0b4200"}
INVENTORY = "34ec4c65a35cf305899e072c5287b8ef07296da5cd272a351edfb2d801cdff89"


def disjoint(history,split,groups):
    blocked = set()
    for first,count in history["blockedStartCount"]:
        require(type(first) is int and type(count) is int and count>0,"Bad historical range")
        blocked.update(range(first,first+count))
    require(len(blocked)==history["blockedUnique"]==16333,"Incomplete historical ranges")
    for name,(start,count) in growth.RANGES.items():
        require(count>0 and count%len(GROUPS)==0,"Unbalanced cohort")
        for i,seed in enumerate(range(start,start+count)):
            require(seed not in blocked,"Reused opening")
            blocked.add(seed)
            if name==split:
                require(len(groups)==count and type(groups[i]["seed"]) is int and type(groups[i]["block"]) is int
                        and groups[i]==dict(seed=seed,cohort=GROUPS[i%5],block=i%5),"Mismatched cohort")


def source(archive,root,split):
    home = root/split
    exe = growth.moves.build(verify=True)
    plan = read(home/"frozen.json",PINS[split])
    require(plan==growth.plan_for(archive,split,exe),"Modified trial")
    history = read(root/"ranges/initial.json",INVENTORY)
    disjoint(history,split,plan["groups"])
    return exe,plan


def frame(data,seed):
    last = [json.loads(l) for l in data.splitlines()[-4:]]
    own, = [r for r in last if r["q"]["st"]["round"]==15 and r["q"]["st"]["band"]=="band_bonus"]
    st = own["q"]["st"]
    require(st["seed"]==seed and st["hidden"] is True,"Wrong owner")
    return own


def check(path,exe,plan,group,action=None,prior=None):
    seed = group["seed"]
    spec = invocation(exe,path,plan,group,action)
    audit = checks.audit
    fallback = audit.verify_log(path,seed,None)
    games,result,_ = audit.trajectory(path,spec)
    checks.settlement(path,games)
    data = (path/"boards.jsonl").read_bytes()
    out = dict(**group,**result,record=digest(path/"engine.log"),frames=sha256(data).hexdigest(),
               settlement=digest(path/"games.json"),fallback=fallback)
    opts = audit.raw(path,b"ARK_MOVE ")
    labels = audit.raw(path,b"ARK_HIDDEN ")
    actual = audit.raw(path,b"ARK_BOARD ")
    extra = [v for v in (path/"engine.log").read_bytes().splitlines() if v.startswith(b"ARK_MOVE_SKIP ")]
    require(len(opts)==len(actual)<=1 and len(opts)+len(extra)==int(result["hid"])
            and all(s==b"ARK_MOVE_SKIP absent" for s in extra)
            and len(labels)==int(bool(opts) and plan["split"]=="train" and action is None),
            "Incorrect eligibility, counts or outcome leak")
    if not opts:
        require(action is None,"Absent decision")
        return out
    boards, = opts
    checks.validate_boards(boards)
    own = frame(data,seed)
    require(boards[0]==own["a"]["board"] and actual[0]==boards[action or 0],"Changed formation")
    out.update(boards=boards,stage=own["q"]["st"]["stage"])
    if labels:
        label, = labels
        out["targets"] = checks.outcomes(label,boards,seed)
        audit.confirm(path,games,result,label["pairs"],label["options"][0])
    if action is not None:
        require(not fallback and prior is not None and opts==audit.raw(prior,b"ARK_MOVE "),"Invalid replay")
        audit.same_inputs(path,prior,control=False)
        before = json.loads((prior/"games.json").read_bytes())["games"]
        require(all(a["real"]["coop"]["pairs"]==b["real"]["coop"]["pairs"]
                    for a,b in zip(before,games,strict=True)),"Changed pair")
        if plan["split"]=="train":
            old, = audit.raw(prior,b"ARK_HIDDEN ")
            audit.outcome_ok(games,result,old["pairs"],old["options"][action])
    return out


def run(archive,root,split,save,jobs):
    exe,plan = source(archive,root,split)
    home = root/split
    status = json.loads((home/"checked.json").read_bytes())
    require(status["plan"]==PINS[split] and {p.name for p in home.iterdir() if p.is_dir()}
            =={str(g["seed"]) for g in plan["groups"]},"Missing or extra openings")
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(lambda g:check(home/str(g["seed"]),exe,plan,g),plan["groups"]))
    bad = [r["seed"] for r in rows if r["fallback"]]
    require(status["quarantined"]==bad,"Changed quarantine")
    record = dict(**FLAGS,split=split,plan=PINS[split],inventory=INVENTORY,quarantined=bad,
                  auditor=digest(Path(__file__)),rows=rows)
    pin = seal(home/"verified.json",record,save)
    print(split,pin,len(rows),"openings",len(bad),"quarantined",
          sum(bool(r.get("boards")) for r in rows if not r["fallback"]),"eligible",
          sum(len(set(r.get("targets",[])))>1 for r in rows if not r["fallback"]),"training differences")


if __name__=="__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("root",type=Path)
    p.add_argument("split",choices=PINS)
    p.add_argument("--save",action="store_true")
    p.add_argument("--jobs",type=int,choices=range(1,9),default=4)
    args = p.parse_args()
    run(args.archive.resolve(),args.root.resolve(),args.split,args.save,args.jobs)
