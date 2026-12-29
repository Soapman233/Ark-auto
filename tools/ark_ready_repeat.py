"""Audit repeat training against exactly the same held-out HUD frames.

Pure Python. Read only the local experiment manifests, never images or devices.
A better score on reused frames still requires an independent evaluation.
"""
import argparse
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re

LABELS = ("ready", "waiting", "other", "unknown")


def require(test, message):
    if not test:
        raise ValueError(message)


def validate_folds(rows, folds):
    owners, frames, seen, held = {}, set(), set(), {}
    for row in rows:
        video, author, second, digest = (row[k] for k in ("video", "author", "second", "sha256"))
        require(all(isinstance(s, str) and s.strip() for s in (video, author)), "missing source")
        require(type(second) is int and second >= 0 and (video, second) not in frames, "duplicate or invalid timestamp")
        require(re.fullmatch("[0-9a-f]{64}", digest) and digest not in seen, "duplicate or invalid frame")
        require(owners.setdefault(video, author) == author, "conflicting authors")
        frames.add((video, second))
        seen.add(digest)
        if row["split"] == "hold":
            held[digest] = row
    require(len(folds) >= 2 and set(folds) == set(owners.values()), "incomplete author split")
    for author, fold in folds.items():
        train, test = fold["train"], fold["test"]
        for indices in (train, test):
            require(indices and all(type(i) is int and 0 <= i < len(rows) for i in indices)
                    and len(indices) == len(set(indices)), "invalid fold indices")
        require(set(fold["held"]) == {k for k, v in owners.items() if v == author}, "missing held video")
        require(set(test) == {i for i, r in enumerate(rows) if r["author"] == author and r["split"] == "hold"},
                "incomplete test fold")
        require(all(rows[i]["author"] != author and rows[i]["split"] != "hold" for i in train),
                "training includes held author or frame")
    return held


def compare(protocol, evaluation):
    held = validate_folds(protocol["rows"], protocol["folds"])
    rows = evaluation["rows"]
    require(len(rows) == len(held) and {r["sha256"] for r in rows} == set(held), "unequal test coverage")
    for row in rows:
        original = held[row["sha256"]]
        require(all(row[k] == original[k] for k in ("video", "author", "second", "split")), "changed source")
        require(all(row[k] in LABELS for k in ("actual", "initial", "predicted")), "invalid label")
        if "actual" in original:
            require(row["actual"] == original["actual"], "changed label")
        if protocol.get("classes") == ["base", "watch"]:
            score, threshold = row["score"], protocol["threshold"]
            require(all(type(v) in (int, float) and isfinite(v) for v in (score, threshold)), "invalid score")
            require(row["predicted"] == ("unknown" if score >= threshold else row["initial"]), "unexpected relabel")

    def scores(group):
        def arm(key):
            return dict(known=sum(r["actual"] != "unknown" for r in group),
                        correct=sum(r["actual"] != "unknown" and r["actual"] == r[key] for r in group),
                        unknownAccepted=sum(r["actual"] == "unknown" and r[key] != "unknown" for r in group),
                        falseButtons=sum(r[key] in ("ready", "waiting") and r["actual"] != r[key] for r in group))
        return {key: arm(key) for key in ("initial", "predicted")}

    groups = {a: scores([r for r in rows if r["author"] == a]) for a in sorted(protocol["folds"])}
    regressions = []
    for author, result in groups.items():
        old, new = result["initial"], result["predicted"]
        for metric in ("correct", "unknownAccepted", "falseButtons"):
            if (new[metric] < old[metric] if metric == "correct" else new[metric] > old[metric]):
                regressions.append(dict(author=author, metric=metric, before=old[metric], after=new[metric]))
    totals = scores(rows)
    improved = (totals["predicted"]["correct"] > totals["initial"]["correct"] or
                any(totals["predicted"][k] < totals["initial"][k] for k in ("unknownAccepted", "falseButtons")))
    return dict(offline=True, verifiedLive=False, deployed=False, reusedHoldout=True, deviceInputs=0,
                verdict="needsIndependentTest" if improved and not regressions else "keepBaseline",
                held=len(rows), totals=totals, authors=groups, regressions=regressions)


def audit(directory):
    docs = [(directory / (name + ".json")).read_bytes() for name in ("protocol", "weights", "evaluation")]
    protocol, weights, evaluation = map(json.loads, docs)
    require(weights["protocol"] == sha256(docs[0]).hexdigest() and
            evaluation["modelSha"] == sha256(docs[1]).hexdigest(), "experiment hashes differ")
    require(set(weights["folds"]) == set(protocol["folds"]), "missing trained fold")
    return compare(protocol, evaluation)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(audit(parser.parse_args().directory), indent=2, ensure_ascii=False))
