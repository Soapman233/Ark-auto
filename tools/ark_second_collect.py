"""Replay immediate buybacks with exactly one extra legal R10 choice. Training only."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from math import isfinite
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_equal_audit as first
import ark_second_build as engine
from ark_equal_collect import FLAGS, digest, guard, offer, read, require, seal

PARENT = "66ce3fc9f0d01fd865c5edc6282ee88b2b9718d0f626fd73d93b07d73ce34e9e"
ACTIONS = {"end": 0, "refresh": 3}


def decision(q, inputs):
    """Only inspect the new observation and scores before the second choice."""
    ti, tf, kinds, _, codes, scores, _, fingerprint = inputs
    require(kinds and len(kinds) == len(scores) and all(map(isfinite, scores)), "Bad candidate list")
    j = max(range(len(scores)), key=scores.__getitem__)
    old = q["original"]
    if kinds[j] != offer.BUY or codes[j] != old["code"] or ti[0][3:5] != (10, 1):
        return None
    gold, room = (offer._amount(tf[0][i], scale) for i, scale in ((1, 20), (9, 10)))
    card = offer._offer(j, inputs, gold, offer._catalog())
    if card is None or card["slot"] != old["slot"] or card["price"] != q["price"]:
        return None
    require(gold == q["gold"] - q["price"] and room == q["room"] - 1
            and card["baseId"] == old["baseId"] and all(kinds.count(v) == 1 for v in ACTIONS.values()),
            "Unbound follow-up or ambiguous action")
    return dict(step=q["step"] + 1, round=10, count=len(kinds), expected=j, code=card["code"],
                slot=card["slot"], gold=gold, room=room, fingerprint=fingerprint,
                choices={name: kinds.index(v) for name, v in ACTIONS.items()})


def registration(src):
    plan = read(src/"frozen.json", first.PLAN)
    parent = read(src/"verified.json", PARENT)
    require(plan["source"] == first.collect.TRAIN and parent["plan"] == first.PLAN, "Unknown training source")
    actor = engine.build(verify=True)
    require(plan["actor"] == digest(guard.engine.build(verify=True)), "Control engine changed")
    tasks = []
    for q, row in zip(plan["tasks"], parent["rows"], strict=True):
        require(row["seed"] == q["seed"], "Shuffled parent")
        folder = src/"changed"/str(q["seed"])
        step = decision(q, offer._inputs(folder, q["step"]+1))
        if step is None:
            continue
        require(not row["inventoryConflict"] and not row["fallback"]
                and digest(folder/"engine.log") == row["changed"]["log"], "Unverified parent")
        tasks.append(dict(first=q, second=step))
    require(len(tasks) == len({v["first"]["seed"] for v in tasks}) == 438, "Buyback population drift")
    return dict(**FLAGS, parent=PARENT, engine=digest(actor), tasks=tasks, actions=ACTIONS,
                scripts={p.name: digest(p) for p in (Path(__file__), Path(engine.__file__), engine.ADAPTER,
                         Path(first.__file__), Path(first.collect.__file__), Path(offer.__file__))},
                control="same alternative then greedy buyback", labels="joint four-seat outcome per seed",
                fallback="quarantine whole seed for fitting, report all raw results"), actor


def spec(batch, folder, task, action, actor, sha):
    q, step = task["first"], task["second"]
    plan = first.collect.spec(batch/"train"/str(q["seed"]), folder, q, "changed", actor, sha)
    cfg = {key: step[key] for key in ("expected", "count", "code", "slot")}
    cfg.update(action=action, alternative=step["choices"][action])
    plan["settings"]["ARK_SECOND"] = json.dumps(cfg)
    return plan


def second_plan(task, action):
    step = task["second"]
    return dict(step=step["step"], round=10, count=step["count"], expected=step["expected"],
                alternative=step["choices"][action])


def check(folder, task, action):
    q, step = task["first"], task["second"]
    n = first.collect.check_launch(folder, first.collect.label(q))
    event, = first.shield.retain.raw(folder, b"ARK_SECOND ")
    for k in ("original", "appliedChoice"):
        event[k] = json.loads(event[k])
    guard.audit.match(event, dict(second_plan(task, action), seed=q["seed"], code=step["code"],
                      original=dict(kind="buy", idx=step["slot"]), appliedChoice=dict(kind=action)),
                      "Second action mismatch")
    return n


def run(batch, src, out, mode, jobs):
    plan, actor = registration(src)
    if mode == "launch":
        out.mkdir(parents=True, exist_ok=False)
    pin = seal(out/"frozen.json", plan, mode == "launch")
    items = [(task, action) for task in plan["tasks"] for action in ACTIONS]
    print(pin, len(items), "trials", flush=True)
    start = monotonic()

    def one(item):
        task, action = item
        seed = task["first"]["seed"]
        folder = out/action/str(seed)
        recipe = spec(batch, folder, task, action, actor, plan["engine"])
        if mode == "launch" or (mode == "resume" and not folder.exists()):
            guard.collect.run(folder, recipe)
        guard.audit.match(guard.read(folder/"plan.json"), recipe, "Unregistered arm")
        if check(folder, task, action):
            return [seed, action]

    skips = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i, result in enumerate(pool.map(one, items), 1):
            if result:
                skips.append(result)
            if i % 40 == 0 or i == len(items):
                print(i, round(monotonic()-start, 2), "seconds", skips, flush=True)
    done = out/"complete.json"
    seal(done, dict(plan=pin, executions=len(items), quarantined=skips), mode != "verify" and not done.exists())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("src", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("mode", choices=("launch", "resume", "verify"))
    parser.add_argument("--jobs", type=int, choices=range(1, 13), default=6)
    args = parser.parse_args()
    run(args.batch.resolve(), args.src.resolve(), args.out.resolve(), args.mode, args.jobs)
