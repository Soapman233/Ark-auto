"""Build the independent offline training set using the catalog's commander per style."""
from hashlib import sha256
from pathlib import Path
import subprocess

import alpha_clock_series as clock
from alpha_joint_series import require, read, timing

ROOT = clock.prior.ROOT
OUT = ROOT/"runs/desktop/assessment081/formation-train"
FIRST = 1802700000


def render():
    base = clock.render("holdout")
    for key, text in [
        ("assessment080/holdout", "assessment081/formation-train"),
        ("band='band_bonus'", "band='per-style'"),
        ("async function play(s,seed,expected){", "async function play(s,seed,expected){const band=s.commander;"),
        ("first=1800300000", f"first={FIRST}"),
        ("length:64","length:38"), ("index<52?","index<26?"), ("balanced:52","balanced:26"),
        ("[[0,52],[52,64]]","[[0,26],[26,38]]"),
        ("const sources=[", "const sources=['tools/joint_pending_offer.mjs','tools/joint_formation_view.mjs',"),
        ("const {index:i,quote}=applyQuote", "const {index:quoted,quote}=applyQuote"),
        ("const a=cands[i].act;", """const {index:i,pending}=applyPending(capturePending(ps),cands,quoted,quote,
        +left.toFixed(3),reserve,ps.deployCount);
      const roster=observeFormation(s,ps);
      const a=cands[i].act;"""),
        ("trace.push({round,phase", "trace.push({roster,pending,round,phase"),
        ("quote,cut:(cut||", "quote,cut:(cut||pending.veto||"),
        ("rounds.push({round:", "rounds.push({roster:observeFormation(s,ps),round:"),
    ]:
        require(base.count(key) == 1, "Unrecognized source "+key)
        base = base.replace(key, text)
    # This stage extracts reference traces only. Never run an arbitrary arm.
    base = base[:base.index("    else if(cmd==='--candidate')")] + """
    else throw Error('Use --register or --baseline');
  }
}
"""
    return ("import {capturePending,applyPending} from '../../../../tools/joint_pending_offer.mjs';\n"
            "import {observeFormation} from '../../../../tools/joint_formation_view.mjs';\n"+base)


def collect():
    OUT.mkdir(parents=True, exist_ok=True)
    src, script = render().encode(), OUT/"collect.mjs"
    if not script.exists():
        with script.open("xb") as f:
            f.write(src)
    require(script.read_bytes() == src, "Changed recording code")
    for arg in ("--register","--baseline"):
        subprocess.run(["node",str(script),arg],cwd=ROOT,check=True)
    plan, folder = read(OUT/"plan.json"), OUT/"baseline"
    files = [folder/f"{i:02d}.json" for i in range(38)]
    require(read(folder/"completed.json")["files"] == [sha256(p.read_bytes()).hexdigest() for p in files],
            "Incomplete stage")
    for job, path in zip(plan["jobs"],files,strict=True):
        row = read(path)
        require(row["style"] == job["style"] and row["loaded"] == plan["baseHash"] and
                row["result"]["verified"] is True and row["result"]["unsupportedLinks"] == 0, "Invalid game")
        for step in row["trace"]:
            pending = step["pending"]
            i = pending["proposed"]
            clock.verify_step(dict(step,selectedIndex=i,selected=step["options"][i]))
            if pending["veto"]:
                require(step["selected"]["kind"]=="end" and pending["legalEnd"]
                        and pending["base"] < step["left"] <= pending["limit"], "Bad veto")
            else:
                require(step["selectedIndex"] == i, "Unexpected replacement")
    print(timing(files))


if __name__ == "__main__":
    collect()
