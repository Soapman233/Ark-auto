"""Isolated offline R15 layout experiment. Leave AlphaArk and the live client intact."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch_build import BASE, SOURCE, digest, sources

ADAPTER = Path(__file__).with_name("ark_hidden.rs")
PATCHES = [
    ("fn prep_finish(g: &mut Game,", "fn prep_finish<'d>(seat:usize, forks:&mut Vec<Game<'d>>, g: &mut Game<'d>,"),
    ("            let rec = crate::prepfin::plans(",
     "            if seat == 0 { *forks = ark_hidden::alternatives(g,seat); }\n            let rec = crate::prepfin::plans("),
    ("        let lc_on = ", "        let mut forks=vec![];\n        let lc_on = "),
    ("            prep_finish(&mut c.seats[i],", "            prep_finish(i,&mut forks,&mut c.seats[i],"),
    ("        if r == d.boss_round() { for &i in &alive",
     "        ark_hidden::replay(&c,forks,runs[0].lc.last(),&sim,&pairs,seed,team_lp,&lp_at_final);\n"
     "        if r == d.boss_round() { for &i in &alive"),
]


def instrument(src):
    for mark, replacement in PATCHES:
        if src.count(mark) != 1:
            raise ValueError("Unrecognized co-op engine site: "+mark)
        src = src.replace(mark, replacement)
    return src+'\n#[path="ark_hidden.rs"]\nmod ark_hidden;\n'


def build(*, verify=False):
    inputs = dict(sources=sources()["sources"], adapter=digest(ADAPTER), builder=digest(Path(__file__)))
    key = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = BASE/("ark-hidden-"+key)
    exe = root/"target/release/sh_env.exe"
    manifest = root/"adapter.json"
    if not root.exists() and not verify:
        root.mkdir()
        for f in inputs["sources"]:
            (root/f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SOURCE/f, root/f)
        for name in ("LICENSE", "NOTICE.md"):
            if (BASE/name).is_file():
                shutil.copy2(BASE/name, root/name)
        shutil.copy2(ADAPTER, root/"src/ark_hidden.rs")
        coop = root/"src/coop.rs"
        coop.write_text(instrument(coop.read_text(encoding="utf8")), encoding="utf8", newline="\n")
    for name, sha in inputs["sources"].items():
        body = (root/name).read_text(encoding="utf8")
        if name == "src/coop.rs":
            original = (SOURCE/name).read_text(encoding="utf8")
            if body != instrument(original):
                raise ValueError("Unrecognized layout experiment")
            body = original
        if hashlib.sha256(body.encode()).hexdigest() != sha:
            raise ValueError("Changed source "+name)
    if digest(root/"src/ark_hidden.rs") != inputs["adapter"]:
        raise ValueError("Changed hidden adapter")
    if not verify and not manifest.exists():
        subprocess.run(["cargo","build","--locked","--offline","--release","--jobs","4","--bin","sh_env"],
                       cwd=root, env=dict(os.environ, CARGO_TARGET_DIR=str(root/"target")), check=True)
        manifest.write_text(json.dumps(dict(inputs=inputs,binary=digest(exe)), indent=2),encoding="utf8")
    if json.loads(manifest.read_bytes()) != dict(inputs=inputs,binary=digest(exe)):
        raise ValueError("Unknown hidden engine")
    return exe


if __name__=="__main__":
    print(build())
