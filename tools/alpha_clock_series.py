"""Paired four-seat test with extra desktop cold quotes. No game or network calls."""
import argparse
from collections import Counter
from hashlib import sha256
import os
import subprocess

import alpha_joint_series as prior
from alpha_joint_series import read, require, compare, timing
from alpha_clock_policy import OUT

WEIGHT = "01a6488ea4b0bcb75f09a4b2d9e645b977780b7adaba53992681a0aa6cde0b7f"
PLANS = {"replay": (1794800000, 26), "holdout": (1800300000, 52)}


def render(series):
    first, balanced = PLANS[series]
    raw = prior.SOURCE.read_bytes()
    require(sha256(raw).hexdigest() == prior.VERSION, "Frozen 079 harness required")
    src = raw.decode()
    # Reuse the previous locked match loop without modifying an already
    # registered job. Only the budget check, trace and trial settings change.
    for key in ("import('../", "from '../lib/", "new URL('../"):
        src = src.replace(key, key.replace("../", "../../../../"))
    src = src.replace("from './", "from '../../../../tools/")
    changes = [
        ("assessment079/executable", "assessment080/" + series),
        ("assessment078/learn", "assessment080/clock-policy"), (prior.ORIGINAL, WEIGHT),
        ("first=1794800000", f"first={first}"),
        ("length:38", f"length:{balanced+12}"), ("index<26", f"index<{balanced}"),
        ("balanced:26", f"balanced:{balanced}"),
        ("[[0,26],[26,38]]", f"[[0,{balanced}],[{balanced},{balanced+12}]]"),
        ("workers:2", "workers:4"), ("Math.min(2,queue", "Math.min(4,queue"),
        ("078 clock + style", "079 action clock + style + joint cold quotes before trade"),
        ("const sources=[", "const sources=['tools/joint_timed_choice.mjs','tools/joint_cold_budget.mjs',"
                           "'client/data/joint-reserves.json',"),
        ("const i=stop??(biased?best:desktopPick(s,ps,cands,best,sold)),a=cands[i].act;",
         """const proposed=stop??(biased?best:desktopPick(s,ps,cands,best,sold));
      const {index:i,quote}=applyQuote(ps,cands,proposed,!!cfg.isBoss,+left.toFixed(3),
         [...m.disabledBonds,...(rules.inactiveBondIds??[])]);
      const a=cands[i].act;"""),
        ("cut:cut&&best!==i,", "quote,cut:(cut||!!quote?.veto)&&best!==i,"),
        ("styled:!cut&&best!==i", "styled:!cut&&best!==proposed")
    ]
    for key, value in changes:
        require(src.count(key) == 1, "Unexpected harness revision " + key)
        src = src.replace(key, value)
    return "import {applyQuote} from '../../../../tools/joint_timed_choice.mjs';\n" + src


def verify_step(step):
    """Check dispatch and reprice the reported class without looking ahead."""
    from desktop_clock import _COLD
    options, pick = step["options"], step["selectedIndex"]
    require(type(pick) is int and 0 <= pick < len(options) and options[pick] == step["selected"],
            "Selected index mismatch")
    quote = step["quote"]
    if quote is None:
        require(step["selected"]["kind"] not in {"buy","sell","equip"}, "Unpriced trade")
        return
    proposal = quote["proposed"]
    require(type(proposal) is int and 0 <= proposal < len(options), "Invalid proposed index")
    original = options[proposal]
    name = quote["name"]
    require(original["kind"] in ("buy","sell","equip") and name in _COLD
            and name.split("+")[0] == original["kind"], "Inconsistent trade type")
    price = _COLD[name]
    window = quote["evidence"]["window"]
    if window is not None:
        spec = {"buy+merge": ("twoCopies",32.9), "buy+bonus": ("twoPairs",44.7)}.get(name)
        require(spec == (window["reason"], window["price"]) and window["base"] == price
                and window["slot"] == original["idx"], "Inconsistent merge price")
        price = window["price"]
    reserve = 26 if step["round"] >= 14 else 12
    require(step["reserve"] == reserve and quote["seconds"] == reserve + price, "Inconsistent quote")
    end = next((i for i, action in enumerate(options) if action["kind"] == "end"), None)
    legal = end is not None and step["deploy"] > 0
    require(step["withoutEnd"] is (end is None) and quote["legalEnd"] is legal, "End availability")
    veto = legal and step["left"] <= quote["seconds"]
    require(quote["veto"] is veto and pick == (end if veto else proposal), "Budget dispatch differs from receipt")


def inspect(directory, arm, n):
    fields = Counter()
    paths = [directory/arm/f"{i:02d}.json" for i in range(n)]
    for path in paths:
        game = read(path)
        seen = False
        for step in game["trace"]:
            verify_step(step)
            quote = step["quote"]
            if quote is None:
                continue
            fields[quote["name"]] += 1
            fields["unknown"] += int(quote["evidence"].get("reason") == "unknown")
            if quote["evidence"].get("window"):
                fields[quote["evidence"]["window"]["reason"]] += 1
            if quote["veto"]:
                fields["veto_" + quote["name"]] += 1
                seen = True
        fields["gamesChanged"] += int(seen)
    return dict(classes=dict(fields), time=timing(paths))


def run(series, verify_only=False):
    selected = read(OUT/"selection.json")
    require(selected["sha256"] == WEIGHT and selected["deployment"] is False, "Wrong policy")
    directory = OUT.parent/series
    script = directory/"clock.mjs"
    code = render(series).encode()
    if not verify_only:
        directory.mkdir(parents=True, exist_ok=True)
        if not script.exists():
            with script.open("xb") as stream:
                stream.write(code)
    require(script.read_bytes() == code, "Registered script changed")
    env = dict(os.environ, ARK_EXECUTABLE_MODEL_ROOT=str(OUT), ARK_EXECUTABLE_VARIANT="candidate")
    for flag in (["report"] if verify_only else ["register", "baseline", "candidate", "report"]):
        subprocess.run(["node", str(script), "--"+flag], cwd=prior.ROOT, env=env, check=True)
    summary = read(directory/"summary.json")
    pairs = summary["pairs"]
    _, cut = PLANS[series]
    n = cut + 12
    require(summary["baseHash"] == selected["reference"] and summary["candidateHash"] == WEIGHT
            and len(pairs) == n and len({row["seed"] for row in pairs}) == n
            and all(row[k]["verified"] for row in pairs for k in ("baseline","candidate")), "Incomplete")
    return dict(balanced=compare(pairs[:cut]), xiexu=compare(pairs[cut:]),
                baseline=inspect(directory,"baseline",n), candidate=inspect(directory,"candidate",n))


if __name__ == "__main__":
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", choices=PLANS)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(args.series, args.verify_only), indent=2))
