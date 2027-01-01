"""Training targets after a proposed sale, from the pinned four-arm Rust trial.

Nothing here is a decision-time feature. In particular, the comparison operator
is identified by the observe arm's *subsequent* purchase. Null is unobserved.
"""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch import save, team
from alpha040_lineups import digest, read, require
from ark_final_board import CHESS, VOCAB
from ark_hold_audit import RELEASE, verify_events
from ark_hold_trial import ARMS
from ark_hold_value import TRIAL
from ark_pair_audit import check_log, check_peers, match
from ark_policy import KINDS

LIMIT = 14
FOLLOWUP = ("followupBought", "followupUpgrade", "followupFieldedUpgrade",
            "followupUpgradeBy14", "followupFieldedBy14")


def catalog():
    chess = read(CHESS)
    return {i: (chess[k]["baseId"], chess[k]["name"], chess[k]["isGolden"])
            for i, k in enumerate(read(VOCAB)["chess"], 1)}


def inventory(row, book):
    cards = {}
    for uid, code, zone in row["cards"]:
        require(type(uid) is int and uid > 0 and uid not in cards and type(code) is int and code in book
                and type(zone) is int and zone in (1, 2, 3), "Invalid card receipt")
        cards[uid] = (code, zone)
    return cards


def shop(run, i):
    """Unsold shelf identity and real offered chess buys, using one-based slot IDs."""
    lo, hi = map(int, run.koff[i:i+2])
    start, end = map(int, run.toff[i:i+2])
    shelf = {}
    for p in range(start, end):
        t = run.ti[p]
        if t[0] == 2 and run.tf[p, 5] == 0 and run.tf[p, 15] == 0:
            slot = int(t[5])
            require(1 <= slot <= 8 and slot not in shelf, "Ambiguous shop")
            shelf[slot] = (int(t[1]), int(t[2]))
    offered = {}
    for j in range(lo, hi):
        if run.ct[j] != 1:
            continue
        p = start + int(run.ptr[j, 0])
        require(start <= p < end and run.ti[p, 0] == 2, "Unbound purchase")
        slot, code = int(run.ti[p, 5]), int(run.ids[j])
        require(slot in shelf and shelf[slot][0] == code and slot not in offered, "Purchase slot drift")
        offered[slot] = code
    return shelf, offered


def purchases(run, game, pairs, first):
    """Associate a successful buy with its pre-action card, not a refreshed slot."""
    buys = {}
    for step in range(first["step"], game["n"]):
        i = game["start"] + step
        if run.round[i] > LIMIT:
            break
        j = int(run.koff[i]) + int(run.a[i])
        kind = int(run.ct[j])
        if kind in (10, 12, 14, 15):  # pre-prep choices and the separate layout path
            require(step not in pairs, "Unexpected prep application")
            continue
        require(step in pairs, "Missing action receipt")
        before, after = pairs[step]
        act = json.loads(before["act"])
        require(before["round"] == int(run.round[i]) and 0 <= kind <= 9
                and (KINDS + ("offer",))[kind] == act["kind"],
                "Action or round drift")
        lo, hi = map(int, run.toff[i:i+2])
        tokens = run.ti[lo:hi]
        require(sorted((int(x[1]), int(x[11])) for x in tokens if x[0] == 1)
                == sorted((k, z) for _, k, z in before["cards"]), "Card observation drift")
        if act["kind"] != "buy" or not after["ok"]:
            continue
        p = lo + int(run.ptr[j, 0])
        slot = act["idx"] + 1
        require(type(act["idx"]) is int and lo <= p < hi and int(run.ti[p, 5]) == slot, "Wrong selected slot")
        code = shop(run, i)[1][slot]
        if code:
            buys[step] = dict(step=step, round=before["round"], slot=slot, code=code,
                              spent=before["gold"] - after["gold"])
    return buys


