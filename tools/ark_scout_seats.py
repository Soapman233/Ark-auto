"""Offline R15 one-operator previews with cross-checked, fixed seat positions."""
from argparse import ArgumentParser
from collections import defaultdict
import ctypes
import json
from math import isfinite
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_scout_direct as direct
from ark_scout_audit import board, observation
from ark_scout_collect import audit, branch, build, collect, digest, read, require
from ark_scout_policy import choose
from ark_scout_single import restrict

SOURCE = Path(__file__).with_suffix(".rs")
PROBE = 0x53434F55


def link(target):
    """Single-codegen-unit link against the verified frozen offline scout."""
    deps = build(verify=True).parent/"deps"
    args = ["rustc", "--edition", "2021", "-L", "dependency="+str(deps)]
    for name in ("stronghold_rs", "serde_json"):
        lib, = deps.glob("lib"+name+"-*.rlib")
        args.extend(["--extern", name+"="+str(lib)])
    target.mkdir(exist_ok=True, parents=True)
    require(not (target/"ark_scout_seats.exe").exists(), "Use an empty output folder")
    subprocess.run(args+["-C", "codegen-units=1", "-C", "opt-level=3", "-C", "lto=fat",
                         "-C", "link-arg=/STACK:33554432", "--out-dir", str(target), str(SOURCE)], check=True)


def _number(x):
    return type(x) in (int, float) and isfinite(x)


def _vitals(frame):
    # econ/team.rs assemble(): the next three seats clockwise. These fields
    # are snapshots *before* the boss fight. Never forward the team tensor.
    f = frame["q"]["tm"]["f"]
    require(isinstance(f, list) and len(f)==3*64, "Invalid team snapshot")
    hp = []
    for i in (52, 116, 180):
        lp, alive = f[i:i+2]
        require(_number(lp) and _number(alive) and alive in (0, 1)
                and (lp>0 if alive else lp==0), "Contradictory teammate health")
        hp.append(lp*40)
    return hp


def positions(bands, frames):
    """Return four original seats, with None only for proved eliminations."""
    require(len(bands)==4 and all(type(b) is str and b for b in bands) and len(set(bands))==4
            and bands[0]=="band_bonus" and 1<=len(frames)<=4, "Unknown controlled seat")
    active = [0]+[i for i,hp in enumerate(_vitals(frames[0]), 1) if hp>0]
    require(len(active)==len(frames), "Missing or extra active board")
    result = [None]*4
    focus = frames[0]["q"]["st"]
    require(type(focus["pair"]) is bool and (len(active)>=2 if focus["pair"] else len(active)%2==1),
            "Invalid field template")
    for i, frame in zip(active, frames, strict=True):
        st = frame["q"]["st"]
        require(st["round"]==15 and st["hidden"] is True and st["band"]==bands[i]
                and st["stage"]==focus["stage"] and _number(st["lp"]) and st["lp"]>0,
                "Inconsistent R15 seat")
        result[i] = frame
    for i in active:
        for off, hp in enumerate(_vitals(result[i]), 1):
            other = result[(i+off)%4]
            expected = 0 if other is None else other["q"]["st"]["lp"]
            # LP / 40 was converted to f32 in the team snapshot.
            require((other is not None)==(hp>0) and abs(expected-hp)<.00001,
                    "Disagreeing teammate snapshots")
    return result


