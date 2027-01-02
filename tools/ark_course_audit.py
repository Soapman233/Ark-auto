"""Validate the full frozen development cohort, including the isolated net-debit conflict."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_course_resume as resume
import ark_second_audit as receipts
from ark_course_resume import replay, second, digest, seal, require, MATCH
from ark_course_replay import read, trial, course

DONE = "3167c1f2c751409d873e33afaa42adbf38b4b8d961f14b32939039479a146d0f"
first = second.first


def investigate(folder, q, ops, conflict):
    """Account for an anomalous first buy without certifying a normal payment."""
    j = q["step"]
    a, b = ops[j]
    require(q["seed"] == 150920280 and q["changed"]["code"] == 127 and q["price"] == 3 and
            conflict == dict(before=6., after=5., price=3) and a["gold"] == 6 and b["gold"] == 5 and
            a["sold"] == b["sold"] and b["room"] == a["room"]-1 and b["ok"] is True, "Unknown conflict")
    owned = first.receipts._purchase(folder, q, "changed", first.receipts.families())
    book = first.receipts.labels.catalog()[2]
    old, new = (first.receipts._cards(v, book) for v in (a, b))
    require(sorted(old.values()) == owned and old.items() <= new.items(), "Missing existing cards")
    uid, = new.keys()-old.keys()
    require(new[uid] == (127, 2) and b["cards"] == ops[j+1][0]["cards"], "Wrong delivery")
    states = {}
    for line in (folder/"boards.jsonl").read_bytes().splitlines():
        st = json.loads(line)["q"]["st"]
        if st["band"] == "band_bonus" and st["round"] in (9, 10):
            require(st["seed"] == q["seed"] and st["round"] not in states, "Wrong counter owner")
            states[st["round"]] = (st["layers"]["visiShip"], st["counters"].get("bondaddon:visi:paid", 0))
    require(states == {9: (13., 0), 10: (13., 1)}, "Missing vision milestone")
    for step, count, active in ((j, 1, 0), (j+1, 2, 1)):
        ti, tf = second.offer._inputs(folder, step)[:2]
        bond, = [f for t, f in zip(ti, tf) if t[:2] == (3, 16)]
        require(round(bond[0]*6) == count and bond[1] == active and round(bond[3]*100) == 13,
                "No activation on this purchase")
    # The simulator's vision rule explains the +2 difference. Keep the
    # distinction from a clean fee receipt and never use it to approve a click.
    return dict(uid=uid, counterChange=1, layers=13, netDebit=1, price=3, verifiedPayment=False)


def summarize(ops, first_step, cores):
    """Count actual UID removals, including those after a payment mismatch."""
    sold = []
    remaining = []
    for i, (a, b) in ops.items():
        if i < first_step or a["round"] != 10:
            continue
        act = json.loads(a["act"])
        require(a["act"] == b["act"] and b["ok"] is True, "Failed transaction")
        remaining.append(act["kind"])
        if act["kind"] == "sell":
            u = act["uid"]
            cards = {p: c for p, c, _ in a["cards"]}
            require(u in cards and u not in {p for p, _, _ in b["cards"]} and b["sold"] == a["sold"]+1,
                    "Missing sale confirmation")
            c = cards[u]
            if c in cores and sum(k in cores[c] for k in cards.values()) == 1:
                sold.append(u)
    require(remaining[0] == "buy" and remaining[-1] == "end", "Unfinished purchase phase")
    return dict(last=len(sold), actions=remaining[:-1])


def branch(root, plan, actors, q, side, decision):
    import numpy as np
    seed = q["seed"]
    dst = root/side/str(seed)
    task = dict(first=q, second=decision["step"])
    refresh = side == "refresh"
    spec = replay.spec(root, plan, actors, q, side, task["second"] if refresh else None)
    MATCH(second.guard.read(dst/"plan.json"), spec, "Unexpected branch setting")
    mark = None if side == "original" else first.collect.label(q)
    if refresh:
        require(not second.check(dst, task, side), "Unregistered fallback")
        overrides = dict(changes=receipts.changes(task, side))
    else:
        require(not first.collect.check_launch(dst, mark), "Unregistered layout fallback")
        overrides = dict(plan=mark and mark["plan"])
    bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
    run, trace = second.guard.audit.trajectory(dst, [seed], bands, np, **overrides)
    first.settlement(dst, run.games)
    _, score = second.guard.point.controls.branch.team(run.games, seed)
    retain = first.shield.retain
    holds, ops, finish = retain.receipts(dst, seed)
    require(not holds, "Unexpected hold")
    times = first.shield._timings(run, q, ops, retain.raw(dst, b"ARK_COST "))
    cores = first.shield.families()
    rounds = first.formation.verify(dst, q, run, ops, finish, times, [], cores)
    stats = summarize(ops, q["step"], cores)
    conflict = decision.get("debitConflict") if side == "changed" else None
    if conflict:
        proof = investigate(dst, q, ops, conflict)
    else:
        buy = first.receipts.follow(dst, q, "original" if side == "original" else "changed")
        require(len(buy["lastCoreSales"]) == stats["last"], "Different core sale count")
        proof = dict(uid=buy["uid"], verifiedPayment=True, price=buy["price"])
    follow = None
    if task["second"] and side != "original":
        inputs = second.offer._inputs(dst, task["second"]["step"])
        MATCH(second.decision(q, inputs), task["second"], "Buyback candidate changed")
        follow = receipts.ledger(task, side, ops, second.offer._amount(inputs[1][0][5], 3))
    result = dict(**score, **stats, proof=proof, follow=follow, cores14=rounds["14"].get("cores", 0),
                  log=digest(dst/"engine.log"), boards=digest(dst/"boards.jsonl"), games=digest(dst/"games.json"))
    return result, run, trace[seed][1], ops[q["step"]]


def check(root, plan, actors, group, task, row):
    seed = group["seed"]
    folder = root/"control"/str(seed)
    status = trial.history.check(folder, actors["control"], plan, group)
    require(not status["fallback"] and task["seed"] == seed and task["cohort"] == group["cohort"],
            "Changed control opening")
    result = {k: status[k] for k in ("seed", "cohort", "win", "hid", "hcl", "record", "frames", "settlement")}
    if task["status"] != "replay":
        require(row is None, "Unexpected branch")
        return result
    q = replay.point(task)
    decision = resume.observed(root/"changed"/str(seed), q)
    MATCH(second.guard.read(root/"changed"/str(seed)/"second.json"), decision, "Unbound follow-up")
    MATCH(row, dict(seed=seed, decision=decision, fallback=[]), "Unregistered follow-up")
    prior = None
    audit = second.guard.audit
    for side in replay.SIDES:
        if side == "refresh" and not decision["refresh"]:
            break
        data, run, trace, purchase = branch(root, plan, actors, q, side, decision)
        if side == "original":
            first.scout.same_inputs(root/side/str(seed), folder, control=True)
            require(all(data[k] is result[k] for k in ("win", "hid", "hcl")), "Changed original")
        else:
            previous, history, transaction = prior
            move = first.collect.label(q)["plan"]
            if side == "refresh":
                MATCH(transaction, purchase, "Changed initial transaction")
                move = second.second_plan(dict(second=decision["step"]), "refresh")
            audit.confirm_prefix(history, trace, move)
            audit.check_peers(previous, run, previous.games, run.games, 10)
        prior = run, trace, purchase
        result[side] = data
    return result


def verify(base, save, jobs):
    root, plan, actors, tasks, pin = replay.prepare(base, "verify")
    done = read(root/"complete.json", DONE)
    require(pin == resume.FORECAST == done["forecasts"], "Changed predictions")
    MATCH(second.guard.read(root/"control/complete.json"), dict(plan=replay.PLAN, executions=trial.SIZE,
          fallbacks=[]), "Missing baseline")
    ids = [t["seed"] for t in tasks if t["status"] == "replay"]
    require(ids == [r["seed"] for r in done["rows"]], "Altered evaluation population")
    branches = {r["seed"]: r for r in done["rows"]}
    for side in ("control", *replay.SIDES):
        expected = ({str(t["seed"]) for t in tasks} if side == "control" else
                    {str(s) for s in ids if side != "refresh" or branches[s]["decision"]["refresh"]})
        require(expected == {p.name for p in (root/side).iterdir() if p.is_dir()}, "Missing or extra branch")
    def one(pair):
        g, t = pair
        try:
            return check(root, plan, actors, g, t, branches.get(g["seed"]))
        except Exception as e:
            raise ValueError(f'Inconsistent replay {g["seed"]}') from e
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i, record in enumerate(pool.map(one, zip(plan["groups"], tasks, strict=True)), 1):
            rows.append(record)
            if i % 50 == 0:
                print(i, flush=True)
    files = [Path(__file__)] + [Path(m.__file__) for m in (resume, receipts, first, first.formation, first.receipts)]
    report = dict(**trial.FLAGS, complete=DONE, forecasts=pin, rows=rows,
                  scripts={p.name: digest(p) for p in files})
    print(seal(root/"verified.json", report, save))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    verify(args.base.resolve(), args.save, args.jobs)
