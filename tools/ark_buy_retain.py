"""Read-only proof for a greedy R10–12 buy and sustained last-copy protection through R14."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ark_buy_follow import _book
from ark_buy_keep import KINDS, audit, branch, inventory, last_sale, raw, read, receipts, require
from ark_final_board import _frame, _index
from ark_trade_targets import _inputs

CAP = 160
FIELDS = ("step", "round", "count", "expected", "alternative")


def validate(task):
    require(set(task) == {"seed", "first", "code", "family", "slot"}, "Unexpected plan fields")
    m = task["first"]
    require(set(m) == set(FIELDS) and all(type(m[k]) is int for k in FIELDS)
            and 10 <= m["round"] <= 12 and m["step"] >= 0
            and 0 <= m["expected"] < m["count"] and 0 <= m["alternative"] < m["count"]
            and m["expected"] != m["alternative"], "Invalid opening decision")
    require(all(type(task[k]) is int for k in ("seed", "code", "slot")) and
            0 <= task["slot"] < 8 and 0 <= task["seed"] < 2**32, "Bad plan")
    name, normal, elite = _book()[2][task["code"]]
    audit.match(task["family"], [normal, elite], "Wrong ordinary/elite pair")
    return name


def invocation(train, dst, exe, sha, task):
    validate(task)
    home = train if (train / "plan.json").is_file() else train / str(task["seed"])
    spec = read(home / "plan.json")
    require(spec["args"][2:5] == ["policy", "1", str(task["seed"])] and
            spec["settings"]["ECON_COOP_BANDS"].split(",")[0] == "band_bonus"
            and not any(k.startswith("ARK_") for k in spec["settings"]), "Wrong original game")
    spec["args"][:2] = [str(exe), str(dst)]
    spec["settings"].update(SH_PREP_DUMP=str(dst / "boards.jsonl"), ARK_BUY_RETAIN=json.dumps(task))
    spec["engine"] = sha
    return spec


def mark(record):
    return {k: record[k] for k in FIELDS}


def prefix(before, after, changes):
    """The first decision at which two policies diverge is itself checked."""
    if changes:
        audit.confirm_prefix(before, after, mark(changes[0]))
    else:
        audit.match(before, after, "Drift despite no additional intervention")


def _identify(inputs, task):
    ti, tf, kinds, ptr, ids, _, _, _ = inputs
    a, code, slot = task["first"], task["code"], task["slot"]
    j = a["alternative"]
    p, other = ptr[j]
    require(ti[0][3:5] == (a["round"], 1) and len(kinds) == a["count"]
            and kinds[a["expected"]] == 3 and kinds[j] == 1 and ids[j] == code and kinds.count(0) == 1
            and 0 < p < len(ti) and other == -1 and ti[p][:3] == (2, code, 0)
            and ti[p][5] == slot + 1 and sum(t[0] == 2 and t[5] == slot + 1 for t in ti) == 1,
            "Unbound first buy")
    return bool(tf[p][10])


def acquired(before, after, family, code, merge):
    """A merge can preserve an earlier UID. Never attribute that UID to the purchase."""
    def counts(cards):
        return [sum(c == target for c, _ in cards.values()) for target in family]
    expected = counts(before)
    if merge:
        require(expected[0] >= 2 and code == family[0], "Unverified merge")
        expected = [expected[0] - 2, expected[1] + 1]
    else:
        expected[family.index(code)] += 1
    require(counts(after) == expected, "Missing purchase delta")
    if merge:
        return None
    added = [u for u in after.keys() - before.keys() if after[u][0] == code]
    require(len(added) == 1 and all(after.get(u) == v for u, v in before.items() if v[0] in family),
            "Ambiguous purchase UID")
    return added[0]


def _override(event, before, after, expected, *, uid, code, zone, kind):
    op = json.loads(event["appliedChoice"])
    require(after["ok"] and before["act"] == after["act"] == event["appliedChoice"]
            and kind != "sell" and op["kind"] == kind and type(event["ns"]) is int and event["ns"] >= 0,
            "Failed or wrong intervention")
    want = {"kind": "sell", "uid": uid} if uid else {"kind": "refresh"}
    audit.match(json.loads(event["original"]), want, "Wrong proposed action")
    actual = {k: v for k, v in event.items() if k not in ("appliedChoice", "original", "ns")}
    audit.match(actual, dict(expected, uid=uid, copies=int(uid != 0), code=code, zone=zone),
                "Unbound intervention")
    return dict(actual, kind=kind, ns=event["ns"])


def _economic_steps(run, actions, costs, task):
    start, game = task["first"]["round"], run.games[0]
    require(game["start"] == 0 and game["seed"] == task["seed"] and game["band"] == "band_bonus",
            "Wrong seat")
    expected = []
    for j in range(game["n"]):
        # Card drafts (10), links, commands and layout choices bypass prep_step.
        if 10 <= run.round[j] <= 14 and run.ct[run.koff[j] + run.a[j]] <= 9:
            expected.append(j)
    require(expected == [i for i, pair in actions.items() if 10 <= pair[0]["round"] <= 14]
            == [r["step"] for r in costs], "Missing economic action or timer")
    for i, record in zip(expected, costs):
        require(record["round"] == int(run.round[i]) == actions[i][0]["round"] and
                record["seed"] == task["seed"] and type(record["ns"]) is int and record["ns"] >= 0,
                "Mismatched timer")
    return {c["step"]: c["ns"] for c in costs if c["round"] >= start}


def _verify_steps(dst, task, run, actions, events, timings, np):
    a, family = task["first"], task["family"]
    book = range(1, len(_book()[0]) + 1)
    ids = np.memmap(dst / "cA.u16", "<u2", mode="r")
    changes, trades, ledger = [], [], []
    purchased = None
    for i, elapsed in timings.items():
        before, after = actions[i]
        old, new = inventory(before, book), inventory(after, book)
        lo, hi = map(int, run.koff[i:i+2])
        current, top = int(run.a[i]), int(run.lg[lo:hi].argmax())
        chosen, kind = json.loads(before["act"]), int(run.ct[lo+current])
        require(kind <= 9 and (kind == 9 or chosen["kind"] == KINDS[kind]), "Unexpected action kind")
        cells = run.ti[run.toff[i]:run.toff[i+1]]
        held = [(int(u[1]), int(u[11])) for u in cells if u[0] == 1]
        require(sorted(held) == sorted(old.values()), "Wrong UID inventory")
        if i < a["step"]:
            continue
        prev = sorted([u, c, z] for u, (c, z) in old.items() if c in family)
        nxt = sorted([u, c, z] for u, (c, z) in new.items() if c in family)
        if i == a["step"] or prev != nxt or top != current:
            ledger.append(dict(step=i, round=before["round"], before=prev, after=nxt,
                               action=chosen["kind"], success=after["ok"]))
        if i == a["step"]:
            merge = _identify(_inputs(dst, i), task)
            require(chosen == {"kind": "buy", "idx": task["slot"]}, "Wrong purchased slot")
            purchased = acquired(old, new, family, task["code"], merge)
            expected, uid, code, zone = a, 0, task["code"], 0
        elif run.ct[lo + top] == 2 and int(ids[lo + top]) in family:
            match = last_sale(_inputs(dst, i), top, family, i)
            if not match:
                u = chosen["uid"]
                require(len(prev) > 1 and current == top and old[u][0] == int(ids[lo + top])
                        and after["ok"] and u not in new and after["sold"] == before["sold"] + 1,
                        "Unconfirmed non-last sale")
                trades.append(dict(step=i, round=before["round"], uid=u, copies=len(prev)))
                continue
            expected = dict(match["second"], round=before["round"])
            code, zone = match["sale_code"], match["zone"]
            require(len(prev) == 1 and prev[0][1:] == [code, zone], "Wrong last-copy UID")
            uid = prev[0][0]
        else:
            require(current == top, "Changed unrelated choice")
            continue
        require(current == expected["alternative"] and len(changes) < len(events),
                "Bypass or non-maximal alternative")
        change = _override(events[len(changes)], before, after, dict(expected, seed=task["seed"]),
                           uid=uid, code=code, zone=zone, kind=KINDS[kind])
        require(change["ns"] <= elapsed, "Inconsistent timing")
        changes.append(dict(change, held=uid in new if uid else None, decisionNs=elapsed))
    require(len(changes) == len(events) > 0, "Missing or unexpected retention")
    return dict(changes=changes, purchased=purchased, otherSales=trades, ledger=ledger)


def termination(ops):
    """Keep even an exhausted round. End, the 160-step cap and failure abort are separate."""
    require(ops, "Missing reached round")
    n = len(ops)
    end = [i for i, (kind, _) in enumerate(ops) if kind == "end"]
    failures = sum(not ok for _, ok in ops)
    require(end in ([], [n-1]) and n <= CAP and failures <= 13, "Invalid termination")
    require(end or n == CAP or failures == 13, "Unexplained missing End")
    return dict(steps=n, failures=failures, ended=bool(end), hitLimit=n == CAP,
                capped=not end and n == CAP, aborted=not end and failures == 13)


def _rounds(dst, task, run, actions, finish, timings, changes):
    game = run.games[0]
    first, family = task["first"]["round"], task["family"]
    codes, names, _ = _book()
    book = range(1, len(codes) + 1)
    require(list(finish) == list(range(1, len(game["real"]["lp"]) + 1)), "Incomplete round ledger")
    observed = {}
    with (dst / "boards.jsonl").open(encoding="utf-8-sig") as stream:
        for line in stream:
            row = json.loads(line)
            st = row["q"]["st"]
            rnd = st["round"]
            if st["band"] != "band_bonus" or not first <= rnd <= 14:
                continue
            require(st["seed"] == task["seed"] and rnd not in observed and rnd in finish,
                    "Wrong board identity")
            _, court = _frame(st, row["a"], game["real"], codes, names)
            phases = {p: inventory(r, book) for p, r in finish[rnd].items()}
            board = {v[0]: codes[v[4]] for v in row["a"]["board"] if v[3] == "chess"}
            require(board == {u: c for u, (c, z) in phases["end"].items() if z == 1},
                    "Final board UID mismatch")
            idx = [i for i in timings if actions[i][0]["round"] == rnd]
            require(idx and idx == list(range(idx[0], idx[-1]+1)), "Step gap")
            ops = [(json.loads(actions[i][1]["act"])["kind"], actions[i][1]["ok"]) for i in idx]
            stats = termination(ops)
            ok = Counter(k for k, applied in ops if applied)
            us = row["q"]["us"]
            require(us["steps"] == len(idx) and us["sells"] == ok["sell"] and us["buys"] == ok["buy"]
                    and us["refreshes"] == ok["refresh"], "Mismatched action counters")
            before = ([p for _, p in st["board"]], st["hand"], st["temp"])
            source = {p["u"]: (codes[p["id"]], z) for z, group in enumerate(before, 1)
                      for p in group if p and p["k"] == "chess"}
            require(source == inventory(actions[idx[-1]][1], book), "Unmatched inventory before layout")
            phases["pre"] = source
            held = {p: sorted([u, c, z] for u, (c, z) in cards.items() if c in family)
                    for p, cards in phases.items()}
            interrupted = [e for e in changes[1:] if e["round"] == rnd]
            observed[rnd] = dict(reached=True, **stats, uid=held, owned=len(held["end"]),
                                 fielded=any(z == 1 for _, _, z in held["end"]),
                                 elite=any(z == 1 and c == family[1] for _, c, z in held["end"]),
                                 cores=len(court), sales=us["sells"], blocked=len(interrupted),
                                 decisionNs=sum(timings[i] for i in idx),
                                 guardNs=sum(e["ns"] for e in interrupted))
    require(list(observed) == [r for r in finish if first <= r <= 14], "Missing reached board")
    missing = {key: None for key in observed[first]}
    return {str(r): observed.get(r, dict(missing, reached=False)) for r in range(first, 15)}


def verify(task, buy: Path, dst: Path, home: Path):
    """Verify one training game. Paths are the one-buy, sustained and original greedy folders."""
    import numpy as np
    name = validate(task)
    s, a = task["seed"], task["first"]
    label = dict(seed=s, plan=a, actions=[3, 1], original=dict(kind="refresh"),
                 changed=dict(kind="buy", idx=task["slot"]))
    audit.check_log(home, 1)
    audit.check_log(buy, 1, label)
    audit.check_log(dst, 1)
    spec = read(dst / "plan.json")
    audit.match(json.loads(spec["settings"]["ARK_BUY_RETAIN"]), task, "Wrong retention settings")
    bands = read(home / "plan.json")["settings"]["ECON_COOP_BANDS"].split(",")
    events = raw(dst, b"ARK_RETAIN ")
    require(events and mark(events[0]) == a, "No initial buy")
    altered = tuple((e["step"], e["expected"], e["alternative"]) for e in events)
    old, x = audit.trajectory(home, [s], bands, np)
    bought, y = audit.trajectory(buy, [s], bands, np, plan=a)
    kept, z = audit.trajectory(dst, [s], bands, np, changes=altered)
    audit.confirm_prefix(x[s][1], y[s][1], a)
    prefix(y[s][1], z[s][1], events[1:])
    audit.check_peers(old, bought, old.games, bought.games, a["round"])
    audit.check_peers(bought, kept, bought.games, kept.games, events[1]["round"] if len(events)>1 else 16)
    _index(spec, kept.games)
    holds, actions, finish = receipts(dst, s)
    require(not holds, "Extraneous intervention")
    timings = _economic_steps(kept, actions, raw(dst, b"ARK_COST "), task)
    details = _verify_steps(dst, task, kept, actions, events, timings, np)
    rounds = _rounds(dst, task, kept, actions, finish, timings, details["changes"])
    return dict(seed=s, name=name, rounds=rounds, team=branch.team(kept.games, s)[1], **details)
