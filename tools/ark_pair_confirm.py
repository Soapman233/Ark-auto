"""Independent confirmation trial for the fixed low-gold head, five teammate groups.

Pin the challenger selected in development and declare the complete schedule
before any result is read. No policy or threshold is trained here.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_rollout as ref
from alpha040_lineups import ENGINE, CONFIG, digest, read, require
from alpha040_branch import save
from ark_pair_match import SIZE
from ark_pair_score import schedule as check_development

DEV = "3b2363c6cd53b9c2ca26b0647e58f3e7869ba2ea5fbb6dfc637d6a8bf33c6624"
STUDENT = "0ce58f7a5430cc089bcfe3b4beabda4017587523f91899c9c560c90780f52f18"
ARMS = ("full","candidate")
CRITERIA = dict(primary="hcl", confidence=.95, requirePositiveLower=True, pairedExactBelow=.05,
                requireMainNonRegression=True, noEarlyStop=True)


def schedule(first, excluded):
    groups = list(ref.COHORTS)*2
    require(len(groups)==10 and type(first) is int and 0 <= first <= 2**32-len(groups)*SIZE,
            "Expected ten fresh blocks")
    require(all(last < first or last >= first+len(groups)*SIZE for last in excluded),
            "Reused training, selection or comparison seeds")
    return [dict(id=f"block{i}",cohort=name,start=first+i*SIZE,games=SIZE) for i,name in enumerate(groups)]


def inputs():
    return dict(engine=digest(ENGINE),options=digest(CONFIG),runner=digest(Path(__file__)),
                rollout=digest(Path(ref.__file__)),files={key:digest(ref.ROOT/".runtime"/file)
                for key,file in read(CONFIG)["files"].items() if key!="SH_DATA_DIR"})


def freeze(data, pilot, output, first):
    old = data/"matches"
    require(digest(old/"frozen.json")==DEV, "Unrecognized development run")
    record = read(old/"frozen.json")
    groups = check_development(record)
    require(record["models"]["previous"] == digest(old/"previous") == STUDENT
            and record["prior"] == digest(pilot/"report.json")
            and record["config"] == digest(data/"cohort/config.json")
            and record["engine"] == digest(ENGINE) and record["options"] == digest(CONFIG),
            "Previous models or engine changed")
    prior = read(pilot/"report.json")
    cfg = read(data/"cohort/config.json")
    excluded = set(range(cfg["start"],cfg["start"]+cfg["size"]*cfg["blocks"]))
    for block in groups:
        excluded.update(range(block["start"],block["start"]+block["games"]))
    for batch in [*prior["train"],prior["test"]]:
        excluded.update(batch["seeds"])
    for lo,n in cfg["reserved"]:
        excluded.update(range(lo,lo+n))
    fresh = schedule(first,excluded)
    full = record["models"]["full"]
    require(full==prior["teacher"]==digest(ref.WEIGHTS), "Teacher changed")
    spec = ref.read_verified(Path(str(ref.WEIGHTS)+".json"))
    require(Path(str(old/"previous")+".json").read_bytes()==spec,"Layout changed")
    output.mkdir(parents=True,exist_ok=False)
    (output/"candidate").write_bytes((old/"previous").read_bytes())
    (output/"candidate.json").write_bytes(spec)
    plan = dict(version=1, offline=True, deviceInputs=0, deployed=False, verifiedLive=False,
                learner="band_bonus", reference="full", selection=DEV, primary="hcl",
                **inputs(), greedy=True, models=dict(full=full,candidate=STUDENT),
                rosters=ref.COHORTS, blocks=fresh, rules=CRITERIA, dumpBoard=True)
    save(output/"frozen.json",plan)
    print("Frozen",digest(output/"frozen.json"),flush=True)
    return plan


def play(root, plan, jobs):
    begin=time.monotonic()
    def run(task):
        b,arm=task
        model=ref.WEIGHTS if arm=="full" else root/arm
        require(digest(model)==plan["models"][arm] and digest(ENGINE)==plan["engine"]
                and digest(Path(str(model)+".json"))==ref.EXPECTED[ref.WEIGHTS.name+".json"],
                "Seat configuration changed")
        dest=root/b["id"]/arm
        ref.collect(dest,b["games"],b["start"],bonus_net=model,greedy=True,cohort=b["cohort"],dump_board=True)
        require((dest/"boards.jsonl").stat().st_size>0, "Missing post-placement records")
        print("Collected",b["id"],arm,b["games"],round(time.monotonic()-begin,2),flush=True)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(run,[(b,arm) for b in plan["blocks"] for arm in ARMS]))


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    for k in ("development","pilot","output"):
        parser.add_argument(k,type=Path)
    parser.add_argument("--first",required=True,type=int)
    parser.add_argument("--jobs",type=int,default=3,choices=range(1,5))
    args=parser.parse_args()
    root=args.output.resolve()
    fixed=freeze(args.development.resolve(),args.pilot.resolve(),root,args.first)
    play(root,fixed,args.jobs)
