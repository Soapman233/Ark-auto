"""Stop the pinned offline funding adapter after N sales, then use the full policy."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_fund_build as fund
from ark_fund_build import base

SOURCE = "6be613f959256ff6ee30c274e2f443651914b7d7a477dc704f20a7bd8445242e"


def adapter():
    if base.digest(fund.ADAPTER)!=SOURCE:
        raise ValueError("Funding source changed")
    text = fund.ADAPTER.read_text(encoding="utf8")
    for old,new in (
        ("    gap: usize,", "    gap: usize,\n    sales: usize,"),
        ("if step < p.step || step > p.step + p.gap + 1 {",
         "assert!((1..=p.gap).contains(&p.sales));\n    if step < p.step || step > p.step + p.sales {"),
    ):
        if text.count(old)!=1:
            raise ValueError("Unknown training adapter")
        text = text.replace(old,new)
    return text.encode()


def build(*,verify=False):
    rust = adapter()
    inputs = dict(sources=base.sources()["sources"],adapter=sha256(rust).hexdigest(),
                  receipts=base.digest(base.RECEIPT),parent=base.digest(Path(base.__file__)),
                  upstream=base.digest(Path(fund.__file__)),builder=base.digest(Path(__file__)))
    key = sha256(json.dumps(inputs,sort_keys=True).encode()).hexdigest()[:16]
    root = base.BASE/("ark-prefix-"+key)
    exe,manifest = root/"target/release/sh_env.exe",root/"adapter.json"
    create = not root.exists() and not verify
    if create:
        root.mkdir()
        for name in ("LICENSE","NOTICE.md"):
            if (base.BASE/name).is_file():
                shutil.copy2(base.BASE/name,root/name)
    for name in (*inputs["sources"],"src/ark_fund.rs"):
        if name=="src/ark_fund.rs":
            body = rust
        else:
            body = (base.SOURCE/name).read_bytes().replace(b"\r\n",b"\n")
            if sha256(body).hexdigest()!=inputs["sources"][name]:
                raise ValueError("Engine drift "+name)
        if name=="src/env.rs":
            if body.count(base.MARK.encode())!=1:
                raise ValueError("Unknown decision site")
            body = body.replace(base.MARK.encode(),(fund.HOOK+base.MARK).encode())+fund.TAIL.encode()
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
        raise ValueError("Unverified prefix actor")
    return exe


if __name__=="__main__":
    print(build())
