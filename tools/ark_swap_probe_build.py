"""Link a local probe against the existing portable engine build. Never copy into the client."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/"client/alpha040/main.rs"
PROBE=Path(__file__).with_name("ark_swap_probe.rs")
DEPS=ROOT/".runtime/alpha040-build/target/release/deps"
MARK="return prepjson::answer(sh, gc, &q);"


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def build(dest):
    original=SOURCE.read_text(encoding="utf8")
    if original.count(MARK)!=1:
        raise ValueError("Unexpected native entry")
    patched=original.replace(MARK,"return ark_swap_probe::capture(sh, gc, &q, coop);")
    patched+='\nmod ark_swap_probe;\n'
    dest.mkdir(parents=True,exist_ok=False)
    entry=dest/"probe.rs"
    entry.write_text(patched,encoding="utf8",newline="\n")
    shutil.copyfile(PROBE,dest/PROBE.name)
    exe=dest/"probe.exe"
    args=["rustc","--edition=2021","-C","opt-level=2","-L","dependency="+str(DEPS)]
    libs={}
    for name in ("stronghold_rs","serde","serde_json"):
        lib,=DEPS.glob("lib"+name+"-*.rlib")
        libs[lib.name]=digest(lib)
        args.extend(["--extern",name+"="+str(lib)])
    subprocess.run([*args,str(entry),"-o",str(exe)],cwd=dest,check=True)
    record=dict(libraries=libs,entry=digest(SOURCE),probe=digest(PROBE),binary=digest(exe),offline=True)
    (dest/"build.json").write_text(json.dumps(record,indent=2),encoding="utf8")
    print(exe)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("dest",type=Path)
    build(cli.parse_args().dest.resolve())
