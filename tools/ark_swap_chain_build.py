"""Build an isolated replay executable with two ordered R13 interventions."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from alpha040_branch_build import BASE, SOURCE, MARK, HOOK, sources, digest

ADAPTER=Path(__file__).with_suffix(".rs").with_name("ark_swap_chain.rs")


def build(*,verify=False):
    inputs=dict(sources=sources()["sources"],adapter=digest(ADAPTER),hook=HOOK,
                builder=digest(Path(__file__)))
    key=hashlib.sha256(json.dumps(inputs,sort_keys=True).encode()).hexdigest()[:16]
    root=BASE/("ark-chain-"+key)
    manifest=root/"adapter.json"
    exe=root/"target/release/sh_env.exe"
    if not verify and not root.exists():
        root.mkdir()
        for name in inputs["sources"]:
            target=root/name
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(SOURCE/name,target)
        for name in ("LICENSE","NOTICE.md"):
            if (BASE/name).is_file():
                shutil.copy2(BASE/name,root/name)
        shutil.copy2(ADAPTER,root/"src/ark_branch.rs")
        p=root/"src/env.rs"
        body=p.read_text("utf8")
        if body.count(MARK)!=1:
            raise ValueError("Unknown selection site")
        p.write_text(body.replace(MARK,HOOK+MARK)+'\n#[path="ark_branch.rs"]\nmod ark_branch;\n',
                     encoding="utf8",newline="\n")
    for name,expected in inputs["sources"].items():
        body=(root/name).read_text("utf8")
        if name=="src/env.rs":
            if body.count(HOOK)!=1:
                raise ValueError("Missing replay hook")
            body=body.replace(HOOK,"").removesuffix('\n#[path="ark_branch.rs"]\nmod ark_branch;\n')
        if hashlib.sha256(body.encode()).hexdigest()!=expected:
            raise ValueError("Changed simulator "+name)
    if digest(root/"src/ark_branch.rs")!=inputs["adapter"]:
        raise ValueError("Changed replay")
    if not verify and not manifest.exists():
        subprocess.run(["cargo","build","--locked","--offline","--release","--jobs","3","--bin","sh_env"],
                       cwd=root,env=dict(os.environ,CARGO_TARGET_DIR=str(root/"target")),check=True)
        manifest.write_text(json.dumps(dict(inputs=inputs,binary=digest(exe)),indent=2),encoding="utf8")
    if json.loads(manifest.read_bytes())!=dict(inputs=inputs,binary=digest(exe)):
        raise ValueError("Unverified executable")
    return exe


if __name__=="__main__":
    print(build())
