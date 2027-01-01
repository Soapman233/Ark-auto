"""Compile the original buy adapter with court protection in an isolated engine."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch_build as first
import ark_buy_retain_build as base

ADAPTER = Path(__file__).with_name("ark_shield.rs")


def transform(name, data):
    if name == "src/env.rs":
        if data.count(base.MARK.encode()) != 1:
            raise ValueError("Unknown choice site")
        hook = base.HOOK.replace("ark_buy_retain", "ark_shield")
        tail = '\n#[path="ark_branch.rs"]\nmod ark_branch;\n#[path="ark_shield.rs"]\nmod ark_shield;\n'
        return data.replace(base.MARK.encode(), (hook + base.MARK).encode()) + tail.encode()
    if name == "src/coop.rs":
        body = base.instrument(data.decode())
        gate = "&& (10..=14).contains(&g.round)"
        if body.count(gate) != 1:
            raise ValueError("Unknown timing site")
        return body.replace(gate, "&& (8..=14).contains(&g.round)").encode()
    return data


def build(*, verify=False):
    inputs = dict(sources=first.sources()["sources"], branch=base.digest(first.ADAPTER),
                  adapter=base.digest(ADAPTER), builder=base.digest(Path(__file__)),
                  clock=base.digest(Path(base.__file__)), receipt=base.digest(base.seats.RECEIPT),
                  instrument=base.digest(Path(base.seats.__file__)))
    key = sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = base.BASE / ("ark-shield-" + key)
    manifest = root / "adapter.json"
    exe = root / "target/release/sh_env.exe"
    create = not verify and not root.exists()
    if create:
        root.mkdir()
        for name in ("LICENSE","NOTICE.md"):
            if (base.BASE/name).is_file():
                shutil.copy2(base.BASE/name, root/name)
    local = {"src/ark_branch.rs": first.ADAPTER, "src/ark_shield.rs": ADAPTER}
    for name in (*inputs["sources"], *local):
        data = local.get(name, base.SOURCE/name).read_bytes().replace(b"\r\n", b"\n")
        if name not in local and sha256(data).hexdigest() != inputs["sources"][name]:
            raise ValueError("Wrong original " + name)
        data = transform(name, data)
        target = root/name
        if create:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if target.read_bytes() != data:
            raise ValueError("Changed source " + name)
    if not verify and not manifest.exists():
        subprocess.run(["cargo","build","--locked","--offline","--release","--jobs","2","--bin","sh_env"],
                       cwd=root, env=dict(os.environ,CARGO_TARGET_DIR=str(root/"target")), check=True)
        manifest.write_text(json.dumps(dict(inputs=inputs,binary=base.digest(exe)),indent=2),encoding="utf8")
    if json.loads(manifest.read_bytes()) != dict(inputs=inputs,binary=base.digest(exe)):
        raise ValueError("Unverified simulator")
    return exe


if __name__ == "__main__":
    print(build())
