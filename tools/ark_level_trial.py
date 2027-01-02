"""Pre-register unseen development games for frozen upgrade and merge order. No device operations."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_level_experiment as experiment
import ark_course_trial as prior
import ark_move_policy as move
from ark_course_trial import MATCH, history, FLAGS, digest, seal, require, read
from ark_level_experiment import audit, policy, point

FIRST,SIZE = 156920000,500
ROOT = "assessment156"
MODEL = "2ad64b914b3d4c53e69863701ac0e554d54ce514b79c708005997401551e472a"
TRAIN = "912c38ec16250141634046324b05d20cc05ca01f7747c7588fd8193ef11043f6"


def schedule(inventory):
    prior.schedule(inventory,history.growth.RANGES.values())
    blocked = [*inventory["blockedStartCount"],*history.growth.RANGES.values(),(prior.FIRST,prior.SIZE)]
    require(SIZE%5==0 and all(a+n<=FIRST or FIRST+SIZE<=a for a,n in blocked),"Overlapping opening")
    return [dict(seed=FIRST+i,cohort=move.GROUPS[i%5],block=i%5) for i in range(SIZE)]


def policy_for(base):
    model = read(base/"assessment155/model/model.json",MODEL)
    require(model["archive"]==TRAIN and model["source"]==digest(Path(policy.__file__))
            and model["runner"]==digest(Path(experiment.__file__)) and model["full"]["held"] is None
            and model["full"]["full"]["count"]==476,"Unbound policy")
    return model["full"]


def registration(base):
    previous = base/"assessment142"
    engine,template = history.source(base/"assessment134",previous,"development")
    teams = schedule(read(previous/"ranges/initial.json",history.INVENTORY))
    require(template["teacher"]=="unmasked-0.4.0" and template["intervention"]=="observe"
            and template["primary"]=="hcl","Wrong baseline")
    policy_for(base)
    actors = dict(control=engine,branch=audit.collect.engine.build(verify=True))
    scripts = [Path(__file__)]+[Path(m.__file__) for m in (history,point,experiment,policy,move,audit,
               audit.collect,audit.guard.audit,prior,sys.modules["desktop_joint"],
               sys.modules["desktop_clock"])]
    plan = dict(template,groups=teams,ranges={"development":[FIRST,SIZE]},runner=digest(Path(__file__)),
                predecessor=history.PINS["development"],scripts={p.name:digest(p) for p in scripts},
                actors={k:digest(p) for k,p in actors.items()},model=MODEL,training=TRAIN,
                arms=list(experiment.ARMS),primaryScenario="adb",selection="first unaffordable level 4 + merge pair",
                criteria="more hidden wins than full original and either constant, no loss of main, entry or last core, no fallback",
                fallback="keep all outcomes, reject promotion, no resampling",inventory=history.INVENTORY)
    plan.update(FLAGS)
    return plan,actors


def collect(base, mode, jobs):
    plan, actors = registration(base)
    root = base/ROOT/"control"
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
