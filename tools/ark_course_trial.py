"""Pre-register unseen development games for frozen purchase policies. No device operations."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_course_groups as groups
import ark_growth_audit as history
import ark_second_collect as second
from ark_course_groups import ARMS, SCENARIOS, course, digest, read, require, seal

FIRST, SIZE = 150920000, 500
POOL = "b6909e70f0efe05d5c7de5b921a894c6fe0415e77a5d14ddff9d0378e51df457"
FLAGS = dict(offline=True, deployed=False, synthetic=True, development=True, independent=False,
             trainingOnly=False, deviceInputs=0, verifiedLive=False)
PRIMARY = "adb"
MATCH = second.guard.audit.match


def schedule(prior, ranges):
    blocked = set()
    for a, n in prior["blockedStartCount"]:
        require(type(a) is int and type(n) is int and n > 0, "Malformed historical reservation")
        blocked.update(range(a, a+n))
    require(len(blocked) == prior["blockedUnique"], "Broken inventory")
    for a, n in ranges:
        require(not blocked.intersection(range(a, a+n)), "Overlapping reservation")
        blocked.update(range(a, a+n))
    require(SIZE % len(groups.GROUPS) == 0 and not blocked.intersection(range(FIRST, FIRST+SIZE)),
            "Reused or unbalanced openings")
    return [dict(seed=FIRST+i, cohort=groups.GROUPS[i%5], block=i%5) for i in range(SIZE)]


def policies(base):
    old = read(base/"assessment148/course/models.json", groups.MODEL)
    new = read(base/"assessment149/groups/pooled.json", POOL)
    require(new["model"] == groups.MODEL and new["runner"] == digest(Path(groups.__file__))
            and old["version"] == "ark-course-1" and new["full"]["held"] is old["full"]["held"] is None
            and all(digest(Path(__file__).with_name(f)) == v for f, v in old["sources"].items()),
            "Unexpected policy or source")
    return old["full"], new["full"]


def registration(base):
    previous = base/"assessment142"
    engine, template = history.source(base/"assessment134", previous, "development")
    inventory = read(previous/"ranges/initial.json", history.INVENTORY)
    teams = schedule(inventory, history.growth.RANGES.values())
    require(len(teams) == SIZE and template["teacher"] == "unmasked-0.4.0" and
            template["intervention"] == "observe" and template["primary"] == "hcl", "Wrong baseline")
    policies(base)
    actors = dict(control=engine, buy=second.guard.engine.build(verify=True), refresh=second.engine.build(verify=True))
    pins = {k: digest(p) for k, p in actors.items()}
    scripts = [Path(__file__)] + [Path(m.__file__) for m in (history, second, second.first.collect, second.offer,
               second.guard.pairs, second.guard.audit, groups, course, course.risk)]
    plan = dict(template, groups=teams, round=10, ranges={"development": [FIRST, SIZE]},
                runner=digest(Path(__file__)), predecessor=history.PINS["development"],
                scripts={p.name: digest(p) for p in scripts}, actors=pins, **{"course": groups.MODEL, "pool": POOL},
                arms=list(ARMS), scenarios=list(SCENARIOS), primaryScenario=PRIMARY, candidate="pooled",
                selection="first equal-price offer, conditional single refresh, unchanged greedy continuation",
                safety="reserve a full two-step prefix with one Ready, no last slot, no sale, veto uncertain identity",
                criteria="more hidden wins than original and bond, no main/entry loss, no extra last-core sales or fallback",
                fallback="keep outcomes, reject promotion, no resampling", inventory=history.INVENTORY)
    plan.update(FLAGS)
    return plan, actors


def recommend(q, x, models):
    """Only currently observed first-step fields cross the predictor boundary."""
    point = {k: v for k, v in q.items() if k not in ("seed", "cohort", "block")}
    prior = course.predict(models[0], point, x)
    return groups.choose(models[1], point, x, prior)


def collect(base, mode, jobs):
    plan, actors = registration(base)
    root = base/"assessment150/control"
    if mode == "launch":
        root.mkdir(exist_ok=False, parents=True)
    pin = seal(root/"frozen.json", plan, mode == "launch")
    print("plan", pin, flush=True)
    start = monotonic()

    def one(group):
        return history.growth.play(actors["control"], root/str(group["seed"]), plan, group, mode)

    bad = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i, result in enumerate(pool.map(one, plan["groups"]), 1):
            if result is not None:
                bad.append(result)
            if i % 25 == 0:
                print(i, round(monotonic()-start, 1), "seconds", len(bad), "fallbacks", flush=True)
    done = root/"complete.json"
    seal(done, dict(plan=pin, executions=SIZE, fallbacks=bad), mode != "verify" and not done.exists())


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path)
    cli.add_argument("mode", choices=("launch", "resume", "verify"))
    cli.add_argument("--jobs", type=int, choices=range(1, 13), default=6)
    args = cli.parse_args()
    collect(args.base.resolve(), args.mode, args.jobs)
