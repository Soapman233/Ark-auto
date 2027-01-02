"""Isolated two-sale trial with the upstream four-player policy and inventory receipts."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch_build as branch
import ark_hold_build as ledger

digest = branch.digest
ADAPTER = Path(__file__).with_name("ark_series.rs")


def build(*, verify=False):
    inputs = dict(branch.sources(), series=digest(ADAPTER), ledger=digest(Path(ledger.__file__)),
                  receipt=digest(ledger.RECEIPT), inst=digest(Path(__file__)))
    key = sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = branch.BASE / ("ark-series-" + key)
    exe = root/"target/release/sh_env.exe"
    manifest = root/"adapter.json"
    create = not verify and not root.exists()
    if create:
        root.mkdir()
        for name in ("LICENSE", "NOTICE.md"):
            if (branch.BASE/name).is_file():
                shutil.copy2(branch.BASE/name, root/name)
    for name in (*inputs["sources"], "src/ark_series.rs"):
        if name == "src/ark_series.rs":
            body = ADAPTER.read_bytes()
        else:
            body = (branch.SOURCE/name).read_bytes().replace(b"\r\n", b"\n")
            if sha256(body).hexdigest() != inputs["sources"][name]:
                raise ValueError("Unexpected source " + name)
        if name == "src/env.rs":
            if body.count(branch.MARK.encode()) != 1:
                raise ValueError("Unknown decision site")
            body = body.replace(branch.MARK.encode(), (branch.HOOK.replace("ark_branch::","ark_series::")+branch.MARK).encode())
            body += b'\n#[path="ark_series.rs"]\nmod ark_series;\n'
        if name == "src/coop.rs":
            body = ledger.instrument(body.decode()).encode()
        target = root/name
        if create:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        if target.read_bytes() != body:
            raise ValueError("Changed simulator source " + name)
    if not verify and not manifest.exists():
        subprocess.run(["cargo", "build", "--locked", "--offline", "--release", "--jobs", "4", "--bin", "sh_env"],
                       cwd=root, env=dict(os.environ, CARGO_TARGET_DIR=str(root/"target")), check=True)
        manifest.write_text(json.dumps(dict(inputs=inputs, binary=digest(exe)), indent=2), encoding="utf8")
    if json.loads(manifest.read_bytes()) != dict(inputs=inputs, binary=digest(exe)):
        raise ValueError("Unverified simulator")
    return exe


if __name__ == "__main__":
    print(build())
