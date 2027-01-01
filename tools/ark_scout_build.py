"""Compile the hidden-round combat preview in a separate offline engine tree."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch_build import BASE, SOURCE, digest, sources

MARK = b"        if r == d.boss_round() { for &i in &alive"
HOOK = b"""        if Some(r) == d.hidden_round() && r != d.boss_round() {
            let options = ark_scout::run(sh, &mut c, &sim, team_lp);
            if !options.is_empty() {
                let ref0 = json!({"n":options.len(),"a":0});
                ark_hidden::replay(&c, options, Some(&ref0), &sim, &pairs, seed, team_lp, &lp_at_final);
            }
        }
"""
MODULES = b'\n#[path="ark_hidden.rs"] mod ark_hidden;\n#[path="ark_scout.rs"] mod ark_scout;\n'


def instrument(body):
    if body.count(MARK) != 1:
        raise ValueError("Expected one post-layout site")
    return body.replace(MARK, HOOK+MARK)+MODULES


def build(*, verify=False):
    files = {"src/"+n: Path(__file__).with_name(n) for n in ("ark_scout.rs", "ark_hidden.rs")}
    inputs = dict(sources=sources()["sources"], adapters={k:digest(v) for k,v in files.items()},
                  builder=digest(Path(__file__)))
    key = sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = BASE/("ark-scout-"+key)
    exe = root/"target/release/sh_env.exe"
    manifest = root/"adapter.json"
    create = not root.exists() and not verify
    if create:
        root.mkdir()
        for name in ("LICENSE", "NOTICE.md"):
            if (BASE/name).is_file():
                shutil.copy2(BASE/name, root/name)
    for name in (*inputs["sources"], *files):
        data = files.get(name,SOURCE/name).read_bytes().replace(b"\r\n", b"\n")
        if name not in files and sha256(data).hexdigest() != inputs["sources"][name]:
            raise ValueError("Unexpected source "+name)
        if name == "src/coop.rs":
            data = instrument(data)
        f = root/name
        if create:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        if f.read_bytes() != data:
            raise ValueError("Changed "+name)
    if not verify and not manifest.exists():
        subprocess.run(["cargo","build","--locked","--offline","--release","--jobs","5","--bin","sh_env"],
                       cwd=root, env=dict(os.environ,CARGO_TARGET_DIR=str(root/"target")),check=True)
        manifest.write_text(json.dumps(dict(inputs=inputs,binary=digest(exe)),indent=2),encoding="utf8")
    if json.loads(manifest.read_bytes()) != dict(inputs=inputs,binary=digest(exe)):
        raise ValueError("Unexpected engine")
    return exe


if __name__ == "__main__":
    print(build())
