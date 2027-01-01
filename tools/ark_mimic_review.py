"""Reconstruct changed decisions and trace operator overflow without consulting later outcomes."""
from argparse import ArgumentParser
from collections import Counter
from itertools import accumulate
import json
from pathlib import Path
import struct
import sys
from types import FunctionType

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_mimic as trial
from ark_mimic import audit, diagnostic, digest, expansion, original, read, require, retain, review
from ark_overflow_trial import branch


def choice_checker():
    # The frozen checker takes its two policy callbacks from its module global
    # 'trial'. Bind a private copy to this extension without mutating the frozen
    # module or changing other callers. All receipt checks stay the same.
    check = review.verify_choices
    return FunctionType(check.__code__, dict(check.__globals__, trial=trial))


def proposals(dst):
    sales = review.actions(retain.raw(dst, b"ARK_RETAIN "))
    items = review.actions(retain.raw(dst, b"ARK_OVERFLOW "))
    return sales, items, review.changes(sales, items)


def verify(src, dst, row, parent):
    import numpy as np
    task = row["task"]
    s = task["seed"]
    bands = read(src/"plan.json")["settings"]["ECON_COOP_BANDS"].split(",")
    sales, items, changes = proposals(dst)
    _, _, old_changes = proposals(src)
    old, x = audit.trajectory(src, [s], bands, np, changes=old_changes)
    run, y = audit.trajectory(dst, [s], bands, np, changes=changes)
    mark = dict(row["change"])
    alert = mark.pop("risk")
    require(alert["item"] == trial.ITEM and mark["step"] in items, "Missing mimic avoidance")
    # The old final action can be the fallback of an earlier veto. In that
    # case proposedChoice names the old initial equipment, not the mimic.
    audit.confirm_prefix(x[s][1], y[s][1], mark)
    audit.check_peers(old, run, old.games, run.games, mark["round"])
    audit.match(branch.team(old.games,s)[1], {k:parent[k] for k in ("win","hid","hcl")}, "Wrong control")
    retain._index(read(dst/"plan.json"), run.games)
    holds, steps, finish = retain.receipts(dst, s)
    require(not holds, "Unexpected override")
    times = retain._economic_steps(run, steps, retain.raw(dst, b"ARK_COST "), task)
    choice_checker()(dst, task, run, times, steps, sales, items)
    frames = retain._rounds(dst, task, run, steps, finish, times, list(sales.values()))
    observed = review.inventory(dict(rounds=frames, team=branch.team(run.games,s)[1]))
    detail = dict(first=mark, risk=alert, firstOriginal=items[mark["step"]]["item"],
                  failures=sum(f["failures"] for f in frames.values() if f["reached"]),
                  itemVetoes=len(items), salesProtected=len(sales)-1,
                  overlap=len(items.keys() & sales.keys()), byItem=dict(Counter(str(e["item"]) for e in items.values())))
    return observed, detail


