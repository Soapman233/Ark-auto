"""Audit a training triple from identical R10 buyback observations through four-seat settlement."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_second_collect as collect
from ark_second_collect import first, guard, seal, require, digest, read, offer, FLAGS, ACTIONS

PLAN = "0339234b2de4366d1e9c8fd9699b33ab365b8dd8a99d2806687fe7efcc7cb69e"
match = guard.audit.match


def changes(task, action):
    return tuple((p["step"], p["expected"], p["alternative"])
                 for p in (task["first"], collect.second_plan(task, action)))


def ledger(task, action, ops, free):
    """Confirm the new card's UID or the non-trade. Keep the second sale separate."""
    q, step = task["first"], task["second"]
    j = step["step"]
    a, b = ops[j]
    previous = ops[j-1][1]
    keys = ("cards", "sold", "gold", "room", "overflow", "offers")
    require(previous["ok"] is True and b["ok"] is True and type(free) is int and free >= 0
            and all(a[k] == previous[k] for k in keys) and a["gold"] == step["gold"]
            and a["room"] == step["room"] and a["sold"] == b["sold"]
            and a["round"] == b["round"] == 10 and a["act"] == b["act"], "Broken second receipt")
    require(action in (*ACTIONS, "changed"), "Unknown intervention")
    buying = action == "changed"
    op = dict(kind="buy", idx=step["slot"]) if buying else dict(kind=action)
    match(json.loads(a["act"]), op, "Wrong second action")
    debit = q["price"] if buying else int(action == "refresh" and free == 0)
    require(a["gold"]-b["gold"] == debit and a["room"]-b["room"] == int(buying),
            "Unverified second cost or room")
    uid = sale = None
    if buying:
        old, new = ({u: (c, z) for u, c, z in r["cards"]} for r in (a, b))
        uid, = new.keys()-old.keys()
        require(len(old) == len(a["cards"]) and len(new) == len(b["cards"])
                and new[uid] == (step["code"], 2) and old.items() <= new.items(), "Broken repurchase")
        for i, (before, after) in ops.items():
            if i > j and before["round"] == 10 and after["ok"] and json.loads(after["act"]) == dict(kind="sell", uid=uid):
                require(sale is None and any([uid, step["code"], zone] in before["cards"] for zone in (1, 2)),
                        "Unknown resale")
                sale = i
    else:
        match(a["cards"], b["cards"], "Non-purchase changed operator inventory")
    return dict(uid=uid, soldStep=sale, debit=debit, overflow=a["overflow"],
                remainingSteps=sum(i > j and r["round"] == 10 for i, (r, _) in ops.items()))


