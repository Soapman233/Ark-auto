"""Attribute virtual four-seat budget pressure, without fabricating partial-layout wins.

Consume the separately recorded action log, not the historical fixed-cost
reserveShortfall estimate. Compare against the actual desktop cold-start clock.
No device operations or controller initialization.
"""
import argparse
import json
from pathlib import Path
import os
import sys
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
sys.path.insert(0, str(BUNDLE / "tools"))
from desktop_clock import PrepClock


def attribute(clock, log, timing):
    if log["r"] != timing["round"] or log["reserveSec"] not in (12, 26):
        raise ValueError("invalid round or reserve")
    boss = log["reserveSec"] == 26
    reserve = clock.layout_reserve(0, boss=boss)
    costs = (timing["nativeSteps"], timing["moves"])
    if not all(type(n) is int and n >= 0 for n in costs):
        raise ValueError("missing movement evidence")
    cold = lambda n: clock.layout_reserve(n, boss=boss) - reserve
    end = log["afterEconomySec"]
    left = end - timing["mergeDebt"]
    native = left - cold(costs[0])
    full = native - cold(costs[1])
    if abs(max(0, reserve-full) - timing["shortfallSec"]) > .0011:
        raise ValueError("JS and desktop budget disagree")
    if end < reserve:
        return "economy"
    if left < reserve:
        return "merge"
    if native < reserve:
        if left < clock.layout_reserve(1,boss=boss):
            return "noFirstMove"
        return "partialOnly"
    return "specialist" if full < reserve else "sufficient"


def report(directory):
    index = json.loads((directory/"verified.json").read_text(encoding="utf-8"))
    clocks = {arm: PrepClock() for arm in ("base", "learned", "guarded")}
    output = {"live": False, "deviceInputs": 0, "estimated": True,
              "note": "Fixed decisions, desktop cold costs. No OCR measurement or partial-layout replay."}
    for name, (count, first) in {"court": (36,286300000), "leithanien": (24,286350000)}.items():
        aggregate = {arm: Counter() for arm in clocks}
        for i in range(count):
            path = directory/f"{name}-{first}"/f"{first+i*500}.json"
            row = json.loads(path.read_text(encoding="utf-8"))
            if row["signature"] != index[name]["signature"] or row["style"] != name:
                raise ValueError("trial artifact mismatch")
            for arm,clock in clocks.items():
                for log,timing in zip(row[arm]["log"],row[arm]["timing"],strict=True):
                    aggregate[arm][attribute(clock,log,timing)] += 1
        for arm,counts in aggregate.items():
            ref = index[name]["budgets"][arm]
            if counts.total() != ref["rounds"] or counts.total()-counts["sufficient"] != ref["shortfalls"]:
                raise ValueError("inconsistent budget totals")
        output[name] = aggregate
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.directory), indent=2))
