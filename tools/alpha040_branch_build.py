"""Build the isolated, single-decision fork of the local offline simulator."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_explore_build import BASE, FILES, SOURCE, digest

ADAPTER = Path(__file__).with_name("alpha040_branch.rs")
MARK = "        (a, logp, value, Some(logits))"
HOOK = """        let (a, logp) = ark_branch::pick(g.seed, g.band_id.as_deref(), g.round, phase,
                                            *dec_n, cfg.greedy, cands, a, logp);
"""


def sources():
    hashes = {}
    for f in [SOURCE/"Cargo.toml", SOURCE/"Cargo.lock", *sorted((SOURCE/"src").rglob("*"))]:
        if not f.is_file():
            continue
        path = f.relative_to(SOURCE).as_posix()
        hashes[path] = hashlib.sha256(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    if any(hashes.get(path) != expected for path, expected in FILES.items()):
        raise ValueError("Unknown AlphaArk version")
    return dict(sources=hashes, adapter=digest(ADAPTER), builder=digest(Path(__file__)))


def build():
    inputs = sources()
    key = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = BASE/("ark-branch-"+key)
    exe = root/"target/release/sh_env.exe"
    manifest = root/"adapter.json"
    if manifest.exists():
        old = json.loads(manifest.read_bytes())
        if old["inputs"] != inputs or old["binary"] != digest(exe):
            raise ValueError("Simulator changed")
        return exe
    if not root.exists():
        root.mkdir()
        for f in inputs["sources"]:
            (root/f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SOURCE/f, root/f)
        for f in ("LICENSE", "NOTICE.md"):
            if (BASE/f).is_file():
                shutil.copy2(BASE/f, root/f)
        shutil.copy2(ADAPTER, root/"src/ark_branch.rs")
        path = root/"src/env.rs"
        src = path.read_text(encoding="utf8")
        if src.count(MARK) != 1:
            raise ValueError("Unrecognized decision site")
        path.write_text(src.replace(MARK, HOOK + MARK) + '\n#[path="ark_branch.rs"]\nmod ark_branch;\n',
                        encoding="utf8", newline="\n")
    for path, expected in inputs["sources"].items():
        raw = (root/path).read_bytes().replace(b"\r\n", b"\n")
        if path == "src/env.rs":
            raw = raw.replace(HOOK.encode(), b"").removesuffix(b'\n#[path="ark_branch.rs"]\nmod ark_branch;\n')
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("Mismatched local source " + path)
    if digest(root/"src/ark_branch.rs") != inputs["adapter"]:
        raise ValueError("Mismatched branch adapter")
    subprocess.run(["cargo","build","--locked","--offline","--release","--jobs","4","--bin","sh_env"],
                   cwd=root, env=dict(os.environ, CARGO_TARGET_DIR=str(root/"target")), check=True)
    manifest.write_text(json.dumps(dict(inputs=inputs, binary=digest(exe)), indent=2), encoding="utf8")
    return exe


if __name__ == "__main__":
    print(build())
