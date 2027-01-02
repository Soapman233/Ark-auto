"""Rebuild final layouts and local alternatives from a masked single seat.

The Rust worker is offline. Only previously verified training and development
splits are accepted. Labelled outcomes never enter an inference request.
"""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_own_experiment import samples, read, seal, require
from ark_route_projection import requests
from ark_route_cost import operators, features, stacks
from ark_scout_build import build as engine, digest
from ark_scout_direct import FIELDS


SOURCE = Path(__file__).with_suffix(".rs")
SPLITS = dict(train="adbfb06508f3fdba70e5e358913b5796e56684b156d0e8cc5cd25a58d22982c8",
              development="f0a28263777bac2fa0eccb229519ad4807bebcd563889794727a1b3a872af7fb")
ALLOWED = set(FIELDS)|{"board","hand","temp","uidSeq","econLinks","counters"}
VARIABLES = ("ECON_VERSION ECON_MODE ECON_DIY ECON_MORPHFEAT ECON_LINEUP14 ECON_POTENTIAL ECON_CULTIVATE "
             "ECON_DIY_TIERS SH_EQUIP_BAN SH_MAP_FEAT SH_ITEM_ROW SH_COCOON_FIX SH_DEV_FIXES SH_REAL_FIXES "
             "SH_NO_AUTOSELL SH_LIVE_LAYERS SH_BOSSES SH_DATA_DIR ECON_DIY_POOL SH_DIY SH_TABLES SH_LOADOUT "
             "SH_SIMDATA ECON_GEN_RS ECON_GEN_RS_NORMAL ECON_STAKE_TAB SH_ENEMY_BUFFS SH_BOSSRULES").split()


def compile_worker(folder):
    folder.mkdir(parents=True,exist_ok=False)
    deps = engine(verify=True).parent/"deps"
    args = ["rustc","--edition","2021","-L","dependency="+str(deps)]
    for name in ("stronghold_rs","serde_json"):
        lib, = deps.glob("lib"+name+"-*.rlib")
        args.extend(["--extern",name+"="+str(lib)])
    subprocess.run(args+["-C","codegen-units=1","-C","opt-level=3","-C","lto=fat",
                         "-C","link-arg=/STACK:33554432","--out-dir",str(folder),str(SOURCE)],check=True)


def _check_fields(node,path=()):
    if isinstance(node,list):
        for child in node:
            _check_fields(child,path+("[]",))
    elif isinstance(node,dict):
        for key,value in node.items():
            if key=="team":
                # Public team-wide buff marker, e.g. self-heal.
                require(path==("st","effects","[]","data") and type(value) is bool,"unmasked team")
            require(key not in ("seed","rng","pool","stats","diyStock","command:ally","tm","trials",
                                "pairs","outcome","lifeEnd","hcl","labels","options","teammate","result"),
                    "unmasked observation")
            _check_fields(value,path+(key,))


def prepare(q):
    req = dict(requests(q))["field"]
    st = req["st"]
    require(set(st)<=ALLOWED and st["boss"] is True and len(st["picks"])==16
            and st["picks"][:15]==[None]*15 and st["picks"][15] is not None,"missing preview")
    require(set(req["us"])=={"steps","refreshes","buys","sells"}
            and all(type(n) is int and n>=0 for n in req["us"].values()),"unknown economy counters")
    require(all(type(v) in (int,float) or (k=="team:touch" and type(v) is bool)
                for k,v in st["counters"].items()),"unknown per-seat counter")
    _check_fields(req)
    json.dumps(req,allow_nan=False)
    req["summons"] = True
    return req


def signature(board):
    """Keep every original operator ID but compare split stacks by semantic identity."""
    features(board)
    return sorted((pos,facing,kind,cid,owner if kind=="token" else uid)
                  for uid,pos,facing,kind,cid,owner in board)


def validate(base,after):
    features(base)
    features(after)
    require(operators(base)==operators(after) and stacks(base)==stacks(after),"roster drift")
    a,b = {p[0]:p for p in base},{p[0]:p for p in after}
    require(a.keys()==b.keys(),"identity drift")
    changed = [p for u,p in b.items() if p!=a[u]]
    require(len(changed)==1 and changed[0][3]=="chess" and changed[0][1] not in {p[1] for p in base},
            "not a direct move")


