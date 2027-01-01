"""Build and replay the partial search separately from the frozen simulator."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import sys
import subprocess

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_scout_seats as seats
import ark_rescue_trial as trial
from ark_own_experiment import read, samples, seal, require
from ark_scout_collect import digest

ADAPTER = Path(__file__).with_name("ark_rescue_preview.rs")
BASE = "8c5423a50a4b7fb408ff13d7ea0b53b1e1af45bfa6bb67a9a05a1f57d310c363"
MODEL = "2bfa399ce29c387152160aa152e66141ff2ba2194e9e4eff14378e857a536893"


def source(workers=2):
    # Instrument a private copy so old timed replays remain reproducible.
    base = seats.SOURCE.read_bytes().replace(b"\r\n",b"\n")
    require(sha256(base).hexdigest()==BASE,"Unverified seat reconstruction")
    code = base.decode()
    require(type(workers) is int and workers in (2,4),"Unexpected thread cap")
    if workers==4:
        bound = "!(1..=2).contains(&workers)"
        require(code.count(bound)==1,"Unexpected worker limit")
        code = code.replace(bound,"workers != 4")
    anchor = "        boards.truncate(1);"
    require(code.count(anchor)==1,"Unexpected baseline schedule")
    return "mod ark_rescue_preview;\n"+code.replace(anchor,anchor+"""
    } else if let Some(config) = q.get("partial") {
        if full { return None; }
        ark_rescue_preview::finish(config,&mut trials,&lost,run)?;""")


def build(folder,workers):
    folder.mkdir(parents=True,exist_ok=False)
    rust = folder/seats.SOURCE.name
    rust.write_bytes(source(workers).encode())
    for f in (seats.direct.SOURCE,ADAPTER):
        (folder/f.name).write_bytes(f.read_bytes())
    deps = seats.build(verify=True).parent/"deps"
    args = ["rustc", "--edition", "2021", "-L", "dependency="+str(deps)]
    for name in ("stronghold_rs","serde_json"):
        lib, = deps.glob("lib"+name+"-*.rlib")
        args.extend(["--extern",name+"="+str(lib)])
    subprocess.run(args+["-C","codegen-units=1","-C","opt-level=3","-C","lto=fat",
                         "-C","link-arg=/STACK:33554432","--out-dir",str(folder),str(rust)],check=True)


def check(reply,req,obs,model,confirm):
    if reply["timeout"]:
        require(reply["result"] is None,"Late decision")
        return dict(status="expired")
    result = reply["result"]
    active = [0]+[i for i,v in enumerate(req["others"],1) if v["alive"]]
    opts = [v for v in obs["options"] if v["kind"] in ("keep","single")]
    require(result["active"]==active and result["ways"]==obs["ways"] and result["life"]==obs["life"]
            and result["boards"]==[o["board"] for o in opts] and len(opts)==len(result["trials"]),
            "Reconstructed layout mismatch")
    used = set()
    def fight(i,k):
        require((i,k) not in used,"Double read")
        used.add((i,k))
        v = result["trials"][i][k]
        require(v is not None and v==opts[i]["trials"][k],"Fight mismatch")
        return v
    chosen = trial.rescue.select(model,confirm,result["ways"],list(range(1,len(opts))),fight)
    require(all(len(row)==6 for row in result["trials"]) and
            used=={(i,k) for i,row in enumerate(result["trials"]) for k,v in enumerate(row) if v is not None}
            and len(used)==chosen["cost"],"Wrong partial search")
    return dict(status="verified",**chosen)


def run(archive,trained,folder,split,mode,ms,workers):
    exe = folder/"ark_scout_seats.exe"
    require((folder/seats.SOURCE.name).read_bytes()==source(workers).encode()
            and all(digest(folder/f.name)==digest(f) for f in (ADAPTER,seats.direct.SOURCE)),
            "Adapter changed")
    model = read(trained/"model.json",MODEL)["model"]
    confirm = read(archive/"model.json",trial.WEIGHTS)
    rows,_ = samples(archive,split=="train")
    plan = seats.read(archive/split/"frozen.json")
    require(plan["engine"]==digest(seats.build(verify=True)) and plan["split"]==split
            and digest(archive/split/"frozen.json")==seats.read(archive/split/"verified.json")["plan"],
            "Unverified engine or groups")
    anchors = dict(binary=digest(exe),initial=digest(seats.SOURCE),adapter=digest(ADAPTER),
                   model=MODEL,simulator=plan["engine"],policy=digest(Path(trial.rescue.__file__)))
    for row in rows:
        options = row.get("observation",{}).get("options",[])
        if len(options)<2:
            continue
        seed = row["seed"]
        req = seats.request(archive/split/str(seed), workers=2, ms=ms)
        # The stock collector remains limited to two threads. This separate
        # binary is compiled for, and accepts, only the chosen trial budget.
        req["workers"] = workers
        req["partial"] = {k:model[k] for k in ("version","weights")}
        path = folder/f"{split}-{seed}-{ms}.json"
        if mode=="run" or mode=="resume" and not path.exists():
            require(not path.exists(),"Receipt exists")
            reply = seats.measure(exe,plan["banks"][row["cohort"]],req)
            seal(path,dict(anchors=anchors,request=req,response=reply,offline=True,deviceInputs=0),True)
        saved = seats.read(path)
        require(saved["request"]==req and saved["anchors"]==anchors and saved["offline"] is True
                and saved["deviceInputs"]==0,"Unbound receipt")
        response = saved["response"]
        require(response["timeout"] or response["wallUs"] < ms*1000,"Late partial result")
        report = check(response,req,row["observation"],model,confirm)
        print(seed,report,response["wallUs"],response["cpuUs"],flush=True)


if __name__=="__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("archive134",type=Path)
    p.add_argument("rescue",type=Path)
    p.add_argument("folder",type=Path)
    p.add_argument("mode",choices=("build","run","verify","resume"))
    p.add_argument("--split",choices=("train","development"),default="development")
    p.add_argument("--budget-ms",type=int,default=60000)
    p.add_argument("--workers",type=int,choices=(2,4),default=2)
    a = p.parse_args()
    if a.mode=="build":
        build(a.folder.resolve(),a.workers)
    else:
        run(a.archive134.resolve(),a.rescue.resolve(),a.folder.resolve(),a.split,a.mode,a.budget_ms,a.workers)
