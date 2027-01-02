"""Build a local R10 second-step actor without touching the first-step control."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_guard_build as guard
from ark_guard_build import base

ADAPTER = Path(__file__).with_name("ark_second.rs")


def build(*, verify=False):
    parent = guard.build(verify=True).parents[2]
    receipt = parent / "adapter.json"
    sources = json.loads(receipt.read_bytes())["inputs"]["sources"]
    inputs = dict(parent=base.digest(receipt), adapter=base.digest(ADAPTER), builder=base.digest(Path(__file__)))
    key = sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = base.BASE / ("ark-second-" + key)
    exe = root / "target/release/sh_env.exe"
    manifest = root / "adapter.json"
    create = not verify and not root.exists()
    if create:
        root.mkdir()
        for name in ("LICENSE", "NOTICE.md"):
            if (parent/name).is_file():
                shutil.copy2(parent/name, root/name)
    for name in (*sources, "src/ark_branch.rs", "src/ark_guard_field.rs"):
        data = (parent/name).read_bytes()
        if name == "src/env.rs":
            if data.count(b"ark_guard_field::pick(") != 1:
                raise ValueError("Unknown R10 call site")
            data = data.replace(b"ark_guard_field::pick(", b"ark_guard_field::pair(")
        if name == "src/ark_guard_field.rs":
            data += b"\n" + ADAPTER.read_bytes().replace(b"\r\n", b"\n")
        target = root / name
        if create:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if target.read_bytes() != data:
            raise ValueError("Changed source " + name)
    if not verify and not manifest.exists():
        subprocess.run(["cargo", "build", "--locked", "--offline", "--release", "--jobs", "4", "--bin", "sh_env"],
                       cwd=root, env=dict(os.environ, CARGO_TARGET_DIR=str(root/"target")), check=True)
        manifest.write_text(json.dumps(dict(inputs=inputs, binary=base.digest(exe)), indent=2), encoding="utf8")
    if json.loads(manifest.read_bytes()) != dict(inputs=inputs, binary=base.digest(exe)):
        raise ValueError("Unverified second-action actor")
    return exe


if __name__ == "__main__":
    print(build())
