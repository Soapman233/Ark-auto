"""Rebuild each sustained protection from raw tensors, choice receipts and boards."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch import team, save
from alpha040_lineups import digest, read, require
import ark_pair_audit as audit
import ark_hold_trial as trial
import alpha040_branch as branch
from ark_core_pairs import attach, alternatives
from ark_final_board import summarize
from ark_policy import KINDS

RELEASE = ("pending", "overflow", "full", "lowLife", "noPartner")


def policy(mode, *, eligible, first, target, released, offers, overflow, room, life, rnd, partner):
    """Reconstruct the Rust rule independently. A release is permanent for this opening."""
    require(mode in trial.ARMS, "Unknown policy")
    if not eligible:
        return "outside"
    if not target:
        return "other"
    if mode == "observe":
        return "observe"
    if mode == "once" and not first:
        return "spent"
    if mode == "pivot":
        if released:
            return "released"
        for flag, reason in zip((offers>0, overflow, room==0, life<=4, rnd>=10 and not partner), RELEASE):
            if flag:
                return reason
    return "protect"


def receipts(folder, seed):
    holds, pairs, finish = [], {}, {}
    pending = None
    for line in (folder/"engine.log").read_bytes().splitlines():
        if line.startswith(b"ARK_HOLD "):
            holds.append(json.loads(line[9:]))
        elif line.startswith(b"ARK_SEAT "):
            r = json.loads(line[9:])
            point, step = r["point"], r["step"]
            require(r["seed"]==seed and type(step) is int and type(r["ok"]) is bool
                    and len(set(v[0] for v in r["cards"])) == len(r["cards"]), "Ambiguous receipt")
            if point == "before":
                require(pending is None and step not in pairs and r["ok"], "Repeated before")
                pending = r
            elif point == "after":
                require(pending is not None and all(pending[k]==r[k] for k in ("act","step","round")),
                        "Missing or wrong application")
                pairs[step] = (pending, r)
                pending = None
            else:
                group = finish.setdefault(r["round"], {})
                require(pending is None and r["act"] is None and r["ok"] and len(group)<3
                        and point == ("layout","cleanup","end")[len(group)], "Wrong cleanup receipt")
                group[point] = r
    require(pending is None and pairs and finish and all(len(x)==3 for x in finish.values()),
            "Incomplete application receipts")
    return holds, pairs, finish


def verify_events(folder, plan, arm, seed, np, *, allow_empty=False):
    hits, steps, finish = receipts(folder, seed)
    changes = tuple((r["step"], r["expected"], r["applied"]) for r in hits if r["expected"]!=r["applied"])
    bands = read(folder/"plan.json")["settings"]["ECON_COOP_BANDS"].split(",")
    run, sections = audit.trajectory(folder, [seed], bands, np, changes=changes)
    attach(run, folder, np)
    game, trace = sections[seed]
    require(list(finish) == list(range(1,len(game["real"]["lp"])+1)), "Wrong prep round count")
    ids = {int(k):v for k,v in plan["ids"].items()}
    rebuilt, first, released = [], None, False
    for step, event in enumerate(trace):
        i = game["start"]+step
        lo, hi = map(int, run.koff[i:i+2])
        left, right = map(int, run.toff[i:i+2])
        cards, global_ = run.ti[left:right], run.tf[left]
        a = int(run.lg[lo:hi].argmax())
        if run.ct[lo+a] != 2 or run.ids[lo+a] not in ids or hi-lo < 2:
            continue
        before, after = steps[step]
        index = int(run.ptr[lo+a,0])
        code = int(run.ids[lo+a])
        key = ids[code]
        rnd = event["round"]
        require(0<=index<len(cards) and cards[index,0]==1 and cards[index,1]==code
                and before["round"]==rnd, "Missing sale source")
        owned = [(int(u[1]),int(u[11])) for u in cards if u[0]==1]
        require(sorted(owned)==sorted((c,z) for _,c,z in before["cards"])
                and round(float(global_[9])*10)==before["room"]
                and round(float(global_[17])*2)==before["offers"], "Token/receipt mismatch")
        copies = sum(ids.get(c)==key for c,z in owned)
        partner = any(c in ids and ids[c]!=key for c,z in owned)
        kinds = run.ct[lo:hi].tolist()
        alt = alternatives(kinds, run.lg[lo:hi].tolist(), a).get("nonSale")
        eligible = rnd in range(1,15) and copies==1 and alt is not None
        uid = hits[len(rebuilt)]["uid"]
        require(type(uid) is int and uid>0 and [uid,code,int(cards[index,11])] in before["cards"],
                "Proposed UID absent or in wrong zone")
        new = eligible and first is None
        if new:
            first = dict(step=step, uid=uid, id=key, rnd=rnd, expected=a, alternative=alt)
        reason = policy(arm, eligible=eligible, first=new, target=first is not None and first["id"]==key,
                        released=released, offers=before["offers"], overflow=before["overflow"],
                        room=before["room"], life=round(float(global_[2])*40), rnd=rnd, partner=partner)
        released |= reason in RELEASE
        chosen = alt if reason=="protect" else a
        action = json.loads(before["act"])
        require(chosen==event["action"] and KINDS[kinds[chosen]]==action["kind"], "Wrong applied action")
        if chosen==a:
            require(action.get("uid")==uid, "Wrong sale UID")
        rebuilt.append(dict(seed=seed, round=rnd, step=step, expected=a, alternative=alt, applied=chosen,
                            id=key, uid=uid, focus=first["id"] if first else 0, firstUid=first["uid"] if first else 0,
                            copies=copies, partner=partner, first=new, reason=reason, chosen=before["act"]))
    audit.match(hits, rebuilt, "Mismatched raw sale events")
    require((first and first["step"] in steps) or (allow_empty and not first and not changes),
            "Missing first intervention point")
    return run, trace, first, hits, steps, finish


def context(run, game, first, seat, hits):
    """Inputs available at the original choice only. Price is a quote, never a receipt."""
    i = game["start"] + first["step"]
    lo = int(run.koff[i])
    sale, other = lo+first["expected"], lo+first["alternative"]
    begin, end = run.toff[i:i+2]
    src = begin + int(run.ptr[sale,0])
    global_, unit = run.tf[begin], run.tf[src]
    quote = round(float(unit[8])*6)
    prospective = []
    for j in range(begin, end):
        f = run.tf[j]
        if run.ti[j,0] != 2 or f[0] != 1 or f[5] != 0:
            continue
        price = round(float(f[2])*5)
        if (seat["room"]==0 or f[3]==0) and price <= seat["gold"]+quote:
            prospective.append(bool(f[10]))
    return dict(core=first["id"], rnd=first["rnd"], zone=int(run.ti[src,11]),
                room=seat["room"], gold=seat["gold"], life=round(float(global_[2])*40),
                deployed=run.ti[src,11].item()==1, elite=bool(unit[0]), equipped=bool(unit[5]),
                quote=quote, overflow=seat["overflow"], pending=seat["offers"]>0,
                partner=next(r for r in hits if r["first"])["partner"],
                opportunity=len(prospective), possibleMerge=any(prospective),
                alternative=int(run.ct[other]), gap=float(run.lg[sale]-run.lg[other]))


def metrics(folder, plan, seed, events):
    run, trace, first, hits, steps, finish = events
    uid, key, start = first["uid"], first["id"], first["step"]
    ids = {int(k):v for k,v in plan["ids"].items()}
    last = finish.get(14, {}).get("end")
    row, = summarize(folder)["rows"]
    def has_uid(r):
        return any(u==uid for u,_,_ in r["cards"])
    def count_core(r):
        return sum(ids.get(i)==key for _,i,_ in r["cards"])
    if last:
        names = {plan["names"][ids[i]-1] for _,i,z in last["cards"] if z==1 and i in ids}
        require(sorted(names)==row["core"], "Post-layout core mismatch")
    else:
        require(row["core"] is None, "Missing terminal board")
    attempt = [r for r in hits if r["reason"]=="protect"]
    sold = [a["round"] for step,(b,a) in steps.items() if step>=start and a["ok"]
            and json.loads(b["act"])==dict(kind="sell",uid=uid)]
    auto = [r for r,parts in finish.items() if r>=first["rnd"] and has_uid(parts["layout"])
            and not has_uid(parts["end"])]
    failed = [i for i,(b,a) in steps.items() if not a["ok"]]
    previous = steps[start][0]
    after = steps[start][1]
    first_end = finish[first["rnd"]]["end"]
    later = next((b for j,(b,_) in steps.items() if j>start and b["round"]>first["rnd"]), None)
    own = next(g for g in run.games if g["band"]=="band_bonus")
    state = context(run, own, first, previous, hits)
    overrides = [steps[h["step"]] for h in attempt]
    blocked_end = [r for r,a in overrides if json.loads(r["act"])["kind"]=="end" and r["offers"]]
    return dict(outcome=team(run.games,seed)[1], choices=len(trace), first=first, context=state,
                blockedPendingEnd=len(blocked_end), overflowSwitch=sum(r["overflow"] for r,a in overrides),
                lateSale=any(r>14 for r in sold), highestRound=max(finish),
                proposals=len(hits), blocked=len(attempt), failures=failed,
                failedOverrides=sum(not steps[r["step"]][1]["ok"] for r in attempt),
                firstReason=next(r["reason"] for r in hits if r["first"]),
                reasons=dict(Counter(r["reason"] for r in hits)), soldUid=sold, cleanupLostUid=auto,
                sameRoundUidSale=first["rnd"] in sold, initialRoom=previous["room"],
                afterFirst=has_uid(after), atEnd=has_uid(first_end), nextRoom=later["room"] if later else None,
                r14=None if not last else dict(uid=has_uid(last), name=count_core(last)>0,
                    fielded=any(ids.get(i)==key and z==1 for u,i,z in last["cards"]),
                    cores=row["core"], full=last["room"]==0))


def summarize_arm(rows):
    observed = [r["r14"] for r in rows if r["r14"]]
    next_round = [r for r in rows if r["first"]["rnd"]<14 and r["nextRoom"] is not None]
    return dict(games=len(rows), totals={k:sum(r["outcome"][k] for r in rows) for k in ("win","hid","hcl")},
                blocked=sum(r["blocked"] for r in rows), changedGames=sum(r["blocked"]>0 for r in rows),
                failedOverrides=sum(r["failedOverrides"] for r in rows), failures=sum(len(r["failures"]) for r in rows),
                sameRoundUidSale=sum(r["sameRoundUidSale"] for r in rows), cleanupLostUid=sum(bool(r["cleanupLostUid"]) for r in rows),
                atEnd=sum(r["atEnd"] for r in rows), nextObserved=len(next_round),
                nextFull=sum(r["nextRoom"]==0 for r in next_round), r14Observed=len(observed),
                heldUid=sum(x["uid"] for x in observed), heldName=sum(x["name"] for x in observed),
                fielded=sum(x["fielded"] for x in observed), twoCore=sum(len(x["cores"])>=2 for x in observed),
                blockedPendingEnd=sum(r["blockedPendingEnd"] for r in rows),
                overflowSwitch=sum(r["overflowSwitch"] for r in rows),
                lateSale=sum(r["lateSale"] for r in rows),
                firstReasons=dict(Counter(r["firstReason"] for r in rows)))


def compare_control(old_folder, new_run, seed, np):
    """All four seats, raw greedy scores and actions. Ignore only solver time."""
    old_rows, _ = team(read(old_folder/"games.json")["games"], seed)
    new_rows, _ = team(new_run.games, seed)
    for prev, now in zip(old_rows, new_rows):
        audit.match(branch.outcome(prev["real"]), branch.outcome(now["real"]), "Changed historical outcome")
        for key, typ, begin, length, data in (("a.i16","<i2","start","n",new_run.a),
                ("round.i16","<i2","start","n",new_run.round),
                ("lg.f32","<f4","kstart","k",new_run.lg),
                ("kc.i32","<i4","start","n",np.diff(new_run.koff).astype("<i4"))):
            old = np.memmap(old_folder/key, typ, mode="r")
            require(old[prev[begin]:prev[begin]+prev[length]].tobytes() ==
                    data[now[begin]:now[begin]+now[length]].tobytes(), "Changed archive "+key)


def one(source, selection, root, plan, group, engine, original, np):
    seed = group["seed"]
    data = {}
    for arm in trial.ARMS:
        folder = root/str(seed)/arm
        audit.match(read(folder/"plan.json"), trial.invocation(engine, source, folder, plan, group, arm),
                    "Changed run configuration")
        audit.check_log(folder, 1)
        events = verify_events(folder, plan, arm, seed, np)
        run, line, first = events[:3]
        j = first["step"]
        require(original["plan"] == dict(step=j, round=first["rnd"], count=line[j]["count"],
                expected=first["expected"], alternative=first["alternative"])
                and plan["names"][first["id"]-1] == original["state"]["core"], "Changed first choice")
        if arm == "observe":
            base_run, base_line, focus = run, line, first
            compare_control(source / f"block{group['block']}" / "base-run", run, seed, np)
        else:
            require(focus == first and base_line[:j] == line[:j]
                    and line[j] == dict(base_line[j], action=line[j]["action"]), "Prefix drift")
            audit.check_peers(base_run, run, team(base_run.games, seed)[0], team(run.games, seed)[0], first["rnd"])
            if arm == "once":
                old = selection.parent / "nonSale" / str(seed) / f"base-at-{j}"
                compare_control(old, run, seed, np)
                require(read(old/"outcome.json")["original"]==dict(kind="sell",uid=first["uid"]),
                        "Original copy changed")
        data[arm] = metrics(folder, plan, seed, events)
        audit.match(data[arm]["context"], data["observe"]["context"], "Choice context drift")
        if arm == "pivot" and data[arm]["blocked"]==0:
            require(line == base_line and data[arm]["outcome"]==data["observe"]["outcome"], "Unexplained pivot")
    return dict(seed=seed, cohort=group["cohort"], arms=data)


def verify(source, selection, root, output, pin):
    import numpy as np
    require(not output.exists() and digest(root/"frozen.json")==pin, "Unpinned or repeated report")
    engine = trial.build(verify=True)
    plan = read(root/"frozen.json")
    audit.match(plan, trial.freeze(source, selection, engine), "Changed trial plan")
    original = {r["seed"]:r for r in read(selection)["selected"] if r["tag"]=="nonSale"}
    rows = []
    for group in plan["groups"]:
        rows.append(one(source, selection, root, plan, group, engine, original[group["seed"]], np))
        if len(rows)%10==0:
            print("Verified",len(rows),flush=True)
    totals = {tag:summarize_arm([r["arms"][tag] for r in rows]) for tag in trial.ARMS}
    save(output, dict(plan=pin, totals=totals, rows=rows, trainingOnly=True, onPolicy=False, offline=True,
                      verifiedLive=False, deviceInputs=0, deployed=False))
    for arm, result in totals.items():
        print(arm, result)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for arg in ("source","selection","root","output"):
        cli.add_argument(arg, type=Path)
    cli.add_argument("--pin",required=True)
    args = cli.parse_args()
    verify(args.source.resolve(), args.selection.resolve(), args.root.resolve(), args.output.resolve(), args.pin)
