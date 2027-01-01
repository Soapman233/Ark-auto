"""Build an isolated simulator with the repeat-sale experiment enabled."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch_build import BASE, MARK, SOURCE, digest, sources

ADAPTER = Path(__file__).with_name("ark_hold.rs")
HOOK = """        let (a, logp) = ark_hold::pick(g.seed, g.band_id.as_deref(), g.round, phase, *dec_n,
                            cfg.greedy, g.temp_empty(), tok.as_ref(), cands, &logits, a, logp);
"""
TAIL = '\n#[path="ark_hold.rs"]\nmod ark_hold;\n'


RECEIPT = Path(__file__).with_name("ark_hold_receipt.rs")
# Evaluate the decision and the successful application separately. Preserve the
# order of all upstream mutations, including automatic cleanup before the wave.
PATCHES = [
    ('    let act = cands[k].act.clone();',
     '    let act = cands[k].act.clone();\n    ark_receipt(g, sh, sr.dec_n - 1, "before", Some(&act), true);'),
    ('    if act == Act::End { ps.done = true; return; }',
     '    if act == Act::End { ark_receipt(g, sh, sr.dec_n - 1, "after", Some(&act), true); ps.done = true; return; }'),
    ('    let ok = g.apply_cand(&act);',
     '    let ok = g.apply_cand(&act);\n    ark_receipt(g, sh, sr.dec_n - 1, "after", Some(&act), ok);'),
    ('    g.bot_resolve_temp();',
     '    ark_receipt(g, sh, sr.dec_n, "layout", None, true);\n    g.bot_resolve_temp();\n'
     '    ark_receipt(g, sh, sr.dec_n, "cleanup", None, true);'),
    ('    crate::swapchoice::check_end(&mut sr.sw, g);',
     '    crate::swapchoice::check_end(&mut sr.sw, g);\n    ark_receipt(g, sh, sr.dec_n, "end", None, true);')
]


def instrument(src):
    for before, after in PATCHES:
        if src.count(before) != 1:
            raise ValueError("Unknown co-op application path")
        src = src.replace(before, after)
    return src + "\n" + RECEIPT.read_text(encoding="utf8")


def build(*, verify=False):
    inputs = dict(sources=sources()["sources"], adapter=digest(ADAPTER), receipts=digest(RECEIPT), builder=digest(Path(__file__)))
    key = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = BASE / ("ark-hold-"+key)
    exe = root / "target/release/sh_env.exe"
    manifest = root / "adapter.json"
    if not root.exists() and not verify:
        root.mkdir()
        for f in inputs["sources"]:
            (root/f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SOURCE/f, root/f)
        for name in ("LICENSE", "NOTICE.md"):
            if (BASE/name).is_file():
                shutil.copy2(BASE/name, root/name)
        shutil.copy2(ADAPTER, root / "src/ark_hold.rs")
        coop = root / "src/coop.rs"
        coop.write_text(instrument(coop.read_text(encoding="utf8")), encoding="utf8", newline="\n")
        path = root / "src/env.rs"
        src = path.read_text(encoding="utf8")
        if src.count(MARK) != 1:
            raise ValueError("Unrecognized greedy choice site")
        path.write_text(src.replace(MARK, HOOK+MARK)+TAIL, encoding="utf8", newline="\n")
    for name, sha in inputs["sources"].items():
        data = (root/name).read_bytes().replace(b"\r\n", b"\n")
        if name == "src/coop.rs":
            original = (SOURCE/name).read_text(encoding="utf8")
            if data != instrument(original).encode():
                raise ValueError("Changed receipt code")
            data = original.encode()
        if name == "src/env.rs":
            if data.count((HOOK+MARK).encode()) != 1 or not data.endswith(TAIL.encode()):
                raise ValueError("Missing hold adapter")
            data = data.replace(HOOK.encode(), b"").removesuffix(TAIL.encode())
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("Changed source "+name)
    if digest(root / "src/ark_hold.rs") != inputs["adapter"]:
        raise ValueError("Wrong hold adapter")
    if not manifest.exists() and not verify:
        subprocess.run(["cargo","build","--locked","--offline","--release","--jobs","4","--bin","sh_env"],
                       cwd=root, env=dict(os.environ, CARGO_TARGET_DIR=str(root/"target")), check=True)
        manifest.write_text(json.dumps(dict(inputs=inputs, binary=digest(exe)), indent=2), encoding="utf8")
    if json.loads(manifest.read_bytes()) != dict(inputs=inputs, binary=digest(exe)):
        raise ValueError("Unrecognized hold engine")
    return exe


if __name__ == "__main__":
    print(build())