def sources(folder, task, expected):
    """Label the source of each temporary operator, including ones already present on entry."""
    _, actions, finish = retain.receipts(folder, task["seed"])
    offsets = list(accumulate((k for k, in struct.iter_unpack("<i", (folder/"kc.i32").read_bytes())), initial=0))
    choices, items = (folder/"a.i16").read_bytes(), (folder/"cI.u16").read_bytes()
    start = task["first"]
    family = task["family"]
    additions, outcomes, losses, transfers = Counter(), Counter(), [], []

    def target(row):
        return [u for u,c,_ in row["cards"] if c in family]

    for rnd, phases in finish.items():
        if not start["round"] <= rnd <= 14:
            continue
        seen = {}

        def observe(data, source, j):
            temporary = {u:c for u,c,z in data["cards"] if z == 3}
            for u in seen.keys() - temporary.keys():
                del seen[u]
            for u, code in temporary.items():
                if u not in seen:
                    seen[u] = dict(uid=u,code=code,source=source,step=j)
                    additions[source] += 1

        seq = [(j,a,b) for j,(a,b) in actions.items() if j >= start["step"] and a["round"] == rnd]
        require(seq and json.loads(seq[-1][-1]["act"])["kind"] == "end", "Incomplete preparation")
        for j, a, b in seq:
            observe(a, "entry" if j == seq[0][0] else "between", j)
            op = json.loads(a["act"])["kind"]
            if op == "equip":
                k, = struct.unpack_from("<h", choices, 2*j)
                code, = struct.unpack_from("<H", items, 2*(offsets[j]+k))
                op = f"equip-{code}"
            observe(b, op, j)
            if target(a) and not target(b):
                # A beacon can consume the target without selling it. This
                # ledger proves disappearance, not successful teammate delivery.
                require(op == "equip-91" and b["ok"] and a["sold"] == b["sold"]
                        and target(a) == [json.loads(a["act"])["target"]], "Unknown loss before cleanup")
                transfers.append(dict(round=rnd, step=j, target=target(a), item=91))
        layout, cleaned, end = (phases[k] for k in ("layout","cleanup","end"))
        observe(layout,"layout",layout["step"])
        outcomes.update(v["source"] for v in seen.values())
        require(not target(seq[-1][-1]) or target(layout), "Layout removed the last copy")
        require(not target(cleaned) or target(end), "Tail sale removed the last copy")
        if target(layout) and not target(cleaned):
            before = {u for u,_,_ in layout["cards"]}
            after = {u for u,_,_ in cleaned["cards"]}
            require(after < before and len(before-after) == cleaned["sold"]-layout["sold"]
                    and seen and set(target(layout)) <= before-after, "Unconfirmed cleanup")
            losses.append(dict(round=rnd, target=target(layout), temporary=list(seen.values()),
                               removed=sorted(before-after), step=layout["step"], room=layout["room"]))
    audit.match([r["round"] for r in losses], expected, "Wrong loss rounds")
    uses = diagnostic.inspect(folder, task)
    require(all(u["gainedElite"] and not u["tempIncreased"] for u in uses if u["category"] == "pair"),
            "Unverified immediate merge")
    return dict(additions=dict(additions), atLayout=dict(outcomes), losses=losses, uses=uses, beacon=transfers)


def describe(rows, key):
    observations = [r[key] for r in rows]
    uses = [u for o in observations for u in o["uses"]]
    def count(field):
        return dict(sum((Counter(x[field]) for x in observations), Counter()))
    return dict(additions=count("additions"), atLayout=count("atLayout"),
                beacon=sum(len(x["beacon"]) for x in observations),
                uses=dict(Counter(u["category"] for u in uses)),
                elite=sum(u["gainedElite"] for u in uses), overflow=sum(u["tempIncreased"] for u in uses))


def evaluate(batch, out, save):
    rows = trial.run(batch, out, "verify", 1)
    parent = read(batch/"overflow/report.json")["results"]
    cases = []
    for row, old in zip(rows, parent, strict=True):
        task = row["task"]
        require(old["group"] == row["group"] and old["seed"] == task["seed"], "Different opening")
        src = trial.source(batch, row)
        baseline = old["trial"]
        before = sources(src, task, baseline["losses"])
        info = None
        if row["change"] is not None:
            dst = original.destination(out,row)
            current, info = verify(src, dst, row, baseline)
            after = sources(dst, task, current["losses"])
        else:
            current, after = baseline, before
        require(not any(u["category"] == "check-space" for u in after["uses"]), "Missed mimic")
        cases.append(dict(group=row["group"], seed=old["seed"], baseline=baseline, trial=current,
                          first=info, before=before, after=after, changes=int(bool(info)),
                          overlap=int(bool(info and info["firstOriginal"] != trial.ITEM))))
    summaries = {}
    for group in original.TRAINING:
        members = [r for r in cases if r["group"] == group]
        stats = review.summarize(members)
        stats["changedGames"] = stats.pop("interventions")
        stats["priorItemFallback"] = stats.pop("overlap")
        stats.update(before=describe(members,"before"), after=describe(members,"after"))
        summaries[group] = stats
    data = dict(trainingOnly=True, verifiedLive=False, deviceInputs=0, summary=summaries, results=cases,
                plan=digest(out/"frozen.json"), script=digest(Path(__file__)), source=diagnostic.TRIAL)
    expansion.seal(out/"report.json", data, "launch" if save else "verify")
    print(json.dumps(summaries, ensure_ascii=False))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("batch", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    evaluate(args.batch.resolve(), args.out.resolve(), args.save)
