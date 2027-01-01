"""Precommit and run fresh four-seat matches with a frozen preference head.

Independent comparison against full AlphaArk, the equal-observation teacher,
and the previous student. Each common seed supplies one team result per arm.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_rollout as ref
from alpha040_branch import save
from alpha040_lineups import ENGINE, digest, read, require
from alpha040_pair import export
from ark_pair_audit import BASE_MODEL, split_plan
from ark_policy_fit import dataset

ARMS = ("full", "base", "previous", "candidate")
SIZE = 48


def schedule(cfg, start, previous):
    """Use the reserved unseen block only. Never top up after observing outcomes."""
    size = SIZE*len(ref.COHORTS)
    require(type(start) is int and 0 <= start <= 2**32-size and
            any(lo == start and count >= size for lo,count in cfg["reserved"]),
            "Expected a separately reserved benchmark range")
    seen = set(range(cfg["start"],cfg["start"]+cfg["blocks"]*cfg["size"]))
    for group in [*previous["train"], previous["test"]]:
        seen.update(group["seeds"])
    for lo, count in cfg["reserved"]:
        if lo != start:
            require(lo+count <= start or lo >= start+size, "Overlapping reserved ranges")
    require(seen.isdisjoint(range(start,start+size)), "Benchmark overlaps model development")
    return [dict(cohort=name, start=start+i*SIZE, games=SIZE) for i,name in enumerate(ref.COHORTS)]


def freeze(root, pilot, previous, output, start, first, pin):
    cfg, legacy = split_plan(root/"config.json",first,pin)
    require(not legacy and cfg["rosters"] == ref.COHORTS, "Expected the balanced curriculum")
    current, prior = read(pilot/"training.json"), read(previous/"report.json")
    blocks = schedule(cfg,start,prior)
    teacher = ref.read_verified(ref.WEIGHTS)
    spec = ref.read_verified(Path(str(ref.WEIGHTS)+".json"))
    full = ref.EXPECTED[ref.WEIGHTS.name]
    require(current["teacher"] == prior["teacher"] == full and current["base"] == BASE_MODEL
            and current["method"] == "anchored-return-pairs-v1" and current["deployed"] is False
            and current["onPolicy"] is False and current["deviceInputs"] == 0
            and current["config"] == digest(root/"config.json") and
            current["code"] == digest(Path(__file__).with_name("ark_pair_train.py")),
            "Unexpected training plan or teacher")
    rows, sources = dataset(root,"train",True)
    require(sources == current["sources"] and sorted({r["seed"] for r in rows}) == current["seeds"],
            "Changed training split")
    require(digest(previous/"bonus-student.f32") == prior["student"]
            and digest(pilot/"candidate") == current["candidate"], "Unexpected inputs")
    output.mkdir(parents=True,exist_ok=False)
    models = {}
    for arm, raw in [("full",teacher),("base",teacher),("previous",(previous/"bonus-student.f32").read_bytes())]:
        if arm == "full":
            models[arm] = full
        else:
            models[arm] = export(teacher,raw,spec,output/arm)
    # The train command exports the masked head. Compare all non-head
    # tensors to the matching masked control before trusting the new file.
    models["candidate"] = export((output/"base").read_bytes(),(pilot/"candidate").read_bytes(),
                                 spec,output/"candidate")
    require(models["base"] == BASE_MODEL and models["candidate"] == current["candidate"]
            and len(set(models.values())) == len(ARMS), "Identical or unverified policies")
    record = dict(offline=True, deviceInputs=0, verifiedLive=False, deployed=False, greedy=True,
                  primary="hcl", reference="full", learner="band_bonus", models=models, blocks=blocks,
                  engine=digest(ENGINE), rosters=ref.COHORTS, training=digest(pilot/"training.json"),
                  prior=digest(previous/"report.json"), config=digest(root/"config.json"),
                  runner=digest(Path(__file__)), options=digest(Path(ref.__file__).with_suffix(".json")))
    save(output/"frozen.json",record)
    print("Frozen plan",digest(output/"frozen.json"),flush=True)
    return record


def play(output, frozen, jobs):
    require(1 <= jobs <= 4, "Expected 1 to 4 engine processes")
    def one(task):
        b, arm = task
        model = ref.WEIGHTS if arm == "full" else output/arm
        require(digest(model) == frozen["models"][arm] and digest(ENGINE) == frozen["engine"]
                and digest(Path(str(model)+".json")) == ref.EXPECTED[ref.WEIGHTS.name+".json"],
                "Model or engine drift")
        ref.collect(output/b["cohort"]/arm, b["games"], b["start"], bonus_net=model,
                    greedy=True,cohort=b["cohort"])
        print("Completed",b["cohort"],arm,b["games"],flush=True)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(one, [(b,a) for b in frozen["blocks"] for a in ARMS]))


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for param in ("root","pilot","previous","output"):
        cli.add_argument(param, type=Path)
    cli.add_argument("--first", type=int, required=True)
    cli.add_argument("--start", type=int, required=True)
    cli.add_argument("--config-sha256")
    cli.add_argument("--jobs", type=int, choices=range(1,5), default=3)
    args = cli.parse_args()
    out = args.output.resolve()
    plan = freeze(args.root.resolve(),args.pilot.resolve(),args.previous.resolve(),out,
                  args.start,args.first,args.config_sha256)
    play(out,plan,args.jobs)
