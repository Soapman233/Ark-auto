"""Isolated Rust fork with same-round funding decisions and native receipts."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_hold_build as base

ADAPTER = Path(__file__).with_name("ark_fund.rs")
HOOK = base.HOOK.replace("ark_hold::","ark_fund::").replace("g.temp_empty(), ","")
TAIL = base.TAIL.replace("ark_hold","ark_fund")


def build(*,verify=False):
    inputs = dict(sources=base.sources()["sources"],adapter=base.digest(ADAPTER),receipts=base.digest(base.RECEIPT),
                  parent=base.digest(Path(base.__file__)),builder=base.digest(Path(__file__)))
    key = sha256(json.dumps(inputs,sort_keys=True).encode()).hexdigest()[:16]
    root = base.BASE/("ark-fund-"+key)
    exe = root/"target/release/sh_env.exe"
    manifest = root/"adapter.json"
    create = not root.exists() and not verify
    if create:
        root.mkdir()
        for name in ("LICENSE","NOTICE.md"):
            if (base.BASE/name).is_file():
                shutil.copy2(base.BASE/name,root/name)
    for name in (*inputs["sources"],"src/ark_fund.rs"):
        if name=="src/ark_fund.rs":
            body = ADAPTER.read_bytes()
        else:
            body = (base.SOURCE/name).read_bytes().replace(b"\r\n",b"\n")
            if sha256(body).hexdigest()!=inputs["sources"][name]:
                raise ValueError("Changed simulator source "+name)
        if name=="src/env.rs":
            if body.count(base.MARK.encode())!=1:
                raise ValueError("Unknown decision site")
            body = body.replace(base.MARK.encode(),(HOOK+base.MARK).encode())+TAIL.encode()
        if name=="src/coop.rs":
            body = base.instrument(body.decode()).encode()
        path = root/name
        if create:
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(body)
        if path.read_bytes()!=body:
            raise ValueError("Source drift "+name)
    if not verify and not manifest.exists():
        subprocess.run(["cargo","build","--locked","--offline","--release","--jobs","4","--bin","sh_env"],
                       cwd=root,env=dict(os.environ,CARGO_TARGET_DIR=str(root/"target")),check=True)
        manifest.write_text(json.dumps(dict(inputs=inputs,binary=base.digest(exe)),indent=2),encoding="utf8")
    if json.loads(manifest.read_bytes())!=dict(inputs=inputs,binary=base.digest(exe)):
        raise ValueError("Unverified offline actor")
    return exe


if __name__=="__main__":
    print(build())