def reference_purchase(first, pairs, buys, get_shop, book):
    """Only credit a new option on an unchanged, open shelf immediately after sale."""
    j, uid = first["step"], first["uid"]
    before, after = pairs[j]
    require(json.loads(before["act"]) == dict(kind="sell", uid=uid) and after["ok"]
            and uid in inventory(before, book) and uid not in inventory(after, book)
            and after["sold"] > before["sold"], "No applied control sale")
    buy = buys.get(j + 1)
    if not buy or buy["round"] != first["rnd"] or buy["spent"] <= 0:
        return None
    prev, post = pairs[j+1]
    if before["offers"] or prev["offers"]:
        return None
    shelf, old = get_shop(j)
    new, offered = get_shop(j+1)
    slot, code = buy["slot"], buy["code"]
    require(slot in offered and offered[slot] == code and post["ok"]
            and json.loads(prev["act"]) == dict(kind="buy", idx=slot-1)
            and post["act"] == prev["act"] and post["gold"] < prev["gold"]
            and buy["spent"] == prev["gold"] - post["gold"], "Unconfirmed purchase")
    if shelf != new or slot in old:
        return None
    family, name, _ = book[code]
    def counts(x):
        copies = [(book[c][2], zone) for c, zone in inventory(x, book).values() if book[c][0] == family]
        return len(copies), sum(e for e, _ in copies), sum(e and z == 1 for e, z in copies)
    n, gold, board = counts(prev)
    m, elite, field = counts(post)
    require(m > n or elite > gold, "Reference purchase lacks inventory change")
    return dict(**buy, name=name, immediateUpgrade=elite > gold, immediateFieldedUpgrade=field > board)


def ordered(first, pairs, finish):
    """Within each round, the three closing receipts follow all econ actions."""
    require(list(finish) == list(range(1, len(finish)+1)) and first["rnd"] in finish,
            "Missing preparation round")
    history = []
    for r in range(first["rnd"], min(LIMIT, len(finish))+1):
        for step in sorted(pairs):
            before, after = pairs[step]
            if step >= first["step"] and before["round"] == r:
                history.extend((before, after))
        for point in ("layout", "cleanup", "end"):
            row = finish[r].get(point)
            require(row and row["point"] == point and row["round"] == r, "Wrong closing snapshot")
            history.append(row)
    require(history[0] == pairs[first["step"]][0] and history[0]["round"] == first["rnd"]
            and all(a["step"] <= b["step"] for a,b in zip(history,history[1:])),
            "Out-of-order receipt")
    return history


