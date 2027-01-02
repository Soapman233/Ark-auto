"""Rebuild the exact sold UID, follow-up actions and four-seat outcomes for the sale trial."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_sale_collect as collect
import ark_equal_audit as replay
from ark_sale_collect import ARMS, FLAGS, digest, guard, point, require, read, seal, stock

PIN = "de89775c04ff817fd962c13b7b60bf29ae3d63be53efacbd9f26bb2429bf4ab7"
MATCH = guard.audit.match


def bind(q, before, inputs):
    """Receipt order is temp/hand/board. Token order is board/hand/overflow.
    Within each zone both traverse the same slots, including duplicate cards.
    """
    ti, _, _, ptr = inputs[:4]
    units = [(i,t[1],t[11]) for i,t in enumerate(ti) if t[0] == 1]
    cards = sorted(before["cards"],key=lambda v:v[2])
    require([(c,z) for _,c,z in units] == [(c,z) for _,c,z in cards]
            and len(set(u for u,_,_ in cards)) == len(cards) and not before["overflow"]
            and not before["offers"] and before["gold"] == q["x"][2] and before["room"] == q["x"][3],
            "Unbound pre-sale roster")
    uid = {i:u for (i,_,_), (u,_,_) in zip(units,cards,strict=True)}
    choices = {k:uid[ptr[q[k]["index"]][0]] for k in ("original","other")}
    require(choices["original"] != choices["other"] and
            all(type(u) is int and u > 0 for u in choices.values()), "Ambiguous sale identity")
    return choices


def follow(q, target, ops, finish, families):
    """Only explicit, successful sales count. Report final holdings separately."""
    start, rnd = q["step"], q["round"]
    family = families[q["original"]["code"]]
    sale = None
    count = awards = extra = 0
    for step,(a,b) in ops.items():
        if step < start or a["round"] != rnd:
            continue
        act = json.loads(a["act"])
        if step > start:
            extra += int(act["kind"] != "end")
            awards += int(act["kind"] == "offer")
        if act["kind"] != "sell" or not b["ok"]:
            continue
        u = act["uid"]
        code, = [v[1] for v in a["cards"] if v[0] == u]
        require(not any(v[0] == u for v in b["cards"]) and b["sold"] == a["sold"]+1, "Unverified removal")
        if code in families and sum(v[1] in families[code] for v in a["cards"]) == 1:
            count += 1
        if u == target:
            require(sale is None and code == q["original"]["code"], "Reused sale UID")
            sale = step
    held = finish[rnd]["end"]["cards"]
    later = []
    for step,(a,b) in ops.items():
        if (a["round"] <= rnd or not b["ok"]
                or json.loads(a["act"]) != dict(kind="sell",uid=target)):
            continue
        require(any(u == target and c in family for u,c,_ in a["cards"])
                and not any(u == target for u,_,_ in b["cards"]) and b["sold"] == a["sold"]+1,
                "Unverified later sale")
        later.append(dict(round=a["round"],step=step))
    require(len(later)+int(sale is not None) <= 1, "Repeated UID")
    last = finish[max(finish)]["end"]["cards"]
    a, b = ops[start]
    return dict(net=b["gold"]-a["gold"], room=b["room"]-a["room"], newOffers=b["offers"]-a["offers"],
                newCards=len({v[0] for v in b["cards"]}-{v[0] for v in a["cards"]}),
                last=count, soldStep=sale, laterSale=later, extra=extra, offers=awards,
                finalUid=any(u == target for u,c,z in last), finalFamily=any(c in family for u,c,z in last),
                uidHeld=any(u == target for u,c,z in held), familyHeld=any(c in family for u,c,z in held),
                fielded=any(c in family and z == 1 for u,c,z in held))


def check(base, root, actor, plan, q):
    import numpy as np
    seed, rnd, step = q["seed"], q["round"], q["step"]
    home = base/"assessment142/train"/str(seed)
    result = dict(seed=seed, cohort=q["cohort"], fallback=[])
    families = replay.shield.families()
    for arm in ARMS:
        dst = root/arm/str(seed)
        launch = collect.spec(home,dst,q,arm,actor,plan["actor"])
        MATCH(guard.read(dst/"plan.json"),launch,"Unregistered arm")
        action, ops, finish = collect.applied(dst,q,arm)
        inputs = point._inputs(dst,step)
        current = point.select(step,inputs,stock.families())
        MATCH(current,{k:v for k,v in q.items() if k not in ("seed","cohort","block")},"Changed policy point")
        ids = bind(q,ops[step][0],inputs)
        if arm == "original":
            original = action
        expected = dict(kind="end") if arm == "end" else dict(kind="sell",uid=ids[arm])
        MATCH(action,expected,"Wrong concrete UID")
        if stock.check_launch(dst,collect.label(q,original,action,arm)):
            result["fallback"].append(arm)
        run, sections = guard.audit.trajectory(dst,[seed],launch["settings"]["ECON_COOP_BANDS"].split(","),np,
                                                plan=collect.mark(q,arm))
        game, trace = sections[seed]
        require(game["start"] == 0 and game["real"]["coop"]["seat"] == 0 and
                list(finish) == list(range(1,len(game["real"]["lp"])+1)), "Wrong seat or round count")
        replay.settlement(dst,run.games)
        team, score = guard.point.controls.branch.team(run.games,seed)
        require(team[0]["band"] == "band_bonus", "Different tested seat")
        snapshot = {k:v for k,v in ops[step][0].items() if k != "act"}
        if arm == "original":
            replay.scout.same_inputs(dst,home,control=True)
            baseline, history, first, owners = run, trace, snapshot, ids
        else:
            MATCH([snapshot,ids],[first,owners],"Changed sale situation")
            guard.audit.confirm_prefix(history,trace,collect.mark(q,arm))
            guard.audit.check_peers(baseline,run,baseline.games,run.games,rnd)
        # This engine logs no time. Pass the recorded action keys to the
        # inventory checker, discard its timing fields and never report a latency.
        rounds = replay.formation.verify(dst,q,run,ops,finish,dict.fromkeys(ops,0),[],families)
        info = follow(q,ids["original"],ops,finish,families)
        result[arm] = dict(**score, **info, action=action, ids=ids, cores14=rounds["14"].get("cores",0),
                           log=digest(dst/"engine.log"), boards=digest(dst/"boards.jsonl"),
                           games=digest(dst/"games.json"))
    return result


def verify(base, save, jobs):
    root = base/"assessment152/sales"
    plan, actor = collect.register(base)
    MATCH(read(root/"frozen.json",PIN),plan,"Changed training schedule")
    complete = guard.read(root/"complete.json")
    tasks = plan["tasks"]
    for arm in ARMS:
        require({f.name for f in (root/arm).iterdir() if f.is_dir()} == {str(q["seed"]) for q in tasks},
                "Missing or unexpected run")
    def one(q):
        try:
            return check(base,root,actor,plan,q)
        except Exception as e:
            raise ValueError(f"Invalid sale replay {q['seed']}") from e
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,tasks):
            rows.append(row)
            if len(rows)%10 == 0:
                print(len(rows),flush=True)
    MATCH(complete,dict(plan=PIN,rows=[dict(seed=r["seed"],fallback=r["fallback"]) for r in rows]),
          "Completion ledger mismatch")
    report = dict(**FLAGS, plan=PIN, runner=digest(Path(__file__)), rows=rows)
    print(seal(root/"verified.json",report,save))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path)
    cli.add_argument("--save", action="store_true")
    cli.add_argument("--jobs", type=int, choices=range(1,9), default=4)
    args = cli.parse_args()
    verify(args.base.resolve(),args.save,args.jobs)
