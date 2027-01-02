"""Isolated offline all-openings branch engine. Leave the registered engine intact."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_scout_build as original


def proposals(src):
    start, end = b"fn moves(", b"fn evaluate("
    if src.count(start)!=1 or src.count(end)!=1 or src.index(start)>=src.index(end):
        raise ValueError("Unrecognized proposal source")
    return src[src.index(start):src.index(end)]


def build(*,verify=False):
    here = Path(__file__).resolve()
    def source(name):
        return here.with_name(name).read_bytes().replace(b"\r\n",b"\n")
    files = {"src/ark_hidden.rs":source("ark_hidden.rs"),"src/ark_scout.rs":source("ark_move.rs"),
             "src/moves.inc":proposals(source("ark_scout_direct.rs"))}
    info = dict(sources=original.sources()["sources"], adapters={p:sha256(v).hexdigest() for p,v in files.items()},
                builder=original.digest(here), hook=original.digest(Path(original.__file__)))
    key = sha256(json.dumps(info,sort_keys=True).encode()).hexdigest()[:16]
    home = original.BASE/("ark-move-"+key)
    create = not verify and not home.exists()
    if create:
        home.mkdir()
        for n in ("LICENSE","NOTICE.md"):
            if (original.BASE/n).is_file():
                shutil.copyfile(original.BASE/n,home/n)
    for name in (*info["sources"],*files):
        if name in files:
            data = files[name]
        else:
            data = (original.SOURCE/name).read_bytes().replace(b"\r\n",b"\n")
            if sha256(data).hexdigest()!=info["sources"][name]:
                raise ValueError("Changed original source")
            if name=="src/coop.rs":
                data = original.instrument(data)
        p = home/name
        if create:
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(data)
        if p.read_bytes()!=data:
            raise ValueError("Changed move engine source")
    manifest = home/"adapter.json"
    exe = home/"target/release/sh_env.exe"
    if not verify and not manifest.exists():
        subprocess.run(["cargo","build","--locked","--offline","--release","--jobs","5","--bin","sh_env"],
                       cwd=home,env=dict(os.environ,CARGO_TARGET_DIR=str(home/"target")),check=True)
        with manifest.open("x",encoding="utf8") as f:
            json.dump(dict(inputs=info,binary=original.digest(exe)),f)
    if json.loads(manifest.read_bytes())!=dict(inputs=info,binary=original.digest(exe)):
        raise ValueError("Changed move engine")
    return exe


if __name__=="__main__":
    print(build())
