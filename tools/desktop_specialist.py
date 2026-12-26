"""Offline scoring for the solo specialists. No live controller imports.

Run desktop_specialist.py <model.json> with a JSON array of {style, x} on stdin.
An affirmative result refers only to the simulated candidate sequence.
"""
import argparse
import json
import math
from pathlib import Path
import sys


# Keep the order in sync with scoreInput in lib/relay-sequence.mjs.
FEATURES = [
    "round", "life", "shop", "funds", "space", "cap", "deployed", "held", "fielded",
    "target", "active", "highest", "gap", "court", "sargon", "assist", "clear", "field",
    "offer", "buy", "protect", "stack", "佩佩", "凛御银灰", "Mon3tr", "阿米娅", "鸿雪", "帕拉斯",
]
STYLE_FLAGS = {"court": [1, 0, 0], "leithanien": [0, 0, 0]}
# Match lib/squad-plan.mjs exactly, including both sets of operator flags.
SQUAD_ROLES = [
    "佩佩", "隐德来希", "帕拉斯", "凛御银灰", "Mon3tr", "阿米娅", "折光", "霍尔海雅",
    "薇薇安娜", "纯烬艾雅法拉", "黑键",
]
SQUAD_FEATURES = [
    "round", "life", "shop", "funds", "empty", "cap", "coreHeld", "coreField", "active",
    "target", "peak", "court", "formed", "elite", "hpLost", "diff", "damage", "survive",
    "heal", "lostTier", "power", "golden", "members", "protect", "offer", "buy", "clear", "aim",
    *SQUAD_ROLES, *("has" + name for name in SQUAD_ROLES),
]
SCHEMAS = {
    "keepers-v1": (FEATURES, STYLE_FLAGS),
    "squad-onnx-v1": (SQUAD_FEATURES, {"court": [1], "leithanien": [0]}),
}
THRESHOLD = 0.25


def _finite(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("expected a finite number")
    return float(value)


def _vector(values, size):
    if not isinstance(values, list) or len(values) != size:
        raise ValueError(f"expected a vector of length {size}")
    return [_finite(v) for v in values]


def _score(net, x):
    # Follow rankScore's accumulation order so a strict cutoff can be replayed.
    z = [_finite((v - m) / s) for v, m, s in zip(x, net["mean"], net["scale"], strict=True)]
    score = net["b2"]
    for row, bias, weight in zip(net["w1"], net["b1"], net["w2"], strict=True):
        total = bias
        for coeff, val in zip(row, z, strict=True):
            total += coeff * val
        score += weight * math.tanh(_finite(total))
    return _finite(score)


def _load(path):
    net = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if (not isinstance(net, dict) or net.get("format") != "bond-ranker-v1"
            or not isinstance(net.get("specialist"), str) or net["specialist"] not in SCHEMAS
            or net.get("deployed") is not False or net.get("threshold") != THRESHOLD):
        raise ValueError("incompatible offline specialist")
    features, flags = SCHEMAS[net["specialist"]]
    size = len(features)
    if net.get("features") != features or net.get("supportedStyles") != list(flags):
        raise ValueError("incompatible offline specialist")
    training = net.get("training")
    if (not isinstance(training, dict) or training.get("rule") != "relay-sequence-v1"
            or training.get("goal") != {"cap": 999, "highAbove": 500, "lowBelow": 200}):
        raise ValueError("unexpected training objective")
    for key in ("seeds", "sourceSeeds"):
        seeds = training.get(key)
        if (not isinstance(seeds, list) or not seeds
                or any(type(s) is not int or abs(s) >= 2**53 for s in seeds)
                or len(set(seeds)) != len(seeds)):
            raise ValueError(f"invalid training {key}")
    if (training.get("rows") != len(training["seeds"])
            or not set(training["seeds"]).issubset(training["sourceSeeds"])):
        raise ValueError("inconsistent training examples")

    net["mean"] = _vector(net.get("mean"), size)
    net["scale"] = _vector(net.get("scale"), size)
    if min(net["scale"]) <= 0:
        raise ValueError("normalization scale must be positive")
    rows = net.get("w1")
    if (not isinstance(rows, list) or not rows
            or any(type(training.get(k)) is not int or training[k] <= 0 for k in ("members", "hidden"))
            or len(rows) != training["members"] * training["hidden"]):
        raise ValueError("invalid hidden layer size")
    net["w1"] = [_vector(row, size) for row in rows]
    net["b1"] = _vector(net.get("b1"), len(rows))
    net["w2"] = _vector(net.get("w2"), len(rows))
    net["b2"] = _finite(net.get("b2"))
    checks = net.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError("missing reference checks")
    for item in checks:
        if (not isinstance(item, dict)
                or abs(_score(net, _vector(item.get("x"), size)) - _finite(item.get("score"))) >= 1e-8):
            raise ValueError("exported reference score mismatch")
    return net


class OfflineSpecialist:
    """A new session starts disabled. A failed switch clears the previous model."""

    def __init__(self):
        self._net = None

    def select(self, path=None):
        self._net = None
        if path is not None:
            self._net = _load(path)

    def probe(self, style, x):
        if self._net is None:
            return {"score": None, "take": False}
        features, flags = SCHEMAS[self._net["specialist"]]
        x = _vector(x, len(features))
        offset = features.index("court")
        expected = flags.get(style) if isinstance(style, str) else None
        if expected is None or expected != x[offset:offset + len(expected)]:
            raise ValueError("unsupported style or inconsistent style flags")
        score = _score(self._net, x)
        return {"score": score, "take": score > THRESHOLD}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    args = parser.parse_args()
    session = OfflineSpecialist()
    try:
        session.select(args.model)
        probes = json.load(sys.stdin.buffer)
        if not isinstance(probes, list) or any(not isinstance(p, dict) for p in probes):
            raise ValueError("expected a JSON array of probes")
        results = [session.probe(p.get("style"), p.get("x")) for p in probes]
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    json.dump(results, sys.stdout, allow_nan=False)


if __name__ == "__main__":
    main()
