"""Trace subsequent sales after a chosen protection. Never consume this as policy input."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch import save
from alpha040_lineups import digest, read, require
from ark_hold_audit import receipts
from ark_hold_validate import MODEL


def follow(first, hits, steps):
    start, uid = first["step"], first["uid"]
    first_hit, = [r for r in hits if r["first"]]
    require(first_hit["step"] == start and first_hit["uid"] == uid and first_hit["reason"] == "protect"
            and type(uid) is int and uid > 0, "Unbound protection")
    decision, result = steps[start]
    require(result["ok"] and json.loads(decision["act"])["kind"] != "sell"
            and first_hit["chosen"] == decision["act"], "Unapplied override")
    reasons = {r["step"]:r["reason"] for r in hits if r["uid"] == uid}
    diag = dict(step=start, round=decision["round"], first=json.loads(decision["act"])["kind"],
                room=decision["room"], nextSale=None)
    for i in sorted(steps):
        if i <= start:
            continue
        before, after = steps[i]
        if json.loads(before["act"]) != dict(kind="sell", uid=uid) or not after["ok"]:
            continue
        require(any(x[0]==uid for x in before["cards"]) and all(x[0]!=uid for x in after["cards"])
                and after["sold"]>before["sold"], "Sale lacks matching removal")
        diag["nextSale"] = dict(round=before["round"], step=i, distance=i-start,
                                reason=reasons.get(i), room=before["room"])
        break
    return diag


def review(root, report):
    require(report["validationOnly"] is True and not report["verifiedLive"] and report["model"]==MODEL
            and report["plan"]==digest(root/"frozen.json"), "Unbound validation")
    rows = report["rows"]
    require([r["seed"] for r in rows]==[g["seed"] for g in read(root/"frozen.json")["groups"]],
            "Wrong seed order")
    cases = []
    for r in rows:
        require(r["outcome"]["learned"]==r["outcome"][r["selection"]["arm"]], "Changed outcome")
        if r["selection"]["arm"] != "pivot":
            continue
        seed = r["seed"]
        hits, steps, _ = receipts(root/str(seed)/"pivot",seed)
        diag = follow(r["info"]["pivot"]["first"],hits,steps)
        cases.append(dict(seed=seed, baseline=r["outcome"]["observe"], learned=r["outcome"]["learned"], **diag))
    return dict(offline=True, deviceInputs=0, validationOnly=True, deployed=False, cases=cases)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for arg in ("root","report","output"):
        cli.add_argument(arg, type=Path)
    args = cli.parse_args()
    result = review(args.root, read(args.report))
    save(args.output, result)
    print(len(result["cases"]), "checked")
