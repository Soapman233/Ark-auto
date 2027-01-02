"""Freeze one ordinary court sale per training opening and replay three full outcomes."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_sale_build as engine
import ark_sale_point as point
import ark_equal_collect as stock
from ark_equal_collect import digest, guard, require, read, seal, FLAGS
from ark_hold_audit import receipts

ARMS = ("original", "other", "end")


def register(base):
    batch = base/"assessment142"
    exe, plan = stock.audit.source(base/"assessment134", batch, "train")
    train = read(batch/"train/verified.json", stock.TRAIN)
    require(train["split"] == "train" and train["plan"] == stock.audit.PINS["train"]
            and not train["quarantined"] and len(plan["groups"]) == 1200, "Wrong training block")
    actor = engine.build(verify=True)
    families = stock.families()
    tasks = []
    for g, row in zip(plan["groups"], train["rows"], strict=True):
        home = batch/"train"/str(g["seed"])
        require(all(row[k] == v for k,v in g.items()) and not row["fallback"], "Changed control")
        guard.audit.match(guard.read(home/"plan.json"),stock.audit.invocation(exe,home,plan,g),"Wrong launch")
        q = point.first(home, families)
        if q:
            tasks.append(dict(**g, **q))
    require(len(tasks) == len({q["seed"] for q in tasks}) == 155, "Training cohort drift")
    return dict(**FLAGS, training=stock.TRAIN, control=plan["engine"], actor=digest(actor),
                scripts={f.name:digest(f) for f in (Path(__file__),Path(point.__file__),
                         Path(engine.__file__),Path(stock.__file__),Path(guard.pairs.__file__))},
                arms=list(ARMS), tasks=tasks, openings=1200, features=list(point.FEATURES),
                choice="first last-copy sale with a same-zone same-price unequipped ordinary non-core option",
                fallback="report all, quarantine entire opening for training", absent="keep original"), actor


def mark(q, arm):
    require(arm in ARMS, "Unknown choice")
    if arm != "original":
        alternative = q["end"] if arm == "end" else q["other"]["index"]
        return dict(step=q["step"], round=q["round"], count=q["count"],
                    expected=q["expected"], alternative=alternative)


def spec(home, folder, q, arm, actor, sha):
    change = mark(q,arm)
    launch = guard.pairs.spec_for(home,folder,dict(seed=q["seed"],plan=change),actor,sha)
    cfg = launch["settings"]
    require(cfg.pop("ARK_SCOUT") == "labels" and launch["args"][2:5] == ["policy","1",str(q["seed"])]
            and [k for k in cfg if k.startswith("ARK_")] == ["ARK_OFFLINE_BRANCH"], "Unexpected intervention")
    if change is None:
        cfg["ARK_OFFLINE_BRANCH"] = "{}"
    return launch


def applied(folder, q, arm):
    holds, ops, finish = receipts(folder,q["seed"])
    a, b = ops[q["step"]]
    require(not holds and a["round"] == q["round"] and b["ok"] is True, "Unapplied action")
    action = json.loads(a["act"])
    if arm == "end":
        require(action == dict(kind="end") and all(a[k] == b[k] for k in ("gold","sold","room","cards")),
                "Unexpected End")
    else:
        card = q[arm]
        require(action.get("kind") == "sell" and type(action.get("uid")) is int and action["uid"] > 0
                and [action["uid"],card["code"],card["zone"]] in a["cards"]
                and not any(c[0] == action["uid"] for c in b["cards"])
                and b["sold"] == a["sold"]+1, "Unbound sale")
    return action, ops, finish


def label(q, original, action, arm):
    if arm == "original":
        return None
    return dict(seed=q["seed"],plan=mark(q,arm),actions=[2,0 if arm == "end" else 2],
                original=original,changed=action)


def run(base, mode, jobs):
    root = base/"assessment152/sales"
    plan, actor = register(base)
    if mode == "launch":
        root.mkdir(parents=True,exist_ok=False)
    pin = seal(root/"frozen.json",plan,mode == "launch")
    print("plan",pin,len(plan["tasks"]),flush=True)

    def one(q):
        seed = str(q["seed"])
        home = base/"assessment142/train"/seed
        fallback = []
        for arm in ARMS:
            dst = root/arm/seed
            launch = spec(home,dst,q,arm,actor,plan["actor"])
            if mode == "launch" or mode == "resume" and not dst.exists():
                guard.collect.run(dst, launch)
            guard.audit.match(guard.read(dst/"plan.json"),launch,"Changed simulation")
            action, _, _ = applied(dst,q,arm)
            if arm == "original":
                original = action
            if stock.check_launch(dst,label(q,original,action,arm)):
                fallback.append(arm)
        return dict(seed=q["seed"],fallback=fallback)

    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,plan["tasks"]):
            rows.append(row)
            if len(rows)%10 == 0:
                print(len(rows),flush=True)
    done = root/"complete.json"
    print(seal(done,dict(plan=pin,rows=rows),mode != "verify" and not done.exists()))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path)
    cli.add_argument("mode", choices=("launch","resume","verify"))
    cli.add_argument("--jobs", type=int, choices=range(1,9),default=5)
    args = cli.parse_args()
    run(args.base.resolve(),args.mode,args.jobs)
