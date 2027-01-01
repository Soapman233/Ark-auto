"""Build an isolated purchase and immediate deployment simulator with action receipts."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_shield_build as shield
from ark_shield_build import base, first

ADAPTER = Path(__file__).with_name("ark_guard_field.rs")


def build(*, verify=False):
    inputs = dict(sources=first.sources()["sources"], branch=base.digest(first.ADAPTER),
                  adapter=base.digest(ADAPTER), builder=base.digest(Path(__file__)),
                  clock=base.digest(Path(base.__file__)), receipt=base.digest(base.seats.RECEIPT),
                  instrument=base.digest(Path(base.seats.__file__)),hook=base.digest(Path(shield.__file__)))
    key = sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = base.BASE / ("ark-guard-field-" + key)
    exe = root / "target/release/sh_env.exe"
    manifest = root / "adapter.json"
    create = not verify and not root.exists()
    if create:
        root.mkdir()
        for name in ("LICENSE","NOTICE.md"):
            if (base.BASE/name).is_file():
                shutil.copy2(base.BASE/name, root/name)
    local = {"src/ark_branch.rs": first.ADAPTER,"src/ark_guard_field.rs": ADAPTER}
    for name in (*inputs["sources"],*local):
        data = local.get(name,base.SOURCE/name).read_bytes().replace(b"\r\n",b"\n")
        if name not in local and sha256(data).hexdigest() != inputs["sources"][name]:
            raise ValueError("Wrong original "+name)
        data = shield.transform(name,data)
        if name=="src/env.rs":
            if data.count(b"ark_shield")!=3:
                raise ValueError("Unknown activation sites")
            data = data.replace(b"ark_shield",b"ark_guard_field")
        target = root/name
        if create:
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(data)
        if target.read_bytes()!=data:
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