def _summons(st, final):
    """Verify an unchanged summon group or one exact lift/split, by owner and ID.

    player.rs return_token keeps the first stack. move_token_to_board creates
    fresh pieces for all but the last copy. Never guess a new piece's UID.
    """
    groups = defaultdict(list)
    wanted = defaultdict(list)
    hand = list(st["hand"])
    for slot,p in [(i,p) for i,p in enumerate(hand)]+[(None,p) for _,p in st["board"]]:
        if not p or p["k"]!="token":
            continue
        owner = p.get("o")
        require(type(owner) is int and owner in final and final[owner][2]=="chess"
                and type(p.get("n")) is int and p["n"]>0 and (slot is not None or p["n"]==1)
                and set(p)<=set("u k id n o d br pc".split()) and p.get("pc",0)==0,
                "Unbound or ambiguous summon")
        groups[owner,p["id"]].append((p,slot))
    require(not any(p and p["k"]=="token" for p in st["temp"]), "Unverified overflow summon")
    for uid,(_,_,kind,key,owner) in final.items():
        if kind=="token":
            require(type(owner) is int and (owner,key) in groups, "Unknown summon")
            wanted[owner,key].append(uid)
    placed = {}
    stacks = []
    for key,items in groups.items():
        dest = wanted[key]
        old = {p["u"]:p for p,slot in items if slot is None}
        stack, slot = items[0]
        require(sum(i is not None for _,i in items)<=1, "Duplicate summon stacks")
        if set(dest)==old.keys():
            placed.update(old)
            continue
        copies = sum(p["n"] for p,_ in items)
        remaining = copies-len(dest)
        # A fresh hand stack can split, lift and split again. If *all* copies
        # are visible with new UIDs and identical current-round metadata, the
        # intermediate stack's identity is immaterial and no hand slot remains.
        multiple = (not old and slot is not None and copies>1 and remaining==0
                    and stack.get("br")==st["round"] and stack["u"] not in dest)
        require(remaining>=0 and ((stack["u"] in dest)==(remaining==0) or multiple)
                and not ((old.keys()-{stack["u"]}) & set(dest)), "Ambiguous stack identity")
        for uid in dest:
            if uid==stack["u"]:
                placed[uid] = dict(stack,n=1)
            else:
                placed[uid] = dict(u=uid,k="token",n=1,o=key[0],id=key[1],br=st["round"],pc=0)
        if slot is None:
            require(None in hand and len(st["temp"])<=5, "Unverified stack overflow")
            slot = hand.index(None)
            hand[slot] = stack
        stacks.append((slot,dict(stack,n=remaining) if remaining else None))
    # Lifting stages all stacks first. Do not reuse a slot freed by a later split.
    for slot,rest in stacks:
        hand[slot] = rest
    return placed,hand


def _pieces(frame):
    st, answer = frame["q"]["st"], frame["a"]
    final = board(answer["board"])
    pieces = [p for _,p in st["board"]]+[p for p in st["hand"]+st["temp"] if p]
    by_uid = {p["u"]:p for p in pieces}
    items = [x["u"] for p in pieces for x in p.get("it",[])]
    require(len(pieces)==len(by_uid) and not set(items).intersection(final)
            and all(type(p["u"]) is int and p["u"]>0 for p in pieces)
            and answer["sw"]==[] and {p["u"] for _,p in st["board"] if p["k"]=="chess"}
            =={uid for uid,p in final.items() if p[2]=="chess"}, "Unproved exchange or UID conflict")
    tokens,hand = _summons(st, final)
    placed = []
    for uid, (tile, direction, kind, key, owner) in final.items():
        src = by_uid.get(uid)
        if src is not None:
            require((src["k"],src["id"],src.get("o"))==(kind,key,owner), "Reused UID")
        if kind=="token":
            src = tokens[uid]
        else:
            require(src is not None and owner is None, "Missing operator")
        placed.append([tile,dict(src,d=direction)])
    return placed,hand


def _view(frame, own):
    if frame is None:
        return {"alive":False}
    st = frame["q"]["st"]
    placed,hand = _pieces(frame)
    if not own:
        # prepjson::mate creates new IDs and omits teammates' summons. Never
        # convey a teammate's pair flag, bench, stocks, seed, commands or scores.
        peer = []
        for pos,p in placed:
            if p["k"]!="chess":
                continue
            piece = {k:p[k] for k in ("k","id","d","pc","br") if k in p}
            if p.get("it"):
                piece["it"] = [{k:x[k] for k in ("k","id","pc","br") if k in x} for x in p["it"]]
            peer.append([pos,piece])
        return dict(alive=True, lp=st["lp"], level=st["shop"]["level"], band=st["band"],
                    layers=st["layers"], board=peer, diy=st.get("diy",[]))
    out = {k:st[k] for k in direct.FIELDS if k in st}
    out.update(seed=PROBE, uidSeq=4000000, econLinks=frame["a"]["links"], board=placed,
               counters={k:v for k,v in st["counters"].items() if k!="command:ally"})
    out.update(hand=hand, temp=st["temp"])
    return out


