"""Build a separate single-step sale experiment. Keep the field adapter intact."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_guard_build as guard
from ark_guard_build import base, first, shield

ADAPTER = Path(__file__).with_name("ark_defer.rs")


def build(*, verify=False):
    sources = first.sources()["sources"]
    files = [first.ADAPTER,guard.ADAPTER,ADAPTER,Path(__file__),Path(base.__file__),
             base.seats.RECEIPT,Path(base.seats.__file__),Path(shield.__file__)]
    inputs = dict(sources=sources,adapters={p.name:base.digest(p) for p in files})
    key = sha256(json.dumps(inputs,sort_keys=True).encode()).hexdigest()[:16]
    root = base.BASE / ("ark-defer-" + key)
    exe = root/"target/release/sh_env.exe"
    manifest = root/"adapter.json"
    create = not verify and not root.exists()
    if create:
        root.mkdir()
        for name in ("LICENSE","NOTICE.md"):
            if (base.BASE/name).is_file():
                shutil.copy2(base.BASE/name,root/name)
    local = {"src/ark_branch.rs":first.ADAPTER, "src/ark_guard_field.rs":guard.ADAPTER}
    for name in (*sources,*local):
        data = local.get(name,base.SOURCE/name).read_bytes().replace(b"\r\n",b"\n")
        if name not in local and sha256(data).hexdigest()!=sources[name]:
            raise ValueError("Wrong original "+name)
        data = shield.transform(name,data)
        if name=="src/env.rs":
            if data.count(b"ark_shield")!=3 or data.count(b"ark_shield::pick(")!=1:
                raise ValueError("Unexpected call site")
            data = data.replace(b"ark_shield::pick(",b"ark_guard_field::defer(")
            data = data.replace(b"ark_shield",b"ark_guard_field")
        if name=="src/ark_guard_field.rs":
            data += b"\n"+ADAPTER.read_bytes().replace(b"\r\n",b"\n")
        out = root/name
        if create:
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_bytes(data)
        if out.read_bytes()!=data:
            raise ValueError("Changed source "+name)
    if not verify and not manifest.exists():
        subprocess.run(["cargo","build","--locked","--offline","--release","--jobs","2","--bin","sh_env"],
                       cwd=root,env=dict(os.environ,CARGO_TARGET_DIR=str(root/"target")),check=True)
        manifest.write_text(json.dumps(dict(inputs=inputs,binary=base.digest(exe)),indent=2),encoding="utf8")
    if json.loads(manifest.read_bytes())!=dict(inputs=inputs,binary=base.digest(exe)):
        raise ValueError("Unverified simulator")
    return exe


if __name__=="__main__":
    print(build())
