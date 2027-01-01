"""Verify every recorded preview and any original-seed replay of its effect."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from math import isfinite
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_scout_collect as collect
from ark_scout_collect import audit, branch, digest, expansion, read, require
from ark_hidden_audit import confirm, raw, trajectory
from ark_swap_review import BINARY, verify_log


def board(rows):
    pieces = {}
    cells = set()
    for uid, tile, direction, kind, key, owner in rows:
        require(type(uid) is int and uid>0 and uid not in pieces and tile not in cells
                and len(tile.split(","))==2 and all(x.isdecimal() for x in tile.split(","))
                and direction in ("UP","RIGHT","DOWN","LEFT") and kind in ("chess","token")
                and key and (owner is None or type(owner) is int),"Invalid layout")
        pieces[uid] = (tile,direction,kind,key,owner)
        cells.add(tile)
    require(any(x[2]=="chess" for x in pieces.values()),"No deployed operator")
    return pieces


def validate(row):
    """Accept only public probes, identity-preserving plans and an explicit keep."""
    require(set(row)=={"life","options"} and isfinite(row["life"]) and row["life"]>0,"Bad public evidence")
    options = row["options"]
    require(1<=len(options)<=11,"Wrong option count")
    base = board(options[0]["board"])
    seen = set()
    for i,opt in enumerate(options):
        require(set(opt)=={"moved","board","kind","trials"},"Unexpected input")
        after = board(opt["board"])
        signature = tuple(sorted(after.items()))
        require(signature not in seen and base.keys()==after.keys()
                and all(base[k][2:]==after[k][2:] for k in base),"Duplicate or changed unit")
        seen.add(signature)
        moved = [k for k in base if base[k]!=after[k]]
        require(type(opt["moved"]) is int and opt["moved"]==len(moved)
                and (opt["kind"] in ("single","formation") and moved if i else
                     opt["kind"]=="keep" and not moved),"False movement count")
        if opt["kind"]=="single":
            require(len(moved)==1 and base[moved[0]][2]=="chess" and
                    after[moved[0]][0] not in {p[0] for p in base.values()},"Not a direct one-tile move")
        require(len(opt["trials"])==6,"Missing common random probes")
        for probe in opt["trials"]:
            require(len(probe)==4 and all(type(v) in (float,int) and isfinite(v) for v in probe)
                    and probe[1] in (0,1) and min(probe[:3])>=0,"Invalid battle probe")
    require(len(options)==1 or not all(t[1] for t in options[0]["trials"]),"Unexpected search")


def observation(home):
    samples = raw(home,b"ARK_SCOUT ")
    require(len(samples)<=1,"Multiple hidden decisions")
    if not samples:
        return None
    validate(samples[0])
    # These requests are written before the scout hook. Do not use the
    # match's eventual pair list, side, final HP or any label to group trials.
    states = [v["q"]["st"] for v in map(json.loads,(home/"boards.jsonl").read_bytes().splitlines()[-4:])
              if v["q"]["st"]["round"]==15]
    focus, = [s for s in states if s["band"]=="band_bonus"]
    require(type(focus["pair"]) is bool and 1<=len(states)<=4
            and (len(states)>=2 if focus["pair"] else len(states)%2==1),"Invalid field template")
    return dict(samples[0],ways=2*(len(states)-1) if focus["pair"] else 1)


def stable(value):
    if isinstance(value,dict):
        return {k:stable(v) for k,v in value.items() if k!="ms"}
    if isinstance(value,list):
        return list(map(stable,value))
    return value


def same_inputs(home,prior,*,control=False):
    for f in BINARY:
        require(digest(home/f)==digest(prior/f),"Changed policy input or action "+f)
    def boards(path):
        return stable([json.loads(s) for s in (path/"boards.jsonl").read_bytes().splitlines()])
    audit.match(boards(home),boards(prior),"Different original layouts")
    if control:
        audit.match(stable(read(home/"games.json")),stable(read(prior/"games.json")),"Changed team replay")


def outcome_ok(games,result,pairs,opt):
    require(result["hid"] and result["hcl"] is opt["victory"],"Bad result")
    real = games[0]["real"]
    require(all(g["real"]["coop"]["pairs"][-1]==[15,pairs] for g in games)
            and abs(real["hc"]-opt["share"])<=.000051
            and abs(real["coop"]["teamLp"]-opt["teamLp"])<.00001
            and (not opt["victory"] or abs(real["coop"]["hcSec"]-opt["seconds"])<=.00501)
            and all(abs(g["real"]["coop"]["hcDmg"]-opt["damage"][s])<=.00000051
                    for s,g in enumerate(games)),"Incorrect shared boss settlement")


def case(home,engine,plan,group,*,prior=None,action=None):
    seed = group["seed"]
    spec = collect.invocation(engine,home,plan,group,action)
    fallback = verify_log(home,seed,None)
    games,result,_ = trajectory(home,spec)
    data = observation(home)
    labels = raw(home,b"ARK_HIDDEN ")
    timings = raw(home,b"ARK_SCOUT_US ")
    applied = raw(home,b"ARK_BOARD ")
    skips = [x for x in (home/"engine.log").read_bytes().splitlines() if x.startswith(b"ARK_SCOUT_SKIP ")]
    require(len(skips)+int(bool(data))==int(result["hid"]) and
            all(x in (b"ARK_SCOUT_SKIP absent",b"ARK_SCOUT_SKIP illegal") for x in skips)
            and len(timings)==len(applied)==int(bool(data)) and
            len(labels)==int(bool(data) and plan["intervention"]=="labels" and not action),
            "Incomplete or unauthorized branch log")
    row = dict(**group,**result,fallback=fallback,skipped=skips[0].decode() if skips else None,
               lifeEnd=games[0]["real"]["coop"]["teamLp"],hc=games[0]["real"]["hc"])
    if data:
        require(type(timings[0]) is int and timings[0]>0,"Bad time")
        row.update(observation=data,us=timings[0])
        opts = data["options"]
        require(applied[0]==opts[action or 0]["board"],"Wrong applied layout")
        base = [x["a"]["board"] for x in map(json.loads,(home/"boards.jsonl").read_bytes().splitlines())
                if x["q"]["st"]["round"]==15 and x["q"]["st"]["band"]=="band_bonus"]
        require(base==[opts[0]["board"]],"Not the original layout")
    if labels:
        label, = labels
        require(label["seed"]==seed and label["chosen"]==0 and label["teamLp"]==data["life"]
                and len(label["options"])==len(opts),"Wrong labels")
        for i,o in enumerate(label["options"]):
            require(o["index"]==i and type(o["victory"]) is bool and o["board"]==opts[i]["board"]
                    and len(o["damage"])==4 and all(isfinite(x) and x>=0 for x in o["damage"])
                    and 0<=o["share"]<=1 and 0<o["seconds"] and isfinite(o["seconds"])
                    and isfinite(o["teamLp"]) and o["teamLp"]>=0,"Bad training branch")
        confirm(home,games,result,label["pairs"],label["options"][0])
        row["labels"] = [{k:v for k,v in o.items() if k!="board"} for o in label["options"]]
    if prior:
        same_inputs(home,prior,control=action is None)
        if action:
            require(observation(prior)==data,"Different masked probes")
            previous = raw(prior,b"ARK_HIDDEN ")
            if previous:
                outcome_ok(games,result,previous[0]["pairs"],previous[0]["options"][action])
    return row


def verify(source,root,split,mode,jobs,previous=None):
    folder=root/split
    engine = collect.build(verify=True)
    plan = collect.frozen(source,split,engine)
    audit.match(read(folder/"frozen.json"),plan,"Changed plan")
    old = {g["seed"] for g in collect.prior.freeze(source,"train")["groups"]}
    require(split!="train" or previous is not None,"Need matching previous controls")
    def one(g):
        seed = g["seed"]
        prior = previous/str(seed) if seed in old else None
        return case(folder/str(seed),engine,plan,g,prior=prior)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one,plan["groups"]))
    bad = [g["seed"] for g in rows if g["fallback"]]
    audit.match(read(folder/"checked.json"),dict(plan=digest(folder/"frozen.json"),quarantined=bad),
                "Changed fallback set")
    report = dict(offline=True,deviceInputs=0,verifiedLive=False,deployed=False,
                  split=split,plan=digest(folder/"frozen.json"),auditor=digest(Path(__file__)),rows=rows)
    expansion.seal(folder/"verified.json",report,mode)
    print(len(rows),"verified",sum(r["hcl"] for r in rows),"wins",len(bad),"fallbacks",flush=True)
    return rows


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("split",choices=collect.SPLITS)
    cli.add_argument("--previous",type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=4)
    args=cli.parse_args()
    verify(args.source.resolve(),args.root.resolve(),args.split,"launch" if args.save else "verify",
           args.jobs,args.previous.resolve() if args.previous else None)
