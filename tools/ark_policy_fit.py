"""Fit the offline Ark-Auto economic preference model using disjoint matches."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_policy as policy

METRICS = ("win", "hid", "hcl")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(p):
    return json.loads(p.read_bytes())


def reward(result):
    win, entry, clear = [result[k] for k in METRICS]
    require(all(type(x) is bool for x in (win,entry,clear)) and win >= entry >= clear,
            "Invalid team outcome")
    return sum(w*v for w,v in zip(policy.REWARDS,(win,entry,clear)))


def dataset(root, split, enriched):
    from alpha040_branch import team
    from ark_action_pairs import validate_actions, verify_cohort
    cfg = read(root/"config.json")
    train, valid = set(cfg["trainBlocks"]), set(cfg["validBlocks"])
    require(cfg["purpose"] == "preference-training-only" and cfg["offline"] is True
            and cfg["deviceInputs"] == 0 and cfg["verifiedLive"] is False
            and (cfg["main"], cfg["hiddenEntry"], cfg["hiddenWin"]) == policy.REWARDS
            and train and valid and not train & valid and train | valid == set(range(cfg["blocks"])),
            "Wrong purpose, outcomes or split")
    require(split in ("train","validation") and (split == "train" or not enriched), "No enrichment on validation")
    rows, digests, seen = [], {}, set()
    for i in sorted(train if split=="train" else valid):
        source = root/f"block{i}"
        seed = cfg["start"]+cfg["size"]*i
        expected = set(range(seed, seed+cfg["size"]))
        original = {}
        base_games = read(source/"base-run/games.json")["games"]
        verify_cohort(cfg, i, source, base_games)
        for file, sub in [("outcomes","branches")] + ([("enriched","enriched")] if enriched else []):
            path = source/(file+".json")
            data = read(path)
            digests[path.relative_to(root).as_posix()] = sha256(path.read_bytes()).hexdigest()
            require(data["split"] == split and data["onPolicy"] is False and data["deviceInputs"] == 0,
                    "Invalid split or unsafe provenance")
            selected = read(source/sub/"selected.json")
            require(len(selected) == len(data["labels"]) > 0, "Incomplete labels")
            if "cohorts" in cfg:
                quota = 1 if file == "outcomes" else cfg["extraPerTrainSeed"]
                require(Counter(r["seed"] for r in selected) == {s:quota for s in expected},
                        "Unbalanced training or validation seeds")
            for r, plan in zip(data["labels"],selected):
                s, j = r["seed"], r["plan"]["step"]
                validate_actions(r["actions"], r["original"], r["changed"])
                require(s in expected and (s,j) not in seen and r["pairedOutcomeOnly"] is True
                        and r["onPolicy"] is False and all(plan[k]==r[k] for k in ("seed","actions","plan","state","gap")),
                        "Duplicate, off-plan or out-of-split choice")
                seen.add((s,j))
                if file=="outcomes":
                    require(s not in original, "Repeated control")
                    original[s] = r["before"]
                require(r["before"] == original[s], "Baseline drift")
                # Verify the action and match labels against the actual four-seat records.
                folder = source/sub/str(s)/f"base-at-{j}"
                log = (folder/"engine.log").read_bytes().splitlines()
                receipts = [json.loads(line[11:]) for line in log if line.startswith(b"ARK_BRANCH ")]
                require(len(receipts)==1 and receipts[0]["seed"]==s and receipts[0]["band"]=="band_bonus"
                        and all(receipts[0][k]==v for k,v in r["plan"].items())
                        and json.loads(receipts[0]["original"])==r["original"]
                        and json.loads(receipts[0]["appliedChoice"])==r["changed"], "Receipt mismatch")
                require(read(folder/"plan.json")["pairedOutcomeOnly"] is True, "Not a planned intervention")
                before, old = team(base_games,s)
                after, new = team(read(folder/"games.json")["games"],s)
                require(old == r["before"] and new == r["after"]
                        and all((a["band"], a["hardBan"]) == (b["band"], b["hardBan"])
                                for a,b in zip(before,after)), "Team outcome drift")
                if "cohorts" in cfg:
                    require(all(len(b["real"]["coop"]["draft"]) == 4
                                and dict(a["real"]["coop"]["draft"]) == dict(b["real"]["coop"]["draft"])
                                for a,b in zip(before,after)), "Changed teammate draft")
                rows.append(r)
            require(set(original) == expected, "Missing control seeds")
    return rows, digests


def fit(rows):
    """Ridge regression of return difference, equal total weight for each opening."""
    import numpy as np
    groups = defaultdict(list)
    informative = defaultdict(set)
    for r in rows:
        x = policy.features(r["state"], r["actions"], r["gap"])
        y = reward(r["after"]) - reward(r["before"])
        groups[r["seed"]].append((x,y))
        if y:
            key = "-".join(map(str,sorted(r["actions"])))
            informative[key].add(r["seed"])
    require(len(groups) >= 3 and informative, "Insufficient independent outcomes")
    grams, moments = [], []
    for sample in groups.values():
        xs, ys = zip(*sample)
        x = np.asarray(xs, dtype=np.float64)
        grams.append(x.T @ x / len(sample))
        moments.append(x.T @ np.asarray(ys) / len(sample))
    lhs = np.eye(policy.WIDTH)*2 + sum(grams)
    rhs = sum(moments)
    weights = np.linalg.solve(lhs, rhs)
    loo = [np.linalg.solve(lhs-g, rhs-m).tolist() for g,m in zip(grams,moments)]
    return dict(version=policy.VERSION, weights=list(policy.REWARDS), ridge=2., coef=weights.tolist(),
                leaveOneOut=loo, games=len(groups), comparisons=len(rows),
                informativeGames={k:len(v) for k,v in informative.items()},
                informativeSeeds=len(set.union(*informative.values())),
                offline=True, deviceInputs=0, deployed=False, verifiedLive=False)


def review(model, rows):
    seeds = set()
    totals = Counter()
    for r in rows:
        require(r["seed"] not in seeds, "Validation must contain one decision per opening")
        seeds.add(r["seed"])
        estimate = policy.preference(model,r["state"],r["actions"],r["gap"])
        observed = reward(r["after"])-reward(r["before"])
        totals["positiveEstimates"] += int(estimate["effect"]>0)
        totals["changedOutcomes"] += int(observed!=0)
        totals["supported"] += int(estimate["support"]>=3)
        totals["switches"] += int(estimate["switch"])
        if estimate["switch"]:
            totals["gains"] += int(observed>0)
            totals["losses"] += int(observed<0)
    return dict(games=len(seeds), independentBenchmark=False, **totals)


def main(source, output, enriched):
    rows, files = dataset(source, "train", enriched)
    model = fit(rows)
    model["sources"] = files
    output.mkdir(parents=True,exist_ok=False)
    raw = json.dumps(model, allow_nan=False, indent=2).encode()
    (output/"policy.json").write_bytes(raw)
    valid, evidence = dataset(source, "validation", False)
    require({r["seed"] for r in valid}.isdisjoint({r["seed"] for r in rows}), "Split overlap")
    report = dict(policy=sha256(raw).hexdigest(), validation=review(json.loads(raw), valid), files=evidence,
                  train={k:model[k] for k in ("games","comparisons","informativeGames","informativeSeeds")})
    (output/"report.json").write_text(json.dumps(report,indent=2), encoding="utf8")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--enriched", action="store_true")
    args = parser.parse_args()
    main(args.source, args.output, args.enriched)
