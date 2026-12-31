"""Build a separate offline AlphaArk 0.4.0 sampler without editing the original tree."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/".runtime/alpha040"
SOURCE = BASE/"engine"
ADAPTER = Path(__file__).with_suffix(".rs").with_name("alpha040_explore.rs")
FILES = {"src/env.rs":"8566d45b284d95605cb3ff4d58556f8d000aee1cd2078a65939da3baae7d2fb6",
         "src/coop.rs":"11e2b5b09cd8d512bfb31478e9c1f4b019b1108762eae79afaa5305fd38a435d",
         "Cargo.toml":"f8fe0f1307c9378ae409c9eac4933473606bcad289a1eac99bc332cd86e25ecf",
         "Cargo.lock":"2b8b1dc9237a1e0126e7d7d077d3938de5d344b3b51e69d9da885964e23fc15b"}


def digest(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def location():
    tag = hashlib.sha256(ADAPTER.read_bytes()+Path(__file__).read_bytes()).hexdigest()[:14]
    return BASE/("ark-explore-"+tag)


def executable():
    return location()/"target/release/sh_env.exe"


def verified():
    binary = executable()
    manifest = json.loads((location()/"adapter.json").read_bytes())
    if (digest(binary) != manifest["binary"] or manifest["inputs"] != FILES
            or digest(ADAPTER) != manifest["adapter"]):
        raise ValueError("Exploration sampler changed")
    return binary


def build():
    out = location()
    if (out/"adapter.json").is_file():
        return verified()
    for name, sha in FILES.items():
        data = (SOURCE/name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("Unrecognized AlphaArk source "+name)
    if not out.exists():
        out.mkdir()
        shutil.copytree(SOURCE/"src", out/"src")
        for name in ("Cargo.toml","Cargo.lock"):
            shutil.copy2(SOURCE/name, out/name)
        for name in ("LICENSE", "NOTICE.md"):
            if (BASE/name).is_file():
                shutil.copy2(BASE/name,out/name)
        shutil.copy2(ADAPTER, out/"src/ark_auto.rs")
        source = out/"src/env.rs"
        text = source.read_text(encoding="utf8")
        marker = "        let mut logits = logits;\n        if let Some((bid, bias)) = core_bias(g)"
        if text.count(marker) != 1:
            raise ValueError("Cannot identify sampling site")
        call = "        ark_auto::adjust(g.band_id.as_deref(), g.round, tok.as_ref(), cands, &mut logits);"
        text = text.replace(marker,marker.replace("\n","\n"+call+"\n"))
        source.write_text(text+'\n#[path="ark_auto.rs"]\nmod ark_auto;\n',encoding="utf8",newline="\n")
    if digest(out/"src/ark_auto.rs") != digest(ADAPTER):
        raise ValueError("Incomplete sampler source")
    env = dict(os.environ, CARGO_TARGET_DIR=str(out/"target"))
    subprocess.run(["cargo","build","--release","--locked","--offline","--jobs","4","--bin","sh_env"],
                   cwd=out,env=env,check=True)
    report = dict(inputs=FILES,adapter=digest(ADAPTER),binary=digest(executable()),
                  patched=digest(out/"src/env.rs"))
    (out/"adapter.json").write_text(json.dumps(report, indent=2)+"\n",encoding="utf8")
    return verified()


if __name__ == "__main__":
    print(build())