def verify_one(batch, src, out, task, original, plan, actor):
    import numpy as np
    q, p = task["first"], task["second"]
    seed = q["seed"]
    home = batch/"train"/str(seed)
    match(dict(seed=seed, cohort=q["cohort"], block=q["block"], **offer.first(home)), q, "Changed offer")
    result = dict(seed=seed, cohort=q["cohort"], fallback=[], original=original["original"])
    baseline = history = before = None
    marker = first.collect.label(q)
    for action in ("changed", *ACTIONS):
        parent = action == "changed"
        folder = (src if parent else out)/action/str(seed)
        if parent:
            control = guard.engine.build(verify=True)
            recipe = first.collect.spec(home, folder, q, action, control, digest(control))
            require(not first.collect.check_launch(folder, marker), "Fallback in parent")
        else:
            recipe = collect.spec(batch, folder, task, action, actor, plan["engine"])
            if collect.check(folder, task, action):
                result["fallback"].append(action)
        match(guard.read(folder/"plan.json"), recipe, "Unknown engine or settings")
        bands = recipe["settings"]["ECON_COOP_BANDS"].split(",")
        overrides = dict(plan=marker["plan"]) if parent else dict(changes=changes(task, action))
        run, trace = guard.audit.trajectory(folder, [seed], bands, np, **overrides)
        first.settlement(folder, run.games)
        _, score = guard.point.controls.branch.team(run.games, seed)
        holds, ops, finish = first.shield.retain.receipts(folder, seed)
        require(not holds, "Unexpected intervention")
        inputs = offer._inputs(folder, p["step"])
        match(collect.decision(q, inputs), p, "Wrong second proposal")
        free = offer._amount(inputs[1][0][5], 3)
        transition = ledger(task, action, ops, free)
        receipt = first.receipts.follow(folder, q, "changed")
        times = first.shield._timings(run, q, ops, first.shield.retain.raw(folder, b"ARK_COST "))
        rounds = first.formation.verify(folder, q, run, ops, finish, times, [], first.shield.families())
        count = rounds["14"].get("cores", 0)
        row = dict(**score, buy=receipt, cores14=count, full14=count == 4, alive14=rounds["14"]["reached"],
                   steps=sum(i >= q["step"] for i in times), roster14=rounds["14"].get("uid", {}).get("end", []),
                   log=digest(folder/"engine.log"), settlement=digest(folder/"games.json"),
                   boards=digest(folder/"boards.jsonl"))
        if parent:
            match(row, original["changed"], "Parent results changed")
            baseline, history = run, trace[seed][1]
            before = ops[q["step"]]
            result.update(free=free, overflow=transition["overflow"])
        else:
            guard.audit.confirm_prefix(history, trace[seed][1], collect.second_plan(task, action))
            guard.audit.check_peers(baseline, run, baseline.games, run.games, q["round"])
            match(ops[q["step"]], before, "First UID transition changed")
            require(transition["overflow"] is result["overflow"] and result["free"] == free,
                    "State changed before the second action")
        result[action] = dict(row, second=transition)
    if not result["fallback"] and not result["overflow"]:
        result["effects"] = {k: first.effects(result["changed"], result[k]) for k in ACTIONS}
    return result


def verify(batch, src, out, save, jobs, watch=False):
    plan, actor = collect.registration(src)
    match(read(out/"frozen.json", PLAN), plan, "Unregistered plan")
    parent = {r["seed"]: r for r in read(src/"verified.json", collect.PARENT)["rows"]}
    limit = monotonic()+1500

    def wait_for(path):
        while watch and not (out/"complete.json").is_file() and monotonic() < limit:
            if path and path.is_file():
                with path.open("rb") as f:
                    f.seek(max(0, path.stat().st_size-2048))
                    lines = f.read().splitlines()
                if lines and lines[-1].startswith(b'{"out":') and lines[-1].endswith(b"}"):
                    return
            sleep(2)

    def one(t):
        s = t["first"]["seed"]
        for key in ACTIONS:
            wait_for(out/key/str(s)/"engine.log")
        try:
            return verify_one(batch, src, out, t, parent[s], plan, actor)
        except Exception as e:
            raise ValueError(f"Broken comparison {s}") from e

    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i, row in enumerate(pool.map(one, plan["tasks"]), 1):
            rows.append(row)
            if i % 25 == 0:
                print("verified", i, flush=True)
    wait_for(None)
    expected = {str(r["seed"]) for r in rows}
    require(all({p.name for p in (out/key).iterdir() if p.is_dir()} == expected for key in ACTIONS),
            "Unexpected trials")
    skips = [[r["seed"], k] for r in rows for k in r["fallback"]]
    match(guard.read(out/"complete.json"), dict(plan=PLAN, executions=len(rows)*len(ACTIONS), quarantined=skips),
          "Collection not closed")
    pins = {f.name: digest(f) for f in (Path(__file__), Path(guard.audit.__file__), Path(first.receipts.__file__),
            Path(first.formation.__file__), Path(first.shield.__file__))}
    pin = seal(out/"verified.json", dict(**FLAGS, plan=PLAN, sources=pins, rows=rows), save)
    print(pin, len(rows), "triples, fallback", skips, "overflow", [r["seed"] for r in rows if r["overflow"]])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for name in ("batch", "src", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    verify(args.batch.resolve(), args.src.resolve(), args.out.resolve(), args.save, args.jobs, args.watch)
