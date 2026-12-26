"""Fit three conditional action values in independent, paired datasets."""
import json
import math
import sys
import torch
from train_bond_ranker import PEAK_GOAL
from train_silver_six import fit_batch


def samples(data):
    rows, names = data["rows"], data["features"]
    if not names or len(names) != len(set(names)) or not rows:
        raise ValueError("invalid features or examples")
    for row in rows:
        if len(row["x"]) != len(names) or not all(math.isfinite(v) for v in [*row["x"], row["delta"]]):
            raise ValueError("invalid training row")
    return names, rows, PEAK_GOAL, {"objective": data["rule"]}, {}, [r["delta"] for r in rows]


if __name__ == "__main__":
    request = json.load(sys.stdin)
    if request["rule"] not in {"lineup-v1-build", "lineup-v1-hold", "lineup-v1-stack"}:
        raise ValueError("invalid stage")
    model, _ = fit_batch(request, "cuda", make_examples=samples, rule_prefix="lineup-v1-")
    json.dump(model, sys.stdout, ensure_ascii=False, allow_nan=False)
