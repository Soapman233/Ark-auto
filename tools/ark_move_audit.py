"""Bind each all-openings move to an original four-seat trajectory and optional training label."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from math import isfinite
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_move_collect as moves
import ark_scout_audit as audit
from ark_own_experiment import require, samples, seal
from ark_personal import signature, validate
from ark_scout_collect import invocation, read, digest
from ark_scout_score import settlement


def validate_boards(boards):
    require(isinstance(boards,list) and 1<=len(boards)<=5,"Unexpected action count")
    seen = set()
    signature(boards[0])
    for board in boards[1:]:
        validate(boards[0],board)
        before = {p[0]:p for p in boards[0]}
        uid, = [p[0] for p in board if p!=before[p[0]]]
        require(uid not in seen,"Repeated operator")
        seen.add(uid)


def outcomes(label,boards,seed):
    validate_boards(boards)
    pairs = label["pairs"]
    require(isinstance(pairs,list) and all(isinstance(p,list) and 1<=len(p)<=2 for p in pairs),
            "Invalid pairing")
    seats = [s for p in pairs for s in p]
    require(type(label["chosen"]) is int and label["chosen"]==0 and type(label["seed"]) is int
            and label["seed"]==seed and len(boards)==len(label["options"])
            and all(type(s) is int and 0<=s<4 for s in seats)
            and len(set(seats))==len(seats) and 0 in seats,"Unbound training labels")
    def valid(x):
        return type(x) in (int,float) and isfinite(x) and x>=0
    values = []
    for i,opt in enumerate(label["options"]):
        signature(opt["board"])
        require(type(opt["index"]) is int and opt["index"]==i and opt["board"]==boards[i]
                and type(opt["victory"]) is bool and len(opt["damage"])==4
                and all(map(valid,opt["damage"])) and valid(opt["share"]) and opt["share"]<=1
                and valid(opt["seconds"]) and opt["seconds"]>0 and valid(opt["teamLp"]),"Corrupt branch")
        values.append(opt["victory"])
    return values


def check(home,exe,plan,g,old,folder,action=None):
    seed = g["seed"]
    require(all(old[k]==v for k,v in g.items()),"Opening order")
    spec = invocation(exe,folder,plan,g,action)
    require(not audit.verify_log(folder,seed,None),"Layout fallback")
    games,result,_ = audit.trajectory(folder,spec)
    settlement(folder,games)
    audit.same_inputs(folder,home/str(seed),control=action is None)
    require(result["win"] is old["win"] and result["hid"] is old["hid"]
            and (action is not None or result["hcl"] is old["hcl"]),"Changed earlier result")
    opts = audit.raw(folder,b"ARK_MOVE ")
    labels = audit.raw(folder,b"ARK_HIDDEN ")
    actual = audit.raw(folder,b"ARK_BOARD ")
    skips = [l for l in (folder/"engine.log").read_bytes().splitlines() if l.startswith(b"ARK_MOVE_SKIP ")]
    require(len(opts)==len(actual)==int(bool(old.get("observation"))) and
            len(opts)+len(skips)==int(result["hid"]) and all(l==b"ARK_MOVE_SKIP absent" for l in skips)
            and len(labels)==int(bool(opts) and plan["split"]=="train" and action is None),
            "Wrong branch count or labels outside training")
    output = dict(**g,**result,record=digest(folder/"engine.log"),settlement=digest(folder/"games.json"))
    if not opts:
        require(action is None,"Action without a decision")
        return output
    boards, = opts
    validate_boards(boards)
    require(boards[0]==old["observation"]["options"][0]["board"]
            and actual[0]==boards[action or 0],"Wrong base or action")
    final = [json.loads(l) for l in (folder/"boards.jsonl").read_bytes().splitlines()[-4:]]
    own, = [z for z in final if z["q"]["st"]["round"]==15 and z["q"]["st"]["band"]=="band_bonus"]
    require(own["a"]["board"]==boards[0] and own["q"]["st"]["seed"]==seed,"Wrong controller seat")
    output.update(boards=boards,stage=own["q"]["st"]["stage"])
    if labels:
        label, = labels
        output["targets"] = outcomes(label,boards,seed)
        audit.confirm(folder,games,result,label["pairs"],label["options"][0])
    if action:
        prior = read(home/str(seed)/"games.json")["games"]
        require(all(a["real"]["coop"]["pairs"]==b["real"]["coop"]["pairs"]
                    for a,b in zip(prior,games,strict=True)),"Changed pairing")
    return output


def manifest(archive,root,split):
    exe = moves.build(verify=True)
    plan = moves.registration(archive,split,exe)
    home = root/split
    require(read(home/"frozen.json")==plan and read(home/"checked.json")==dict(
            plan=digest(home/"frozen.json"),quarantined=[]),"Wrong launch manifest")
    return exe, plan


def run(archive,root,split,save,jobs):
    exe,plan = manifest(archive,root,split)
    source,_ = samples(archive,split=="train")
    def one(pair):
        g,old = pair
        return check(archive/split,exe,plan,g,old,root/split/str(g["seed"]))
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one,zip(plan["groups"],source,strict=True)))
    record = dict(split=split,offline=True,deployed=False,verifiedLive=False,deviceInputs=0,independent=False,
                  plan=digest(root/split/"frozen.json"),auditor=digest(Path(__file__)),rows=rows)
    pin = seal(root/split/"verified.json",record,save)
    print(split,pin,len(rows),"openings",sum(bool(r.get("boards")) for r in rows),"eligible",
          sum(len(r["boards"])-1 for r in rows if "boards" in r),"alternatives",
          sum(len(set(r.get("targets",[])))>1 for r in rows),"informative training openings")


if __name__=="__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("root",type=Path)
    p.add_argument("split",choices=moves.personal.SPLITS)
    p.add_argument("--save",action="store_true")
    p.add_argument("--jobs",type=int,choices=range(1,9),default=4)
    args = p.parse_args()
    run(args.archive.resolve(),args.root.resolve(),args.split,args.save,args.jobs)
