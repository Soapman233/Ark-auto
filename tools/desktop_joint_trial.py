"""Replay only numeric model inputs and pre-action guard fields. No device imports."""
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from desktop_specialist import OfflineSpecialist

MODES = {"court": "mode_multi_normal", "leithanien": "mode_multi_funny"}
COSTS = dict(sell=6.2, field=3.5, bench=3.5, equip=5.8, refresh=4.5, level=5.2, end=0, offer=5.9, freeze=5.9)
INPUTS = {"round", "kind", "name", "old", "oldCount", "action", "merge", "damage", "power", "cost", "left", "reserve", "priorMoves"}


def finite(x):
    return type(x) in (float, int) and math.isfinite(x)


def assess(core, q):
    """Check before the proposed transaction, including both moves of a swap."""
    if not isinstance(q, dict) or set(q) - INPUTS or not core:
        raise ValueError("unexpected guard fields")
    kind, action = q.get("kind"), q.get("action")
    if kind not in ("protect", "buy", "offer", "clear", "aim") or not q.get("name"):
        raise ValueError("unknown proposal")
    reasons = []
    prior = q.get("priorMoves", 0)
    if type(prior) is not int or prior < 0:
        raise ValueError("unknown prior moves")
    if kind == "clear":
        seconds = 6.2 if prior else 7.1
        old, count = q.get("old"), q.get("oldCount")
        if (not old or old == q["name"] or type(count) is not int or count < 1 or
                not all(finite(q.get(k)) for k in ("damage", "power", "cost")) or q["cost"] < 0):
            reasons.append("unknownReplacement")
        elif old in core:
            if count == 1:
                reasons.append("lastCore")
            if q["damage"] < 0 or q["power"] < 0 or q["cost"] > 0:
                reasons.append("weakerCoreSwap")
    elif kind == "aim":
        seconds = 3.1 if prior else 4
    elif action == "buy" and type(q.get("merge")) is bool:
        seconds = 27 if q["merge"] else 12.1
    else:
        seconds = COSTS.get(action)
    if kind in ("offer", "buy") and action != kind:
        reasons.append("actionMismatch")
    left, reserve = q.get("left"), q.get("reserve")
    if not finite(left) or reserve not in (12, 26) or not finite(seconds):
        reasons.append("noBudget")
    elif left <= reserve + seconds:
        reasons.append("readyReserve")
    return dict(allow=not reasons, reasons=reasons, seconds=seconds)


def check(session, styles, sample):
    style = sample["style"]
    if style not in MODES or sample["mode"] != MODES[style]:
        raise ValueError("unexpected trial mode")
    prediction = session.probe(style, sample["x"])
    steps = sample["inputs"]
    if type(steps) is not list or bool(steps) != prediction["take"]:
        raise ValueError("score and proposal sequence disagree")
    last = sample["round"]
    if type(last) is not int or last != sample["x"][0]:
        raise ValueError("first proposal round mismatch")
    records, prior = [], 0
    for step in steps:
        if not records and any(sample[k] != step[k] for k in ("kind", "name", "round")):
            raise ValueError("initial proposal mismatch")
        if (type(step["round"]) is not int or not 1 <= last <= step["round"] <= 15 or
                records and not records[-1]["allow"]):
            raise ValueError("out of sequence")
        if step["round"] != last:
            prior = 0
        if step.get("priorMoves") != prior:
            raise ValueError("invalid layout count")
        records.append(assess(styles[style], step))
        prior += {"clear": 2, "aim": 1}.get(step["kind"], 0)
        last = step["round"]
    return dict(**prediction, checks=records)


if __name__ == "__main__":
    session = OfflineSpecialist()
    session.select(Path(sys.argv[1]))
    styles = {s["id"]: s["core"] for s in json.loads((ROOT / "client/data/styles.json").read_text(encoding="utf-8-sig"))
              if s["id"] in MODES}
    batch = json.load(sys.stdin.buffer)
    json.dump([check(session, styles, sample) for sample in batch], sys.stdout, allow_nan=False)
