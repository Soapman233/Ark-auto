"""Freeze first choices before launching the union of selected four-seat replays."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_course_trial as trial
from ark_course_trial import MATCH, course, digest, history, read, require, seal, second

PLAN = "8c32830b05482743384bc6097a1690984f7ee799887ff0eb02e2c53800fc8d35"
SIDES = ("original", "changed", "refresh")


def forecast(folder, group, models):
    q = second.offer.first(folder)
    if q is None:
        return dict(**group, status="absent")
    inputs = course.equal.inputs(folder, q)
    if inputs is None:
        return dict(**group, status="overflow")
    answers = trial.recommend(q, inputs, models)
    selected = any(any(r["picks"].values()) for r in answers.values())
    return dict(**group, status="replay" if selected else "retain", offer=q, x=inputs, answers=answers)


def prepare(base, mode):
    root = base/"assessment150"
    plan, actors = trial.registration(base)
    MATCH(read(root/"control/frozen.json", PLAN), plan, "Unregistered control")
    models = trial.policies(base)
    tasks = []
    for group in plan["groups"]:
        folder = root/"control"/str(group["seed"])
        MATCH(second.guard.read(folder/"plan.json"), history.invocation(actors["control"], folder, plan, group),
              "Unexpected original engine")
        tasks.append(forecast(folder, group, models))
    prediction = dict(**trial.FLAGS, plan=PLAN, runner=digest(Path(__file__)), tasks=tasks,
                      supplemental="same decisions subject to a two-buy reserve on the common clock")
    path = root/"forecasts.json"
    pin = seal(path, prediction, mode == "launch")
    return root, plan, actors, tasks, pin


def point(task):
    return dict(seed=task["seed"], cohort=task["cohort"], block=task["block"], **task["offer"])


def spec(root, plan, actors, q, side, step=None):
    require(side in SIDES and (side == "refresh") == (step is not None), "Wrong intervention")
    folder = root/side/str(q["seed"])
    src = root/"control"/str(q["seed"])
    actor = "refresh" if step else "buy"
    result = second.guard.pairs.spec_for(src, folder, second.first.collect.label(q), actors[actor],
                                         plan["actors"][actor])
    cfg = result["settings"]
    require(cfg.pop("ARK_SCOUT") == "observe" and
            [k for k in cfg if k.startswith("ARK_")] == ["ARK_OFFLINE_BRANCH"], "Unexpected control")
    if side == "original":
        cfg["ARK_OFFLINE_BRANCH"] = "{}"
    card = q["original" if side == "original" else "changed"]
    cfg["ARK_GUARD_FIELD"] = json.dumps(dict(seed=q["seed"], step=q["step"], round=10, code=card["code"],
                    slot=card["slot"], tier=card["tier"], families=second.first.collect.families(), deploy=False))
    if step:
        rule = {k: step[k] for k in ("expected", "count", "code", "slot")}
        cfg["ARK_SECOND"] = json.dumps(dict(rule, action=side, alternative=step["choices"][side]))
    return result


def follow(folder, q):
    p = second.decision(q, second.offer._inputs(folder, q["step"]+1))
    if p is None:
        return dict(step=None, refresh=False)
    obs = course.second.observe(folder, dict(first=q, second=p))
    return dict(step=p, refresh=course.refresh_after_purchase(obs),
                veto={k: obs[k] for k in ("overflow", "unsettled", "core", "merge")})


def run(base, mode, jobs, wait):
    completion = base/"assessment150/control/complete.json"
    deadline = monotonic()+1200
    while wait and not completion.is_file() and monotonic() < deadline:
        sleep(3)
    require(completion.is_file(), "Wait for all controls")
    root, plan, actors, forecasts, pin = prepare(base, mode)
    tasks = [point(t) for t in forecasts if t["status"] == "replay"]
    print("forecasts", pin, "selected", len(tasks), flush=True)
    start = monotonic()

    def one(q):
        seed = q["seed"]
        out = dict(seed=seed, fallback=[])
        step = None
        for side in SIDES:
            if side == "refresh":
                info = follow(root/"changed"/str(seed), q)
                path = root/"changed"/str(seed)/"second.json"
                seal(path, info, mode != "verify" and not path.exists())
                out["decision"] = info
                if not info["refresh"]:
                    break
                step = info["step"]
            folder = root/side/str(seed)
            recipe = spec(root, plan, actors, q, side, step)
            if mode == "launch" or (mode == "resume" and not folder.exists()):
                second.guard.collect.run(folder, recipe)
            MATCH(second.guard.read(folder/"plan.json"), recipe, "Unbound launch")
            if step:
                n = second.check(folder, dict(first=q, second=step), side)
            else:
                mark = None if side == "original" else second.first.collect.label(q)
                n = second.first.collect.check_launch(folder, mark)
            if n:
                out["fallback"].append(side)
        return out

    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i, row in enumerate(pool.map(one, tasks), 1):
            rows.append(row)
            if i % 10 == 0 or i == len(tasks):
                print(i, round(monotonic()-start, 1), "seconds", flush=True)
    done = root/"complete.json"
    print(seal(done, dict(forecasts=pin, rows=rows), mode != "verify" and not done.exists()))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path)
    cli.add_argument("mode", choices=("launch", "resume", "verify"))
    cli.add_argument("--jobs", type=int, choices=range(1, 13), default=6)
    cli.add_argument("--wait-control", action="store_true")
    args = cli.parse_args()
    run(args.base.resolve(), args.mode, args.jobs, args.wait_control)
