"""Recompute each paired comparison and collect regressions. Never promotes a policy."""
import argparse
from collections import Counter
from itertools import zip_longest
import json
from pathlib import Path

import alpha_challenger as train

STUDIES = (
    ("direct", train.SPLITS, "js-eval", 1788206600),
    ("grouped", train.GROUP_SPLITS, "js-grouped", 1791600000),
    ("temporal", train.TEMPORAL_SPLITS, "js-temporal", 1793200000),
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def first_change(left, right):
    for i, (a,b) in enumerate(zip_longest(left, right), 1):
        if a is None or b is None or (a["round"],a["selected"]) != (b["round"],b["selected"]):
            return dict(step=i, reference=a, candidate=b)
    return None


def trial_audit(root, split):
    plan = train.read(root/"plan.json")
    require(all(plan[k] == v for k,v in split.items()), "Mismatched training plan")
    chosen = train.read(root/"selection.json")
    epochs = train.read(root/"fit.json")["epochs"]
    require(tuple(e["name"] for e in epochs) == train.CANDIDATES, "Missing epochs")
    for e in epochs:
        model = root/"weights"/e["name"]/"model"
        train.coop.verify(model, e["sha256"])
        train.coop.verify(model.with_suffix(".json"), train.coop.META)
    base = train.coop.HASHES[train.coop.TEST]
    require(chosen["reference"] == base and chosen["deployment"] is False, "Unexpected baseline or installation")
    for stage in ("validation","blind"):
        seed, n = split[stage]
        ref = train.read_rows(root/stage/"reference", n, seed)
        names = train.CANDIDATES if stage == "validation" else (chosen["name"],)
        reports = {k: train.comparison(ref, train.read_rows(root/stage/k, n, seed)) for k in names}
        require(reports == train.read(root/stage/"report.json"), "Result differs from raw games")
        if stage == "validation":
            best = max(reports, key=lambda k: train.ranking(reports[k]))
            require(best == chosen["name"] and chosen["sha256"] ==
                    next(e["sha256"] for e in epochs if e["name"] == best), "Model selection changed")
    return chosen, reports[chosen["name"]]


def desktop_audit(folder, first, chosen):
    plan = train.read(folder/"plan.json")
    summary = train.read(folder/"summary.json")
    require(plan["baseHash"] == chosen["reference"] == summary["baseHash"]
            and summary["candidateHash"] == chosen["sha256"] and plan["span"] == 500
            and plan["mode"] == train.coop.MODE and plan["team"] == ["legacy"]*3
            and train.coop.digest(folder/"plan.json") == summary["plan"], "Mismatched desktop registration")
    require(len(plan["jobs"]) == len(summary["pairs"]) == 26, "Missing desktop pairs")
    styles = Counter(p["style"] for p in plan["jobs"])
    require(len(styles) == 13 and set(styles.values()) == {2}, "Unexpected style allocation")
    lost = []
    for i, (job,pair) in enumerate(zip(plan["jobs"],summary["pairs"])):
        start = first + 500*i
        require(job == dict(index=i, style=pair["style"], start=start)
                and start <= pair["seed"] < start+500, "Changed opening window")
        arms = []
        for arm,key in (("baseline","reference"), ("candidate","sha256")):
            game = train.read(folder/arm/f"{i:02}.json")
            require(game["loaded"] == chosen[key] and game["seed"] == pair["seed"]
                    and game["style"] == pair["style"] and game["result"] == pair[arm]
                    and game["plan"] == summary["plan"] and game["code"] == summary["code"]
                    and game["opening"]["modeId"] == train.coop.MODE
                    and game["opening"]["bands"][0] == train.coop.BANDS[0]
                    and len(game["trace"]) == game["result"]["decisions"], "Trace mismatch")
            arms.append(game)
        a,b = arms
        require(a["opening"] == b["opening"], "Different opening")
        regressions = [k for k in ("win","hidden","formed","alive") if a["result"][k] and not b["result"][k]]
        if regressions:
            lost.append(dict(style=pair["style"], seed=pair["seed"], lost=regressions,
                             firstDifference=first_change(a["trace"], b["trace"])))
    for arm, totals in summary["totals"].items():
        games = [pair[arm] for pair in summary["pairs"]]
        for target, key in (("main","win"),("hidden","hidden"),("formed","formed"),
                            ("decisions","decisions"),("unsupportedLinks","unsupportedLinks")):
            require(sum(g[key] for g in games) == totals[target], "Desktop total mismatch")
        require(sum(g["win"] and g["formed"] for g in games) == totals["formedWins"], "Formation mismatch")
    return dict(totals=summary["totals"], regressions=lost)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=train.DEFAULT.parent)
    root = ap.parse_args().root
    result = {}
    used = set(range(train.SPLITS["train"][0], sum(train.SPLITS["train"])))
    for name, split, js, first in STUDIES:
        for seed, n in (split["validation"], split["blind"], (first, 26*500)):
            require(used.isdisjoint(range(seed,seed+n)), "Seed reuse")
            used.update(range(seed,seed+n))
        path = root/"learn"
        chosen, blind = trial_audit(path if name == "direct" else path/name, split)
        result[name] = dict(selection=chosen, blind=blind, desktop=desktop_audit(root/js, first, chosen))
    print(json.dumps(dict(offline=True, deployment=False, studies=result), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
