"""Follow-up experiment: end economy only on a verified full formation at risk.

The first 20 games are previously inspected. Additional starts use disjoint
seed ranges. All actions and results are simulator-only.
"""
from hashlib import sha256
import subprocess
from alpha_bond_hold import OUT as HOLD, render as prior, require, read, COUNT as OLD_COUNT, FIRST as OLD_FIRST

OUT=HOLD.parent/"close"
FIRST=1811200000
COUNT=32


def render():
    src=prior()
    for a,b in (
        ("assessment088/hold","assessment088/close"),
        (f"replay.length+{OLD_COUNT}",f"replay.length+{COUNT}"),
        (f"unseen:{OLD_COUNT}",f"unseen:{COUNT}"),
        (f"replay[index]:{OLD_FIRST}+",f"replay[index]:{FIRST}+"),
        ("if(arm==='candidate'&&signal){","if(arm==='candidate'&&signal&&roster.formed===true){"),
        ("for(const k of new Set([signal.index,signal.end])){","for(const k of [signal.end]){"),
    ):
        require(src.count(a)==1,"Missing stage: "+a)
        src=src.replace(a,b)
    return src


def run():
    OUT.mkdir(exist_ok=True,parents=True)
    script=OUT/"close.mjs"
    data=render().encode()
    if not script.exists():
        with script.open("xb") as stream:
            stream.write(data)
    require(script.read_bytes()==data,"Changed script")
    for cmd in ("--register","--baseline","--candidate","--report"):
        subprocess.run(["node",str(script),cmd],check=True)
    require(read(OUT/"summary.json")["code"]==sha256(data).hexdigest(),"Wrong experiment")


if __name__=="__main__":
    run()
