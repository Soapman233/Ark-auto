"""Fit only the training split's within-opening sequence advantages."""
import json
import sys
from train_lineup import samples
from train_silver_six import fit_batch

data = json.load(sys.stdin)
if data["rule"] != "relay-sequence-v1":
    raise ValueError("unknown intervention")
net, _ = fit_batch(data, "cuda", make_examples=samples, rule_prefix="relay-sequence-")
json.dump(net, sys.stdout, ensure_ascii=False, allow_nan=False)