def request(home, workers=2, ms=60000, *, full=False):
    require(type(workers) is int and 1<=workers<=2 and type(ms) is int and 0<=ms<=120000
            and type(full) is bool, "Unbounded preview")
    first, frames = [], []
    with (home/"boards.jsonl").open("rb") as stream:
        for row in map(json.loads, stream):
            st = row["q"]["st"]
            if st["round"]==1:
                first.append(st["band"])
            elif st["round"]==15:
                frames.append(row)
    seats = positions(first, frames)
    data = dict(own=_view(seats[0],True), others=[_view(f,False) for f in seats[1:]],
                workers=workers, budgetMs=ms, full=full)
    text = json.dumps(data, allow_nan=False)
    require(text.count('"seed"')==text.count('"pair"')==1 and not any('"'+k+'"' in text for k in
            ("rng","pool","diyStock","stats","trials","pairs","command:ally","winner","labels","tm")),
            "Unmasked information")
    return data


def measure(exe, settings, data, *, cancel_ms=None):
    """A test cancellation may shorten, never extend, the hard wall limit."""
    ms = data["budgetMs"]
    require(type(ms) is int and 0<=ms<=120000 and (cancel_ms is None or
            type(cancel_ms) is int and 0<=cancel_ms<=ms), "Invalid cutoff")
    cutoff = ms if cancel_ms is None else cancel_ms
    if not cutoff:
        return dict(timeout=True, result=None, started=False, wallUs=0, stopUs=0, overUs=0)
    env = collect.clean_env()
    env.update({k:v for k,v in settings.items() if k.startswith(("SH_","ECON_"))
                and k not in ("SH_PREP_DUMP","SH_DETAIL","ECON_COOP_BANDS","ECON_SALT","ECON_GEN")})
    env.update(OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", RAYON_NUM_THREADS="1", CUDA_VISIBLE_DEVICES="")
    encoded = json.dumps(data, allow_nan=False).encode()
    start = perf_counter_ns()
    deadline = start+cutoff*1_000_000
    stopped = None
    cpu = None
    with subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          cwd=exe.parent, env=env) as proc:
        try:
            out, err = proc.communicate(encoded, timeout=max(0,deadline-perf_counter_ns())/1e9)
        except subprocess.TimeoutExpired:
            stopped = perf_counter_ns()
            proc.kill()
            proc.communicate()
        if os.name=="nt":
            times = [ctypes.c_ulonglong() for _ in range(4)]
            if ctypes.windll.kernel32.GetProcessTimes(ctypes.c_void_p(int(proc._handle)),
                                                       *[ctypes.byref(x) for x in times]):
                cpu = (times[2].value+times[3].value)//10
    payload = None
    if stopped is None and perf_counter_ns()<deadline:
        require(proc.returncode==0, "Preview failed "+err.decode(errors="replace")[-500:])
        payload = json.loads(out)
        require(payload["offline"] is True and payload["result"] is not None, "Rejected preview")
    end = perf_counter_ns()
    times = dict(started=True, wallUs=(end-start)//1000, cpuUs=cpu, overUs=max(0,end-deadline)//1000,
                 stopUs=None if stopped is None else (end-stopped)//1000)
    if stopped is not None or end>=deadline:
        return dict(times, timeout=True, result=None)
    return dict(times, timeout=False, result=payload["result"], engineUs=payload["us"])


def confirm(response, data, reference, model):
    """Archive comparisons happen after inference. Never fill unsimulated probes."""
    if response["timeout"]:
        require(response["result"] is None, "Late candidate")
        return dict(status="expired")
    result = response["result"]
    active = [0]+[i for i,x in enumerate(data["others"],1) if x["alive"]]
    ways = 2*(len(active)-1) if data["own"]["pair"] else 1
    keep = [x for x in reference["options"] if x["kind"] in ("keep","single")]
    require(result["active"]==active and result["life"]==reference["life"]
            and result["ways"]==reference["ways"]==ways and len(result["trials"])==len(keep)
            and result["boards"]==[x["board"] for x in keep], "Different board or field")
    base = keep[0]["trials"]
    lost = [k for k,t in enumerate(base) if not t[1]]
    complete, indices = [], []
    probes = 0
    for j,(trial,row) in enumerate(zip(result["trials"],keep,strict=True)):
        need = set(range(6))
        if j and not data["full"]:
            need = set(lost)
            if any(row["trials"][k][1] for k in lost):
                for k,t in enumerate(base):
                    if t[1]:
                        need.add(k)
                        if not row["trials"][k][1]:
                            break
        require(len(trial)==6 and {k for k,t in enumerate(trial) if t is not None}==need,
                "Wrong probe schedule")
        for k in need:
            require(trial[k]==row["trials"][k] and all(_number(v) for v in trial[k]),
                    f"Trial mismatch at layout {j} probe {k}")
        probes += len(need)
        if len(need)==6:
            indices.append(j)
            complete.append(dict(kind="single" if j else "keep", moved=int(bool(j)), trials=trial))
    index = indices[choose(model,dict(ways=ways,options=complete))["index"]]
    expected = restrict(model,reference)
    cost = expected["unpruned" if data["full"] else "probes"]
    require(index==expected["index"] and probes==cost, "Different pruning or decision")
    return dict(status="verified", index=index, active=active, ways=ways, probes=probes,
                layouts=len(keep), complete=indices, equalValues=probes*4)


def run(root, target, mode, seeds, workers, ms, full, cancel_ms):
    engine = build(verify=True)
    exe = target/"ark_scout_seats.exe"
    train = root/"train"
    plan = read(train/"frozen.json")
    model = read(root/"model.json")
    require(plan["split"]=="train" and plan["engine"]==digest(engine) and plan["offline"] is True
            and plan["deviceInputs"]==0 and plan["deployed"] is False and plan["round"]==15
            and model["policy"]==digest(Path(direct.policy.__file__)), "Unverified training artifacts")
    anchors = dict(engine=plan["engine"], exe=digest(exe), rust=digest(SOURCE), base=digest(direct.SOURCE),
                   model=digest(root/"model.json"), plan=digest(train/"frozen.json"))
    for seed in seeds:
        group, = [g for g in plan["groups"] if g["seed"]==seed]
        home = train/str(seed)
        data = request(home,workers,ms,full=full)
        name = f"{seed}-{workers}-{ms}-"+("all" if full else "short")
        if cancel_ms is not None:
            name += "-stop"+str(cancel_ms)
        path = target/(name+".json")
        if mode=="run":
            require(not path.exists(), "Choose a new output filename")
            response = measure(exe,plan["banks"][group["cohort"]],data,cancel_ms=cancel_ms)
            branch.save(path,dict(offline=True, deviceInputs=0, anchors=anchors, cancelMs=cancel_ms,
                                  request=data, response=response))
        saved = read(path)
        require(saved["offline"] is True and saved["deviceInputs"]==0 and saved["cancelMs"]==cancel_ms
                and saved["anchors"]==anchors, "Changed preview inputs")
        audit.match(saved["request"],data,"Changed request")
        response = saved["response"]
        if not response["timeout"]:
            require(response["wallUs"]<1000*(ms if cancel_ms is None else cancel_ms), "Late receipt")
        check = confirm(response,data,observation(home),model)
        times = {k:response.get(k) for k in ("wallUs","cpuUs","stopUs","overUs")}
        print(json.dumps(dict(seed=seed, full=full, workers=workers, budgetMs=ms,
                              cancelMs=cancel_ms, **times, **check)),flush=True)


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("mode", choices=("link","run","verify"))
    parser.add_argument("--seed", type=int, action="append", required=False)
    parser.add_argument("--workers", type=int, choices=(1,2), default=2)
    parser.add_argument("--budget-ms", type=int, default=60000)
    parser.add_argument("--cancel-ms", type=int)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    if args.mode=="link":
        link(args.target.resolve())
    else:
        cases = args.seed or read(args.root/"direct/summary.json")["summary"]["excluded"]
        run(args.root.resolve(),args.target.resolve(),args.mode,cases,args.workers,args.budget_ms,
            args.full,args.cancel_ms)