def labels(history, first, buys, book, reference=None):
    """Follow the original UID separately from new copies and upgrades through R14."""
    uid, rnd = first["uid"], first["rnd"]
    prev = history[0]
    held = inventory(prev, book)
    require(uid in held and prev["point"] == "before" and prev["step"] == first["step"]
            and prev["round"] == rnd, "Wrong first UID")
    original = book[held[uid][0]][0]
    family = book[reference["code"]][0] if reference else None
    upgrades, deployments, ends, exit_event = [], [], {}, None
    elite_uids, fielded = {}, {}
    for row in history[1:]:
        r, step, point = row["round"], row["step"], row["point"]
        require(rnd <= r <= LIMIT and row["ok"] is True, "Unverified application")
        cards = inventory(row, book)
        event = dict(round=r, step=step, point=point)
        act = json.loads(row["act"]) if point == "after" else {}
        if point == "before" and prev["round"] == r:
            require(prev["point"] == "after" and held == cards and prev["gold"] == row["gold"],
                    "Intervening inventory change")
        if point == "after":
            require(prev["point"] == "before" and prev["step"] == step and prev["round"] == r
                    and prev["act"] == row["act"], "Unpaired action")
        if act.get("kind") == "sell" and act.get("uid") == uid:
            require(uid in held and uid not in cards and row["sold"] > prev["sold"],
                    "Missing UID sale receipt")
        if uid in cards:
            require(exit_event is None and book[cards[uid][0]][0] == original, "Reused original UID")
        # Count actual normal-to-elite changes on an applied action. Transfers,
        # an already elite purchase and a later sighting are not upgrades.
        merged = set()
        for u, (code, zone) in cards.items():
            base, name, elite = book[code]
            prior = held.get(u)
            if point == "after" and elite and (not prior or prior[0] != code):
                old = Counter(book[c][2] for c, _ in held.values() if book[c][0] == base)
                new = Counter(book[c][2] for c, _ in cards.values() if book[c][0] == base)
                if old[False] > new[False] and new[True] > old[True]:
                    require(u not in elite_uids, "Duplicate upgrade")
                    elite_uids[u] = code
                    merged.add(base)
                    upgrades.append(dict(**event, uid=u, code=code, name=name, action=act["kind"]))
            if zone == 1 and prior != (code, 1):
                deployments.append(dict(**event, uid=u, code=code, name=name))
            if zone == 1 and elite_uids.get(u) == code:
                fielded.setdefault(u, r)
        if uid in held and uid not in cards:
            cause = "unknown"
            if act.get("kind") == "sell" and act.get("uid") == uid:
                cause = "sale"
            elif point == "cleanup" and prev["point"] == "layout":
                cause = "cleanup"
            elif original in merged:
                cause = "merge"
            exit_event = dict(**event, cause=cause, sales=row["sold"]-prev["sold"],
                              gold=row["gold"]-prev["gold"])
        if point == "end":
            require(r not in ends, "Repeated end receipt")
            ends[r] = dict(uid=uid in cards, fielded=uid in cards and cards[uid][1] == 1,
                           sameName=any(book[c][0] == original for c,_ in cards.values()))
        held, prev = cards, row

    complete = LIMIT in ends
    require(rnd in ends and history[-1]["point"] == "end", "Missing closing receipt")
    def by14(condition):
        return True if condition else (False if complete else None)
    for x in upgrades:
        x["fieldedRound"] = fielded.get(x["uid"])
    targets = dict(uidAtEnd=ends[rnd]["uid"], uidFieldedEnd=ends[rnd]["fielded"],
                   uidAt14=ends.get(LIMIT, {}).get("uid"), uidFielded14=ends.get(LIMIT, {}).get("fielded"),
                   uidSoldSameRound=bool(exit_event and exit_event["cause"]=="sale" and exit_event["round"]==rnd),
                   cleanupLost=by14(exit_event and exit_event["cause"]=="cleanup"),
                   sameRoundBuys=sum(b["round"]==rnd for b in buys.values()),
                   sameRoundUpgrades=sum(x["round"]==rnd for x in upgrades),
                   sameRoundFieldedUpgrades=sum(v==rnd for v in fielded.values()),
                   everUpgrade=by14(upgrades), everFieldedUpgrade=by14(fielded))
    followup = None
    if reference:
        bought = [b for b in buys.values() if book[b["code"]][0] == family]
        gained = [x for x in upgrades if book[x["code"]][0] == family]
        on = [x["fieldedRound"] for x in gained if x["fieldedRound"] is not None]
        followup = dict(name=reference["name"], buys=bought,
                        firstUpgradeRound=gained[0]["round"] if gained else None,
                        firstFieldedRound=min(on, default=None))
        targets.update(followupBought=any(b["round"]==rnd for b in bought),
                       followupUpgrade=any(x["round"]==rnd for x in gained),
                       followupFieldedUpgrade=rnd in on,
                       followupUpgradeBy14=by14(gained), followupFieldedBy14=by14(on))
    else:
        targets.update(dict.fromkeys(FOLLOWUP))
    return dict(targets=targets, exit=exit_event, upgrades=upgrades, deployments=deployments,
                followup=followup, ends=ends)


