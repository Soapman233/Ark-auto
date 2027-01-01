"""Four offline desktop projections per archived R15. No clicks or controller."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_route_experiment import samples, cost, read, require
from desktop_alpha040 import FILES, MANIFEST, project
from desktop_alpha import HASHES


def build(q):
    """Strip the actual match seed, future reveals and unobservable UID counter."""
    st = {k:v for k,v in q["st"].items() if k not in (
        "seed","rng","pool","stats","diyStock","picks","uidSeq","counters")}
    st["counters"] = {k:v for k,v in q["st"]["counters"].items() if k!="command:ally"}
    st["picks"] = [None]*15+[q["st"]["picks"][15]]
    def ids(p):
        if p:
            yield p["u"]
            for item in p.get("it",[]):
                yield from ids(item)
    field = [p for _,p in st["board"]]
    st["uidSeq"] = max(i for p in [*st["hand"],*st["temp"],*field] for i in ids(p))
    return dict(st=st,us=q["us"],summons=False,trial=False,search=False)


def requests(q):
    base = build(q)
    st = base["st"]
    require(st["round"]==15 and st["hidden"] is True and st["band"]=="band_bonus","wrong mode")
    board = [[p["u"],k,p["d"],p["k"],p["id"],p.get("o")] for k,p in st["board"]]
    held = set(cost.operators(board))|{p["u"] for p in st["hand"] if p and p["k"]=="chess"}
    old = st["econLinks"]
    hints = cost.active_links(board,old)
    for tag,links in (("raw",old),("held",[p for p in old if set(p)<=held]),("field",hints),("none",[])):
        yield tag,dict(base,st=dict(st,econLinks=links))


def run(kit,archive,out,save):
    from harness.catalog import load,NEWSIM_CATALOG
    from harness.planning.layout import layout_tiles
    gd = load(NEWSIM_CATALOG).for_mode("mode_multi_abyss")
    home = kit/"engines/alpha040"
    assets = samples.read(home/"assets.json",MANIFEST)
    def verify(root,path,expected):
        p = (root/path).resolve()
        require(p.is_relative_to(root) and sha256(p.read_bytes()).hexdigest()==expected,"changed desktop data")
    for name,digest in assets.items():
        verify(home,name,digest)
    name = "econ-v0.4.0"
    for k,v in {**FILES,name:HASHES[name]}.items():
        verify(kit/"models/alpha-ark",k,v)
    jobs = []
    for split in ("train","development"):
        rows,_ = samples.samples(archive,split=="train")
        for r in rows:
            options = (r.get("observation") or {}).get("options",[])
            if len(options)<2:
                continue
            seed = r["seed"]
            path = archive/split/str(seed)/"boards.jsonl"
            records = [json.loads(l) for l in path.read_bytes().splitlines()[-4:]]
            entry, = [x for x in records if x["q"]["st"]["round"]==15 and x["q"]["st"]["band"]=="band_bonus"]
            require(entry["q"]["st"]["seed"]==seed and entry["a"]["board"]==options[0]["board"],"wrong source")
            for tag,body in requests(entry["q"]):
                jobs.append((seed,tag,body,options[0]["board"]))
    env = {k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR","PATH","TEMP","TMP")}
    payload = b"".join(json.dumps(dict(q,id=i),separators=(",",":")).encode()+b"\n"
                       for i,(_,_,q,_) in enumerate(jobs))
    response = subprocess.run([str(home/"ark_alpha040.exe"),"coop"],cwd=home,env=env,input=payload,
                              check=True,capture_output=True,timeout=120)
    started,*replies = [json.loads(l) for l in response.stdout.splitlines()]
    require(started["ready"] and not started["missing"],"model unavailable")
    results = []
    def pieces(board):
        return {p[0]:p[1:] for p in board if p[3]=="chess"}
    def piece(p):
        return dict(uid=p["u"],id=p["id"],kind=p["k"]) if p else None
    for i,((seed,tag,q,original),reply) in enumerate(zip(jobs,replies,strict=True)):
        st,output = q["st"],reply["out"]
        require(reply["id"]==i and not output["swaps"],"unexpected reply or swap")
        board = output["board"]
        bad = [p for p in output["links"] if not set(p)<=set(pieces(board))]
        view = dict(board=[piece(p) for _,p in st["board"]],hand=list(map(piece,st["hand"])),
                    deployCap=st["cap"],deployTiles=layout_tiles(gd.stage(st["stage"]),"bossLeft"))
        try:
            project(view,output)
            ok = True
        except ValueError as exc:
            if not bad or str(exc)!="朝向关系与棋子不一致":
                raise
            ok = False
        results.append(dict(seed=seed,case=tag,request=st["econLinks"],board=board,links=output["links"],
                            bad=bad,ok=ok,match=pieces(board)==pieces(original),sw=output["swaps"]))
    for tag in ("raw","held","field","none"):
        print(tag,Counter((r["ok"],r["match"]) for r in results if r["case"]==tag))
    samples.seal(out,dict(offline=True,deviceInputs=0,deployed=False,verifiedLive=False,
                          inputHash=sha256(payload).hexdigest(),rows=results),save)


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    for key in ("kit","archive134","output"):
        parser.add_argument(key,type=Path)
    parser.add_argument("--save",action="store_true")
    args = parser.parse_args()
    kit = args.kit.resolve()
    sys.path.insert(0,str(kit))
    run(kit,args.archive134,args.output,args.save)
