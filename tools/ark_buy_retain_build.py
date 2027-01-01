"""Build a local, isolated sustained R10–14 simulator from the pinned engine."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_hold_build as seats
from alpha040_branch_build import BASE, MARK, SOURCE, digest, sources

ADAPTER = Path(__file__).with_name("ark_buy_retain.rs")
HOOK = """        let (a, logp) = ark_buy_retain::pick(g.seed, g.band_id.as_deref(), g.round, phase, *dec_n,
                            cfg.greedy, tok.as_ref(), cands, &logits, a, logp);
"""
TAIL = '\n#[path="ark_buy_retain.rs"]\nmod ark_buy_retain;\n'


def instrument(src):
    body = seats.instrument(src)
    start, end = "    let phase = g.prep_phase();", "    let act = cands[k].act.clone();"
    if body.count(start) != 1 or body.count(end) != 1:
        raise ValueError("Unknown economic timing sites")
    before = """    let ark_clock = (g.band_id.as_deref() == Some("band_bonus") && (10..=14).contains(&g.round))
        .then(std::time::Instant::now);
"""
    after = """    if let Some(started) = ark_clock {
        let elapsed_ns = started.elapsed().as_nanos() as u64;
        eprintln!("ARK_COST {}", json!({"seed":g.seed,"round":g.round,"step":sr.dec_n - 1,"ns":elapsed_ns}));
    }
"""
    return body.replace(start, before + start).replace(end, after + end)


def build(*, verify=False):
    inputs = dict(sources=sources()["sources"], adapter=digest(ADAPTER), receipt=digest(seats.RECEIPT),
                  builder=digest(Path(__file__)), instrument=digest(Path(seats.__file__)))
    key = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = BASE / ("ark-buy-retain-" + key)
    exe = root / "target/release/sh_env.exe"
    manifest = root / "adapter.json"
    create = not verify and not root.exists()
    if create:
        root.mkdir()
        for name in ("LICENSE", "NOTICE.md"):
            if (BASE / name).is_file():
                shutil.copy2(BASE / name, root / name)
        (root / "src").mkdir()
        shutil.copy2(ADAPTER, root / "src/ark_buy_retain.rs")
    for name, sha in inputs["sources"].items():
        data = (SOURCE / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("Unverified source " + name)
        if name == "src/coop.rs":
            data = instrument(data.decode()).encode()
        if name == "src/env.rs":
            if data.count(MARK.encode()) != 1:
                raise ValueError("Unknown decision site")
            data = data.replace(MARK.encode(), (HOOK + MARK).encode()) + TAIL.encode()
        path = root / name
        if create:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if path.read_bytes() != data:
            raise ValueError("Changed isolated source " + name)
    if digest(root / "src/ark_buy_retain.rs") != inputs["adapter"]:
        raise ValueError("Changed intervention code")
    if not verify and not manifest.exists():
        subprocess.run(["cargo", "build", "--locked", "--offline", "--release", "--jobs", "2",
                        "--bin", "sh_env"], cwd=root, check=True,
                       env=dict(os.environ, CARGO_TARGET_DIR=str(root / "target")))
        manifest.write_text(json.dumps(dict(inputs=inputs, binary=digest(exe)), indent=2), encoding="utf8")
    if json.loads(manifest.read_bytes()) != dict(inputs=inputs, binary=digest(exe)):
        raise ValueError("Unverified binary")
    return exe


if __name__ == "__main__":
    print(build())