def verify_boards(folder, seed, finish):
    """A missing operator cannot be replaced by a different UID of the same tier."""
    codes = {k:i for i, k in enumerate(read(VOCAB)["chess"], 1)}
    seen = []
    with (folder / "boards.jsonl").open("rb") as stream:
        for raw in stream:
            row = json.loads(raw)
            state = row["q"]["st"]
            if state["band"] != "band_bonus":
                continue
            r = state["round"]
            require(state["seed"] == seed and r in finish, "Wrong board seed or round")
            after = [(u, codes[k]) for u, _, _, kind, k, _ in row["a"]["board"] if kind == "chess"]
            held = [(u, c) for u, c, z in finish[r]["end"]["cards"] if z == 1]
            match(sorted(held), sorted(after), "Unbound final deployment")
            seen.append(r)
    match(seen, list(finish), "Missing or repeated board")


def one(root, plan, group, book, np):
    seed = group["seed"]
    arms = {}
    for arm in ARMS:
        folder = root / str(seed) / arm
        spec = read(folder / "plan.json")
        settings = spec["settings"]
        require(spec["engine"] == plan["engine"] and settings["ECON_MODE"] == "mode_multi_abyss"
                and settings["ECON_VERSION"] == "act3autochess@V3_1_1", "Wrong engine or game")
        match(json.loads(settings["ARK_HOLD_PLAN"]), dict(mode=arm, ids=plan["ids"]), "Wrong arm")
        check_log(folder, 1)
        run, line, first, hits, pairs, finish = verify_events(folder, plan, arm, seed, np)
        verify_boards(folder, seed, finish)
        seats, outcome = team(run.games, seed)
        game, = [g for g in seats if g["band"] == "band_bonus"]
        i = first["step"]
        history = ordered(first, pairs, finish)
        edit = purchases(run, game, pairs, first)
        prefix = dict(history[0])
        del prefix["act"]
        if arm == "observe":
            control, trace, origin, peers, initial = run, line, first, seats, prefix
            reference = reference_purchase(first, pairs, edit, lambda j:shop(run, game["start"]+j), book)
        else:
            require(first == origin and line[:i] == trace[:i] and line[i] == dict(trace[i], action=line[i]["action"]),
                    "Different first choice or history")
            match(prefix, initial, "Original UID or hand changed")
            check_peers(control, run, peers, seats, first["rnd"])
        record = labels(history, first, edit, book, reference)
        release = next((h for h in hits if h["reason"] in RELEASE), None)
        arms[arm] = dict(outcome=outcome, release=release, **record)
    return dict(seed=seed, cohort=group["cohort"], first=origin, reference=reference, arms=arms)


def summarize(root):
    """Only the frozen training rollouts are eligible, never validation or live logs."""
    root = Path(root).resolve()
    require(digest(root / "frozen.json") == TRIAL, "Unpinned training trial")
    plan = read(root / "frozen.json")
    require(plan["trainingOnly"] and plan["offline"] and not plan["onPolicy"] and not plan["deviceInputs"]
            and not plan["verifiedLive"] and not plan["deployed"] and list(ARMS)==plan["arms"],
            "Unexpected trial scope")
    import numpy as np
    book = catalog()
    rows = [one(root, plan, group, book, np) for group in plan["groups"]]
    matched = [r for r in rows if r["reference"]]
    totals = dict(seeds=len(rows), transfers=len(matched),
                  immediateUpgrades=sum(r["reference"]["immediateUpgrade"] for r in matched),
                  immediateFieldedUpgrades=sum(r["reference"]["immediateFieldedUpgrade"] for r in matched))
    for arm in ARMS:
        targets = [r["arms"][arm]["targets"] for r in matched]
        totals[arm] = {k:sum(x[k] is True for x in targets) for k in FOLLOWUP}
    return dict(version=1, plan=TRIAL, targetOnly=True, trainingOnly=True, offline=True,
                onPolicy=False, deviceInputs=0, verifiedLive=False, deployed=False, totals=totals, rows=rows)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    opt = parser.parse_args()
    require(not opt.output.exists(), "Output already exists")
    report = summarize(opt.root)
    save(opt.output, report)
    print(json.dumps(report["totals"], ensure_ascii=False))
