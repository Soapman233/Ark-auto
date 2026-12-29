"""Run or verify frozen four-seat experiments. All data and generated runners stay local."""
import argparse
from hashlib import sha256
import json
from math import comb
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "runs/desktop/assessment079"
SOURCE = ROOT / "tools/compare_joint_executable.mjs"
VERSION = "647df9abe7a89bfd2de17d5424969e1658b3cb9316513bf3a6d19d648f5d713b"
ORIGINAL = "ce8db946fed15f1ae94c0d1fcf701ae9afb7d5e896cbf8ff01ba7fb4a2b86d40"
TEMPO = "10246f7207b7c2c6c305def7a99b4b0a58cfe07a3a00910aa098818513aed0ce"
CHAIN = "4848300dfb6ee08dca56496cb4418aeeebd9d1748a99b4e51f85c97ebbacfcf8"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def read(file):
    return json.loads(file.read_bytes())


def runner(series):
    # The first two plans hash the exact JS file. Retain it verbatim and make
    # only the fixed cohort and location substitutions needed by the replicas.
    code = SOURCE.read_bytes()
    require(sha256(code).hexdigest() == VERSION, "Unexpected experiment source")
    if series == "executable":
        return SOURCE
    require(series in ("repeat", "confirm"), "Unknown series")
    final = series == "confirm"
    code = code.decode("utf8")
    changes = [("import('../", "import('../../../../"), ("from './", "from '../../../../tools/"),
               ("from '../lib/", "from '../../../../lib/"), ("new URL('../", "new URL('../../../../"),
               ("assessment079/executable", "assessment079/" + series),
               ("1794800000", "1797100000" if final else "1796000000"),
               ("assessment078/learn", "assessment079/chain" if final else "assessment079/tempo"),
               (ORIGINAL, CHAIN if final else TEMPO)]
    if final:
        changes.extend([("length:38", "length:64"), ("index<26", "index<52"),
                        ("balanced:26", "balanced:52"), ("[[0,26],[26,38]]", "[[0,52],[52,64]]"),
                        ("workers:2", "workers:4"), ("Math.min(2,queue", "Math.min(4,queue")])
    for old, new in changes:
        require(old in code, "Missing registration field")
        code = code.replace(old, new)
    path = WORK / series / (series + ".mjs")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with path.open("xb") as output:
            output.write(code.encode())
    require(path.read_bytes() == code.encode(), "Registered evaluation runner changed")
    return path


def sign_test(gains, losses):
    n = gains + losses
    return min(1., 2 * sum(comb(n, k) for k in range(min(gains, losses)+1)) / 2**n)


def compare(rows):
    require(len({r["seed"] for r in rows}) == len(rows) and rows, "Missing or duplicate opening")
    metrics = {}
    for key in ("win", "hidden", "formed", "alive"):
        pairs = [(r["baseline"][key], r["candidate"][key]) for r in rows]
        require(all(type(v) is bool for pair in pairs for v in pair), "Nonboolean outcome")
        gains = sum(b and not a for a,b in pairs)
        losses = sum(a and not b for a,b in pairs)
        metrics[key] = dict(reference=sum(a for a,_ in pairs), candidate=sum(b for _,b in pairs),
                            gains=gains, losses=losses, exactTwoSided=sign_test(gains, losses))
    return dict(paired=len(rows), **metrics)


def timing(paths):
    """Count a reserve breach once per round, even for consecutive mandatory offers.

    Check classified item costs against the actual desktop code on each observed
    state. This is a diagnostic only. We cannot infer outcomes after a changed pick.
    """
    from collections import Counter
    from desktop_clock import PrepClock
    counts = Counter()
    for file in paths:
        row = read(file)
        seen = set()
        trigger = None
        for step in row["trace"]:
            rnd, action = step["round"], step["selected"]
            kind = action["kind"]
            if kind != "offer":
                trigger = step
            if kind == "equip":
                # Private equipment only. No inference about the location of
                # the recipient or PC's extra cost for equipping a board unit.
                uid = action["item"]
                items = [p for p in step["equipment"] if p and p["uid"] == uid]
                require(len(items) == 1 and items[0]["kind"] == "item", "Ambiguous item")
                threshold = PrepClock().reserve({"name":"equip", "itemUid":uid}, step["left"],
                    rnd=rnd, boss=step["reserve"] == 26, view={"self":{"temp":items}})
                counts["equipment"] += 1
                if step["left"] < threshold:
                    counts["belowDesktopEquipBudget"] += 1
            if round(step["left"]*1000) - round(step["cost"]*1000) < step["reserve"]*1000 and rnd not in seen:
                seen.add(rnd)
                counts["breachRounds"] += 1
                counts["first_" + kind] += 1
                if trigger is not None and trigger["round"] == rnd:
                    counts["trigger_" + trigger["selected"]["kind"]] += 1
        counts["games"] += 1
    return dict(counts)


def run(series, name, verify_only):
    require(name in ("chain", "tempo") and (series != "confirm" or name == "chain"), "Unknown arm")
    selected = read(WORK / name / "selection.json")
    require(selected["deployment"] is False and selected["sha256"] == (TEMPO if name == "tempo" else CHAIN),
            "Use frozen candidate only")
    script = runner(series)
    variant = "candidate" if series != "executable" and (name == "tempo" or series == "confirm") else name
    env = dict(os.environ, ARK_EXECUTABLE_MODEL_ROOT=str(WORK / name), ARK_EXECUTABLE_VARIANT=variant)
    for flag in (["report"] if verify_only else ["register", "baseline", "candidate", "report"]):
        subprocess.run(["node", str(script), "--"+flag], cwd=ROOT, env=env, check=True)
    summary = read(WORK / series / (("" if variant == "candidate" else variant+"-") + "summary.json"))
    require(summary["baseHash"] == selected["reference"] and summary["candidateHash"] == selected["sha256"],
            "Unexpected model pair")
    pairs = summary["pairs"]
    cut = 52 if series == "confirm" else 26
    require(len(pairs) == cut + 12 and len({r["seed"] for r in pairs}) == len(pairs)
            and all(r["baseline"]["verified"] and r["candidate"]["verified"] for r in pairs)
            and all(r["style"] == "xiexu" for r in pairs[cut:]), "Incomplete pair")
    clocks = {arm:timing(WORK / series / arm / f"{i:02d}.json" for i in range(len(pairs)))
              for arm in ("baseline", variant)}
    return dict(balanced=compare(pairs[:cut]), xiexu=compare(pairs[cut:]), timeModel=clocks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", choices=("executable","repeat","confirm"))
    parser.add_argument("model", choices=("tempo","chain"))
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(args.series, args.model, args.verify_only), indent=2))