def compare(body, result, observation):
    if "error" in result:
        return dict(status=result["error"],base=False,singles=None)
    boards = result["boards"]
    require(result["check"]["bonds"]==[] and type(result["check"]["cap"]) is int
            and result["check"]["cap"]==0
            and 1<=len(boards)<=5,"failed placement checks")
    before = {p["u"]:p["id"] for _,p in body["st"]["board"] if p["k"]=="chess"}
    require(before==operators(boards[0]),"swap")
    for pair in result["links"]:
        require(type(pair) is list and len(pair)==2 and pair[0]!=pair[1]
                and all(type(i) is int and i in before for i in pair),
                "unbound link")
    keys = [signature(b) for b in boards]
    for i,layout in enumerate(boards[1:],1):
        validate(boards[0],layout)
        require(keys[i] not in keys[:i],"duplicate proposal")
    expected = [signature(a["board"]) for a in observation["options"] if a["kind"] in ("keep","single")]
    matching = keys[0]==expected[0]
    return dict(status="ok",base=matching,singles=(keys==expected if len(expected)>1 else None),
                literal=boards[0]==observation["options"][0]["board"])


def records(archive,split):
    plan = read(archive/split/"frozen.json",SPLITS[split])
    rows,_ = samples(archive,split=="train")
    for g,r in zip(plan["groups"],rows,strict=True):
        require(g["seed"]==r["seed"] and g["cohort"]==r["cohort"],"wrong opening")
        if not r.get("observation"):
            continue
        path = archive/split/str(r["seed"])/"boards.jsonl"
        raw = path.read_bytes()
        frames = [json.loads(l) for l in raw.splitlines()[-4:]]
        rec, = [z for z in frames if z["q"]["st"]["round"]==15 and z["q"]["st"]["band"]=="band_bonus"]
        require(rec["q"]["st"]["seed"]==r["seed"] and rec["a"]["board"]==r["observation"]["options"][0]["board"],
                "changed frame")
        yield r,rec["q"],sha256(raw).hexdigest()


def environment(plan):
    common = {k:plan["banks"]["standard"][k] for k in VARIABLES}
    require(all(all(v[k]==x for k,x in common.items()) for v in plan["banks"].values()),"team-specific setting")
    net = Path(common["ECON_GEN_RS"]).with_name("econ-v0.4.0")
    for p in (net,net.with_suffix(".0.json"),Path(common["ECON_GEN_RS"]),Path(common["ECON_STAKE_TAB"])):
        require(digest(p)==plan["networks"][p.name],"model drift")
    env = {k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR","PATH","TEMP","TMP")}
    env.update(common,OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",RAYON_NUM_THREADS="1",CUDA_VISIBLE_DEVICES="")
    return env,net


def run(archive,exe,out,split,save):
    plan = read(archive/split/"frozen.json",SPLITS[split])
    env,net = environment(plan)
    jobs = list(records(archive,split))
    bodies = [prepare(q) for _,q,_ in jobs]
    payload = b"".join(json.dumps(x,separators=(",",":")).encode()+b"\n" for x in bodies)
    result = subprocess.run([str(exe),str(net)],input=payload,env=env,cwd=exe.parent,
                            capture_output=True,timeout=300,check=True)
    output,elapsed = [],[]
    for i,((row,_,source),body,line) in enumerate(zip(jobs,bodies,result.stdout.splitlines(),strict=True)):
        rep = json.loads(line)
        require(rep["index"]==i,"response order")
        elapsed.append(rep["elapsedUs"])
        check = compare(body,rep["result"],row["observation"])
        output.append(dict(seed=row["seed"],source=source,**check,answer=rep["result"]))
    info = dict(split=split,archive=SPLITS[split],worker=digest(exe),inputs=sha256(payload).hexdigest(),
                sources={p.name:digest(p) for p in (SOURCE,SOURCE.with_name("ark_scout_direct.rs"),Path(__file__))},
                offline=True,deviceInputs=0,verifiedLive=False,deployed=False,rows=output)
    out.mkdir(parents=True,exist_ok=True)
    pin = seal(out/(split+".json"),info,save)
    if save:
        seal(out/(split+"-timing.json"),dict(pin=pin,elapsedUs=elapsed),True)
    print(split,pin,Counter((r["status"],r["base"],r["singles"]) for r in output),
          "microseconds median",sorted(elapsed)[len(elapsed)//2],flush=True)


if __name__=="__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("archive",type=Path)
    ap.add_argument("out",type=Path)
    ap.add_argument("mode",choices=("build","save","verify"))
    args = ap.parse_args()
    native = args.out.resolve()/"native"
    if args.mode=="build":
        compile_worker(native)
    else:
        for split in SPLITS:
            run(args.archive,native/"ark_personal.exe",args.out,split,args.mode=="save")
