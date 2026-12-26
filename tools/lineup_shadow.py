"""Recompute offline lineup scores with the client's Python, no device imports."""
import json
import math
import sys


def score(net, x):
    z = [(a - m) / s for a, m, s in zip(x, net["mean"], net["scale"], strict=True)]
    out = net["b2"]
    for row, bias, weight in zip(net["w1"], net["b1"], net["w2"], strict=True):
        total = bias
        for a, b in zip(row, z, strict=True):
            total += a * b
        if not math.isfinite(total):
            raise ValueError("non-finite hidden activation")
        out += weight * math.tanh(total)
    return out


def probe(net, x, presets):
    value = score(net, x)
    index = x[-presets:].index(1)
    return {"score": value, "take": index in net["support"] and value > net["threshold"]}


if __name__ == "__main__":
    request = json.load(sys.stdin)
    values = [probe(request["nets"][p["stage"]], p["x"], len(request["ids"]))
              for p in request["probes"]]
    json.dump(values, sys.stdout, allow_nan=False)
