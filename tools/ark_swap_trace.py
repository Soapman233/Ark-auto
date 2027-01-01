"""Reproduce a missing UID on a second, read-only instrumented build of the simulator."""
from argparse import ArgumentParser
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from alpha040_branch_build import BASE, SOURCE, digest, sources
import ark_swap_trial as trial
from ark_swap_trial import audit, require, read

MARK="    g.bot_resolve_temp();\n    // the layout tools"
WATCH="""    let trace_in = crate::prepjson::state(g);
    g.bot_resolve_temp();
    eprintln!("ARK_TEMP {}", json!([trace_in,crate::prepjson::state(g)]));
    // the layout tools"""


def build(verify):
    inp=dict(sources=sources()["sources"],change=WATCH)
    key=hashlib.sha256(json.dumps(inp,sort_keys=True).encode()).hexdigest()[:16]
    root=BASE/("ark-temp-"+key)
    exe=root/"target/release/sh_env.exe"
    info=root/"trace.json"
    if not root.exists() and not verify:
        root.mkdir()
        for name in inp["sources"]:
            (root/name).parent.mkdir(exist_ok=True,parents=True)
            shutil.copy2(SOURCE/name,root/name)
        for name in ("LICENSE","NOTICE.md"):
            if (BASE/name).is_file():
                shutil.copy2(BASE/name,root/name)
        p=root/"src/coop.rs"
        src=p.read_text("utf8")
        require(src.count(MARK)==1,"Unknown overflow handler")
        p.write_text(src.replace(MARK,WATCH),encoding="utf8",newline="\n")
    for name,val in inp["sources"].items():
        text=(root/name).read_text("utf8")
        if name=="src/coop.rs":
            require(text.count(WATCH)==1,"Unexpected diagnostic hook")
            text=text.replace(WATCH,MARK)
        require(hashlib.sha256(text.encode()).hexdigest()==val,"Different source "+name)
    if not verify and not info.exists():
        subprocess.run(["cargo","build","--locked","--offline","--release","--jobs","4","--bin","sh_env"],
                       cwd=root,env=dict(os.environ,CARGO_TARGET_DIR=str(root/"target")),check=True)
        trial.branch.save(info,dict(inputs=inp,engine=digest(exe)))
    audit.match(read(info),dict(inputs=inp,engine=digest(exe)),"Different trace build")
    return exe


def holdings(st):
    found={}
    for piece in [*st["hand"],*st["temp"],*(p for _,p in st["board"])]:
        if piece and piece["k"]=="chess":
            uid=piece["u"]
            require(uid not in found and type(uid) is int and uid>0,"Bad trace inventory")
            found[uid]=piece["id"]
    return found


def unpack(path):
    records=[]
    with (path/"boards.jsonl").open(encoding="utf8") as f:
        for line in f:
            r=json.loads(line)
            a=r["a"]
            for v in [a["lc"],*a["sw"]]:
                if v:
                    v.pop("ms",None)
            records.append(r)
    return records


def corroborate(folder,plan,group,files):
    from ark_hidden_audit import raw
    seed=group["seed"]
    trace=folder/"trace"/str(seed)
    engine=build(True)
    spec=trial.collect.invocation(engine,trace,plan,group)
    spec["engine"]=digest(engine)
    audit.match(read(trace/"plan.json"),spec,"Unknown replay")
    original=folder/"original"/str(seed)
    replay=read(trace/"games.json")["games"]
    audit.match(trial.previous.game_states(read(original/"games.json")["games"]),
                trial.previous.game_states(replay),"Different replay trajectory")
    for name in files:
        require(digest(trace/name)==digest(original/name),"Different replay tensor "+name)
    frames=unpack(trace)
    audit.match(unpack(original),frames,"Different preparation replay")
    audit.match(unpack(folder/"candidate"/str(seed)),frames,"Changed preparation")
    table={}
    for pre,post in raw(trace,b"ARK_TEMP "):
        key=(pre["seed"],pre["band"],pre["round"])
        require(key==(post["seed"],post["band"],post["round"]) and key not in table,"Different seat")
        table[key]=pre,post
    return table


def launch(source,prior,root,folder,seed):
    plan=trial.freeze(source,prior,root)
    audit.match(read(folder/"frozen.json"),plan,"Unregistered openings")
    group,=[g for g in plan["groups"] if g["seed"]==seed]
    engine=build(False)
    dest=folder/"trace"/str(seed)
    spec=trial.collect.invocation(engine,dest,plan,group)
    spec["engine"]=digest(engine)
    trial.collect.run(dest,spec)
    print(dest)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","prior","root","folder"):
        cli.add_argument(k,type=Path)
    cli.add_argument("seed",type=int)
    a=cli.parse_args()
    launch(a.source.resolve(),a.prior.resolve(),a.root.resolve(),a.folder.resolve(),a.seed)
