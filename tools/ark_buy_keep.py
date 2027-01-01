"""Training only. Repeat a legal R12 buy and replace the first last-copy sale once."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_buy_keep_build as engine
import ark_buy_pairs as pairs
from ark_buy_follow import follow, _book
from ark_buy_pairs import audit, branch, collect, digest, points, read, require
from ark_followup_labels import inventory
from ark_hidden_audit import raw
from ark_hold_audit import receipts
from ark_trade_targets import _inputs

FROZEN = "fc67df47e91adb989ccf98f2cae6a8f2f2ce23b9ff9818817e52e0fa2de03bbb"
TASKS = "2146b9d0e1c633c43b612995986dabf2e978149ec0bdc575f0fed328537065d1"
KINDS = ("end", "buy", "sell", "refresh", "level", "freeze", "field", "bench", "equip")


def last_sale(inputs, choice, family, step):
    ti, _, kinds, ptr, ids, scores, _, _ = inputs
    n = len(kinds)
    require(n == len(scores) == len(ptr) == len(ids) and type(choice) is int and 0 <= choice < n and
            len(family) == 2 and len(set(family)) == 2 and all(len(u) == 12 for u in ti) and
            all(map(isfinite, scores)) and max(range(n), key=scores.__getitem__) == choice,
            "Invalid greedy sale")
    p, other = ptr[choice]
    code = ids[choice]
    require(kinds[choice] == 2 and code in family and 0 < p < len(ti) and other == -1
            and tuple(ti[p][:2]) == (1, code) and ti[p][11] in (1, 2, 3), "Unbound sale")
    if sum(u[0] == 1 and u[1] in family for u in ti) != 1:
        return None
    require(kinds.count(0) == 1, "Missing unique End")
    # Iteration in ascending index order also gives the earliest tied candidate.
    best = max((i for i, k in enumerate(kinds) if 0 <= k <= 8 and k != 2), key=scores.__getitem__)
    mark = dict(step=step, round=12, count=n, expected=choice, alternative=best)
    return dict(second=mark, sale_code=code, zone=ti[p][11])


def target(folder, q, book):
    """Read only action tensors through the first last-copy sale or R12 End."""
    name, normal, elite = book[q["code"]]
    family = [normal, elite]
    require(q["name"] == name and normal != elite, "Changed core vocabulary")
    first = points.mark(q, "buy")
    rounds = (folder / "round.i16").read_bytes()
    actions = (folder / "a.i16").read_bytes()
    sizes = (folder / "kc.i32").read_bytes()
    types = (folder / "ct.u8").read_bytes()
    codes = (folder / "cA.u16").read_bytes()
    offset = 0
    for j, (rnd,) in enumerate(struct.iter_unpack("<h", rounds)):
        n, = struct.unpack_from("<i", sizes, j * 4)
        a, = struct.unpack_from("<h", actions, j * 2)
        require(0 <= a < n and offset+n <= len(types), "Invalid action index")
        pos = offset + a
        offset += n
        if j < first["step"]:
            continue
        require(rnd == 12, "Missing R12 End")
        code, = struct.unpack_from("<H", codes, pos*2)
        if j == first["step"]:
            require(n == first["count"] and a == first["alternative"] and types[pos] == 1
                    and code == q["code"], "Wrong first buy")
        elif types[pos] == 0:
            return None
        elif types[pos] == 2 and code in family:
            match = last_sale(_inputs(folder, j), a, family, j)
            if match:
                return dict(seed=q["seed"], first=first, code=q["code"], family=family,
                            slot=q["slot"], **match)
    raise ValueError("Truncated buy trajectory")


def schedule(train, prior):
    require(digest(prior / "frozen.json") == FROZEN, "Wrong buy cohort")
    pin = read(prior / "frozen.json")
    require(pin["trainingOnly"] and pin["control"] == digest(train / "frozen.json")
            and points.key(pin["tasks"]) == pairs.TRAIN and len(pin["tasks"]) == 140, "Expected train")
    base = read(train / "frozen.json")
    ref = branch.ref
    audit.match(base["networks"], ref.EXPECTED, "Wrong network manifest")
    for name in ref.EXPECTED:
        ref.read_verified((ref.SOURCE if name.endswith(".py") else ref.WEIGHTS.parent) / name)
    groups = {g["seed"]: g for g in base["groups"]}
    simulator = collect.build(verify=True)
    original, sha = audit.offline_engine()
    require(sha == pin["engine"], "Changed buy engine")
    book = _book()[2]
    tasks, omitted = [], []
    for q in pin["tasks"]:
        s = q["seed"]
        home, buy = train / str(s), prior / "buy" / str(s)
        require(126940000 <= s < 126940400 and groups[s]["cohort"] == q["cohort"], "Foreign seed")
        audit.match(read(home / "plan.json"), collect.invocation(simulator, home, base, groups[s]),
                    "Wrong training invocation")
        label = pairs.receipt(q, "buy")
        audit.match(read(buy / "plan.json"), pairs.spec_for(home, buy, label, original, sha), "Wrong buy")
        task = target(buy, q, book)
        if task:
            tasks.append(task)
        else:
            omitted.append(s)
    require(len(tasks) == 102 and len(set(omitted + [t["seed"] for t in tasks])) == 140,
            f"Changed training coverage: {len(tasks)} targets")
    require(sha256(audit.canonical(tasks).encode()).hexdigest() == TASKS, "Changed sale interventions")
    return tasks, omitted


def invocation(train, dst, exe, sha, task):
    spec = read(train / str(task["seed"]) / "plan.json")
    spec["args"][:2] = [str(exe), str(dst)]
    spec["settings"].update(SH_PREP_DUMP=str(dst / "boards.jsonl"), ARK_BUY_KEEP=json.dumps(task))
    spec["engine"] = sha
    return spec


def bind(task, events, actions, kind, book):
    """Bind the pre-override sale UID to one specific owned card, not just its name."""
    require(len(events) == 2, "Expected two interventions")
    original, proposal = events
    family = task["family"]
    for event, key in zip(events, ("first", "second")):
        mark = task[key]
        step = mark["step"]
        data = {k: v for k, v in event.items() if k not in ("original", "appliedChoice", "uid", "copies")}
        audit.match(data, dict(mark, seed=task["seed"]), "Wrong intervention")
        before, after = actions[step]
        require(before["round"] == 12 and after["ok"] and before["act"] == after["act"] ==
                event["appliedChoice"], "Unapplied intervention")
    require(type(original["uid"]) is int and type(original["copies"]) is int and
            original["uid"] == original["copies"] == 0 and json.loads(original["original"]) ==
            {"kind": "refresh"} and json.loads(original["appliedChoice"]) ==
            {"kind": "buy", "idx": task["slot"]}, "Different buy")
    before, after = (inventory(r, book) for r in actions[task["first"]["step"]])
    added = [u for u in after.keys() - before.keys() if after[u][0] == task["code"]]
    require(len(added) == 1 and all(after.get(u) == card for u, card in before.items() if card[0] in family),
            "No uniquely identified purchase")
    uid = proposal["uid"]
    require(type(uid) is int and uid > 0 and type(proposal["copies"]) is int and proposal["copies"] == 1 and
            json.loads(proposal["original"]) == {"kind": "sell", "uid": uid} and
            json.loads(proposal["appliedChoice"])["kind"] == kind and kind in KINDS and kind != "sell",
            "Unexpected sale or replacement")
    held = inventory(actions[task["second"]["step"]][0], book)
    require({u: card for u, card in held.items() if card[0] in family} ==
            {uid: (task["sale_code"], task["zone"])}, "Wrong last copy")
    if uid == added[0]:
        for j in range(task["first"]["step"] + 1, task["second"]["step"]):
            require(all(inventory(r, book).get(uid, (None,))[0] in family for r in actions[j]),
                    "Discontinuous purchase UID")
    return added[0], uid


def track(task, actions, finish, uid, book):
    """Follow exact UID, same family and cleanup separately. No next decision after End."""
    j = task["second"]["step"]
    family = task["family"]
    later = [(i, pair) for i, pair in sorted(actions.items()) if i > j and pair[0]["round"] <= 14]
    ended = json.loads(actions[j][1]["act"])["kind"] == "end"
    steps12 = [i for i, pair in later if pair[0]["round"] == 12]
    require((not steps12 and ended) or (not ended and steps12 == list(range(j+1, steps12[-1]+1))
            and json.loads(actions[steps12[-1]][1]["act"])["kind"] == "end"), "Missing R12 successor")
    sold = []
    for i, (before, after) in later:
        op = json.loads(before["act"])
        if op["kind"] != "sell":
            continue
        old = inventory(before, book)
        u = op["uid"]
        require(u in old and after["ok"] and u not in inventory(after, book)
                and after["sold"] == before["sold"] + 1, "Unconfirmed later sale")
        if old[u][0] in family:
            sold.append(dict(step=i, round=after["round"], uid=u, target=u == uid,
                             last=sum(c in family for c, _ in old.values()) == 1))
    first = next((s for s in sold if s["target"]), None)
    locations = {}
    for rnd in (12, 13, 14):
        if rnd in finish:
            locations[str(rnd)] = {}
            for point in ("layout", "cleanup", "end"):
                card = inventory(finish[rnd][point], book).get(uid)
                require(card is None or card[0] in family, "Reused UID")
                locations[str(rnd)][point] = card[1] if card else 0
        else:
            locations[str(rnd)] = None
    return dict(sales=sold, firstUidSale=first, locations=locations,
                immediatelySold=(bool(first and first["step"] == j+1) if not ended else None),
                resoldR12=bool(first and first["round"] == 12),
                familyResoldR12=any(s["round"] == 12 for s in sold),
                heldAfterChoice=uid in inventory(actions[j][1], book))


def verify_cards(dst, task, run, actions, finish, book):
    """Compare seat-zero action receipts to the policy input and final board dump."""
    s, game = task["seed"], run.games[0]
    require(game["band"] == "band_bonus" and game["seed"] == s and game["start"] == 0
            and list(finish) == list(range(1, len(game["real"]["lp"]) + 1)), "Wrong seat or round")
    expected = []
    for i in range(game["n"]):
        rnd = int(run.round[i])
        k = int(run.ct[run.koff[i] + run.a[i]])
        if rnd not in (12, 13, 14) or k >= 14:
            continue
        expected.append(i)
        before, after = actions[i]
        require(before["round"] == rnd and (k >= 9 or json.loads(before["act"])["kind"] == KINDS[k]),
                "Wrong economic receipt")
        cards = run.ti[run.toff[i]:run.toff[i+1]]
        held = [(int(u[1]), int(u[11])) for u in cards if u[0] == 1]
        require(sorted(held) == sorted(inventory(before, book).values()), "Receipt/token disagreement")
        if k == 2:
            require(after["ok"] and after["sold"] == before["sold"] + 1, "Unsuccessful sale")
    require(expected == [i for i, (r, _) in actions.items() if 12 <= r["round"] <= 14],
            "Missing or extra action receipts")
    codes = _book()[0]
    seen = []
    with (dst / "boards.jsonl").open(encoding="utf-8-sig") as stream:
        for line in stream:
            row = json.loads(line)
            st = row["q"]["st"]
            r = st["round"]
            if st["band"] != "band_bonus" or r not in (12, 13, 14):
                continue
            seen.append(r)
            board = {p[0]: codes[p[4]] for p in row["a"]["board"] if p[3] == "chess"}
            end = inventory(finish[r]["end"], book)
            require(st["seed"] == s and board == {u: c for u, (c, z) in end.items() if z == 1},
                    "End board and UID ledger disagree")
    require(seen == [r for r in finish if 12 <= r <= 14], "Missing board dump")


def check(train, prior, out, task, q):
    import numpy as np
    s, a, b = task["seed"], task["first"], task["second"]
    home, buy, dst = train / str(s), prior / "buy" / str(s), out / str(s)
    audit.check_log(home, 1)
    audit.check_log(buy, 1, pairs.receipt(q, "buy"))
    audit.check_log(dst, 1)
    bands = read(home / "plan.json")["settings"]["ECON_COOP_BANDS"].split(",")
    changes = tuple((m["step"], m["expected"], m["alternative"]) for m in (a, b))
    old, x = audit.trajectory(home, [s], bands, np)
    bought, y = audit.trajectory(buy, [s], bands, np, plan=a)
    kept, z = audit.trajectory(dst, [s], bands, np, changes=changes)
    audit.confirm_prefix(x[s][1], y[s][1], a)
    audit.confirm_prefix(y[s][1], z[s][1], b)
    audit.check_peers(old, bought, old.games, bought.games, 12)
    audit.check_peers(bought, kept, bought.games, kept.games, 12)
    result = dict(seed=s, cohort=q["cohort"], name=q["name"], step=b["step"],
                  alternative=b["alternative"], zone=task["zone"])
    for key, path, arm in (("refresh", home, old), ("buy", buy, bought), ("keep", dst, kept)):
        f = follow(path, a["step"], task["code"])
        require(f["seed"] == s and (f["action"] == "refresh" if key == "refresh" else
                f["acquired"] and f["slot"] == task["slot"]), "Unconfirmed first choice")
        result[key] = dict(**branch.team(arm.games, s)[1], rounds=f["rounds"],
                           firstSale=f["firstSale"], firstLastSale=f["firstLastSale"])
    sale = result["buy"]["firstLastSale"]
    audit.match(sale, dict(round=12, step=b["step"], code=task["sale_code"], zone=task["zone"],
                          copies=1, lastCopy=True, removed=True), "No original last-copy sale")
    holds, actions, finish = receipts(dst, s)
    require(not holds, "Unexpected hold policy")
    book = range(1, len(_book()[0]) + 1)
    verify_cards(dst, task, kept, actions, finish, book)
    events = raw(dst, b"ARK_KEEP ")
    kind = KINDS[int(kept.ct[kept.koff[b["step"]] + b["alternative"]])]
    purchased, uid = bind(task, events, actions, kind, book)
    result.update(purchased=purchased, proposed=uid, sameUid=purchased == uid, replacement=kind,
                  **track(task, actions, finish, uid, book))
    return result


def summarize(rows):
    arms = ("refresh", "buy", "keep")
    def changes(metric, ref):
        values = [tuple(metric(r[k]) for k in (ref, "keep")) for r in rows]
        observed = [(x, y) for x, y in values if x is not None and y is not None]
        return dict(paired=len(observed), gained=observed.count((False, True)),
                    lost=observed.count((True, False)))

    def per_round(rnd):
        def count(arm):
            states = [r[arm]["rounds"][rnd] for r in rows]
            return dict(reached=sum(t["reached"] for t in states),
                        fielded=sum(t["fielded"] is True for t in states),
                        cores=sum(t["cores"] for t in states if t["reached"]))
        where = [r["locations"][rnd]["end"] for r in rows if r["locations"][rnd] is not None]
        return dict(arms={k: count(k) for k in arms}, uidHeld=sum(bool(z) for z in where),
                    uidFielded=where.count(1), versusBuy=changes(lambda arm: arm["rounds"][rnd]["fielded"], "buy"))

    return dict(total=len(rows), sameUid=sum(r["sameUid"] for r in rows),
                byReplacement=dict(Counter(r["replacement"] for r in rows)),
                heldAfterChoice=sum(r["heldAfterChoice"] for r in rows),
                nextAvailable=sum(r["immediatelySold"] is not None for r in rows),
                soldNext=sum(r["immediatelySold"] is True for r in rows),
                resoldR12=sum(r["resoldR12"] for r in rows),
                familyResoldR12=sum(r["familyResoldR12"] for r in rows),
                rounds={r: per_round(r) for r in ("12", "13", "14")},
                team={k: dict(wins={arm: sum(r[arm][k] for r in rows) for arm in arms},
                              versusBuy=changes(lambda arm: arm[k], "buy"),
                              versusRefresh=changes(lambda arm: arm[k], "refresh"))
                      for k in ("win", "hid", "hcl")})


def report(train, prior, out, tasks, write):
    originals = {q["seed"]: q for q in read(prior / "frozen.json")["tasks"]}
    rows = [check(train, prior, out, t, originals[t["seed"]]) for t in tasks]
    result = dict(frozen=digest(out / "frozen.json"), trainingOnly=True, verifiedLive=False,
                  summary=summarize(rows), cases=rows)
    if write and not (out / "report.json").exists():
        branch.save(out / "report.json", result)
    audit.match(read(out / "report.json"), result, "Changed audited results")
    print(json.dumps(result["summary"], indent=2))


def run(train, prior, out, mode, jobs):
    require(jobs in (1, 2), "At most two simulation workers")
    tasks, omitted = schedule(train, prior)
    exe = engine.build(verify=True)
    sha = digest(exe)
    frozen = dict(trainingOnly=True, source=FROZEN, engine=sha, tasks=tasks,
                  noLastSaleR12=omitted, deviceInputs=0)
    if mode == "launch":
        out.mkdir(parents=True, exist_ok=False)
        branch.save(out / "frozen.json", frozen)
    audit.match(read(out / "frozen.json"), frozen, "Changed R12 schedule")
    print("Frozen", len(tasks), digest(out / "frozen.json"), flush=True)

    def one(task):
        dst = out / str(task["seed"])
        spec = invocation(train, dst, exe, sha, task)
        if mode == "launch" or (mode == "resume" and not dst.exists()):
            collect.run(dst, spec)
        audit.match(read(dst / "plan.json"), spec, "Replay settings drift")
        audit.check_log(dst, 1)
        require(len(raw(dst, b"ARK_KEEP ")) == 2, "Missing forced choice")

    one(tasks[0])
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n, _ in enumerate(pool.map(one, tasks[1:]), 2):
            if n % 10 == 0 or n == len(tasks):
                print("Checked", n, flush=True)
    report(train, prior, out, tasks, mode in ("launch", "resume", "report"))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("train", "prior", "out"):
        cli.add_argument(name, type=Path)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--launch", dest="mode", action="store_const", const="launch")
    modes.add_argument("--resume", dest="mode", action="store_const", const="resume")
    modes.add_argument("--report", dest="mode", action="store_const", const="report")
    cli.add_argument("--jobs", type=int, choices=(1, 2), default=2)
    args = cli.parse_args()
    run(args.train.resolve(), args.prior.resolve(), args.out.resolve(), args.mode, args.jobs)
