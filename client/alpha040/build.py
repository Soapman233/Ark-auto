"""Build the portable AlphaArk v0.4.0 bridge from the pinned checkout.

Requires .runtime/alpha040 at 74913c77c39fb62aa1d7f22954b843c08bc1e6d1
with its patched Stronghold-Protocol data. No device access or model download.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
UP = ROOT / ".runtime/alpha040"
OUT = ROOT / ".runtime/ark-full/ArkHarness/engines/alpha040"
WORK = ROOT / ".runtime/alpha040-build"
FILES = [
    "engine/tables_v3_1_1.json", "engine/diy_v3_1_1.json", "data/loadout_v3_1_1.json",
    "data/bossrules_mode_multi_abyss.json", "data/pool/diy_pool.json", "data/simdata_v3_1_1_diy_p1.json",
]
VERSION = UP / "third_party/Stronghold-Protocol/data/versions/act3autochess-v3_1_1"


def data_files():
    files = {name: UP / name for name in FILES}
    for name in ("enemy_buffs_multi_abyss.json", "enemy_buffs_single20.json"):
        files[name] = UP / "training/econ/full" / name
    for p in (UP / "training/econ/versions/v3_1_1").rglob("*.json"):
        files[p.relative_to(UP).as_posix()] = p
    for p in VERSION.glob("*.json"):
        files["version/" + p.name] = p
    return files


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fingerprint(files):
    pairs = "".join(f"{name} {digest(p)}\n" for name, p in sorted(files.items()))
    return sha256(pairs.encode()).hexdigest()


def main():
    engine = UP / "engine"
    code = {p.relative_to(engine).as_posix(): p for p in (engine / "src").rglob("*") if p.suffix in (".rs", ".json")}
    code.update({p: engine / p for p in ("Cargo.toml", "Cargo.lock")})
    data = data_files()
    if (fingerprint(code), fingerprint(data)) != (
        "7e3a07ed4d8bbced5f463ae97be6b63f33f1855dfc56e0184288bdbbf726b948",
        "5606e840e1c00dc3e1f2316a536c4759c8dc13a56495a386d7399354d03fe4dc",
    ):
        raise ValueError("Expected pristine v0.4.0 engine and fixed version data (use LF)")
    for name, p in code.items():
        target = WORK / name
        source = p.read_bytes()
        if name == "src/version.rs":
            # The upstream constant uses the absolute build machine checkout.
            old = b'concat!(env!("CARGO_MANIFEST_DIR"), "/../training/econ/")'
            if source.count(old) != 1:
                raise ValueError("unexpected directory constant")
            source = source.replace(old, b'"training/econ/"')
        target.parent.mkdir(exist_ok=True, parents=True)
        if not target.exists() or target.read_bytes() != source:
            target.write_bytes(source)
    entry = WORK / "src/bin/ark_alpha040.rs"
    entry.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(Path(__file__).with_name("main.rs"), entry)
    env = dict(os.environ, CARGO_PROFILE_RELEASE_DEBUG="0", CARGO_PROFILE_RELEASE_LTO="off",
               CARGO_PROFILE_RELEASE_CODEGEN_UNITS="16", CARGO_TARGET_DIR=str(WORK / "target"),
               CARGO_ENCODED_RUSTFLAGS=f"--remap-path-prefix={ROOT}=.")
    subprocess.run(["cargo", "build", "--release", "--locked", "--bin", "ark_alpha040"],
                   cwd=WORK, env=env, check=True)
    data["ark_alpha040.exe"] = WORK / "target/release/ark_alpha040.exe"
    for name, p in data.items():
        (OUT / name).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(p, OUT / name)
    manifest = {name: digest(p) for name, p in sorted(data.items())}
    (OUT / "assets.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode())
    print("AlphaArk engine", manifest["ark_alpha040.exe"], len(manifest), "files")


if __name__ == "__main__":
    main()
