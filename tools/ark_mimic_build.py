"""Extend a verified, isolated overflow simulator with the mimic capacity rule."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_overflow_build as base
from ark_overflow_mimic import families

EXTRA = Path(__file__).with_name("ark_mimic.rs")


def extend(original, ids):
    # Keep the original two-pass choice, End, receipts, timing and seat gates.
    # Only the capacity-aware pass excludes non-merging mimic candidates.
    changes = (
        ("fn choose(cands:", "fn choose(tok: &Toks, cands:", 1),
        ("choose(cands, logits,", "choose(tok, cands, logits,", 2),
        ("let n = grant(c);", "let n = card_grant(tok, c, j);", 1),
        ("!sale && grant(&cands[a]) == 0",
         "!sale && grant(&cands[a]) == 0 && !(cands[a].t == T_EQUIP && cands[a].i == 92)", 1),
        ("let n = grant(&cands[proposed]);",
         "let n = card_grant(tok, &cands[proposed], proposed);", 1),
    )
    for old, new, count in changes:
        if original.count(old) != count:
            raise ValueError("Unknown selection site " + old)
        original = original.replace(old, new)
    return original + "\nconst NORMAL: &[u16] = &" + json.dumps(ids) + ";\n" + EXTRA.read_text("utf8")


def build(*, verify=False):
    previous = base.build(verify=True).parents[2]
    table = families()
    ids = [0] + [table[i][0] for i in range(1, len(table)+1)]
    inputs = dict(parent=base.digest(previous/"adapter.json"), ids=ids,
                  builder=base.digest(Path(__file__)), extension=base.digest(EXTRA))
    key = sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = base.BASE / ("ark-mimic-" + key)
    exe = root / "target/release/sh_env.exe"
    manifest = root / "adapter.json"
    create = not verify and not root.exists()
    if create:
        root.mkdir()
        for name in ("LICENSE", "NOTICE.md"):
            if (previous/name).is_file():
                shutil.copy2(previous/name, root/name)
    sources = json.loads((previous/"adapter.json").read_bytes())["inputs"]["sources"]
    for name in (*sources, "src/ark_overflow.rs"):
        data = (previous/name).read_bytes()
        if name == "src/ark_overflow.rs":
            data = extend(data.decode().replace("\r\n", "\n"), ids).encode()
        path = root/name
        if create:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if path.read_bytes() != data:
            raise ValueError("Changed source " + name)
    if not verify and not manifest.exists():
        subprocess.run(["cargo", "build", "--locked", "--offline", "--release", "--jobs", "2",
                        "--bin", "sh_env"], cwd=root, check=True,
                       env=dict(os.environ, CARGO_TARGET_DIR=str(root/"target")))
        manifest.write_text(json.dumps(dict(inputs=inputs, binary=base.digest(exe)), indent=2), encoding="utf8")
    if json.loads(manifest.read_bytes()) != dict(inputs=inputs, binary=base.digest(exe)):
        raise ValueError("Unverified simulator")
    return exe


if __name__ == "__main__":
    print(build())
