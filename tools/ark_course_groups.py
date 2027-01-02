"""Estimate a paired win change per visible bond category. Training only."""
from collections import Counter
from math import isfinite
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_course_experiment as course
from ark_course_experiment import GROUPS, INPUTS, FLAGS, digest, read, require, seal

MODEL = "67999a586d287bcf02060c70fa09e118453fe2195a48e5c3101439515d36c3c3"
TEAMS = "72f3dc7e748480ef18cc8f3db452da11d1cea8ac067cec0cc07409acbd496080"
RULE = dict(priorTies=16, minGames=30, minFlips=3, votes=.75, dropMain=.25, last=.10)
ARMS = ("original", "bond", "raw", "guarded", "pooled")
SCENARIOS = ("adb", "long", "pc", "weak", "late", "sale")


def bucket(x):
    require(type(x) is list and len(x) == len(INPUTS) and all(
        type(v) in (int, float) and isfinite(v) for v in x), "Invalid first observation")
    d = x[INPUTS.index("bondDelta")]
    return "more" if d > 0 else "less" if d < 0 else "same"


def fit(rows, excluded=()):
    wanted = set(GROUPS)-set(excluded)
    require(set(excluded) <= set(GROUPS) and len(wanted) >= 3, "Bad team exclusions")
    teams, seen = set(), set()
    stats = {k: Counter() for k in ("more", "less", "same")}
    for r in rows:
        seed, g = r["seed"], r["cohort"]
        require(type(seed) is int and seed not in seen and g in GROUPS, "Repeated opening or unknown team")
        seen.add(seed)
        if g not in wanted:
            continue
        teams.add(g)
        d = r["effects"]
        require(all(type(d[k]) is int and abs(d[k]) <= 1 for k in ("hidden", "main"))
                and type(d["last"]) is int and type(r["refresh"]) is bool, "Invalid outcomes")
        stats[bucket(r["x"])].update(n=1, gain=int(d["hidden"] == 1), loss=int(d["hidden"] == -1),
                                    main=d["main"], last=d["last"], refresh=int(r["refresh"]))
    require(teams == wanted, "Missing training team")
    return dict(excluded=sorted(excluded), stats={k: dict(v) for k, v in stats.items()})


def train(rows, held=None):
    require(held in GROUPS or held is None, "Unknown team")
    drop = [held] if held else []
    return dict(**FLAGS, held=held, rule=RULE.copy(), full=fit(rows, drop),
                votes={g: fit(rows, [*drop, g]) for g in GROUPS if g != held})


def value(stats):
    """Shrink net gains toward ties. Cost is applied separately at decision time."""
    n = stats.get("n", 0)
    require(type(n) is int and n >= 0, "Bad support")
    if n < RULE["minGames"]:
        return None
    require(all(type(stats[k]) is int for k in ("gain", "loss", "main", "last", "refresh"))
            and min(stats["gain"], stats["loss"], stats["refresh"]) >= 0
            and stats["gain"]+stats["loss"] <= n and stats["refresh"] <= n
            and abs(stats["main"]) <= n, "Malformed counts")
    if stats["gain"]+stats["loss"] < RULE["minFlips"]:
        return None
    score = stats["gain"]-stats["loss"]-RULE["dropMain"]*max(0, -stats["main"])-RULE["last"]*max(0, stats["last"])
    return score/(n + RULE["priorTies"])


def pooled(pool, x, gate):
    if gate["status"] != "eligible":
        return dict(change=False, reason="veto")
    group, held = bucket(x), pool["held"]
    drop = [held] if held else []
    require((held is None or held in GROUPS) and pool["rule"] == RULE and
            set(pool["votes"]) == set(GROUPS)-set(drop) and pool["full"]["excluded"] == drop and
            all(pool[k] is v for k, v in FLAGS.items()), "Unbound model")
    support = 0
    for g, m in pool["votes"].items():
        require(m["excluded"] == sorted([*drop, g]), "Leaked team")
        support += (value(m["stats"][group]) or 0.) > 0
    counts = pool["full"]["stats"][group]
    gain = value(counts)
    if gain is None or support < len(pool["votes"])*RULE["votes"]:
        return dict(change=False, reason="support")
    # Both actions buy one card and require its readback. Reserve the full
    # worst case first. Only the incremental refresh is charged in utility.
    ready, left, needed = gate["readyMs"], gate["remainingMs"], gate["requiredMs"]
    require(all(type(n) is int for n in (ready, left, needed, gate["buyMs"], gate["scanMs"]))
            and 0 < ready < needed < left and 0 < gate["buyMs"] and 0 < gate["scanMs"]
            and type(gate["cost"]) is float and isfinite(gate["cost"]), "Invalid time evidence")
    extra = needed-ready-gate["buyMs"]-gate["scanMs"]
    require(extra > 0, "Missing second readback")
    vision = gate["cost"]-.05*(needed-ready)/(left-ready)
    require(vision >= -1e-10, "Invalid vision cost")
    probability = (counts["refresh"]+1)/(counts["n"]+2)
    cost = max(vision, 0.)+.05*probability*extra/(left-ready)
    return dict(change=gain > cost, reason="compare", value=gain, cost=cost, votes=support)


def choose(pool, q, x, prior):
    """A positive score alone never bypasses the common eligibility checks."""
    output = {}
    for key in SCENARIOS:
        gate = course.budget(q, x, key)
        ok = gate["status"] == "eligible"
        suggestion = pooled(pool, x, gate)
        arms = dict(original=False, bond=ok and bucket(x) == "more", raw=ok and prior["changes"]["raw"],
                    guarded=ok and prior["changes"][key], pooled=suggestion["change"])
        require(tuple(arms) == ARMS and all(type(v) is bool for v in arms.values())
                and not (key in ("weak", "late", "sale") and any(arms.values())), "Invalid recommendation")
        output[key] = dict(eligible=ok, reason=gate["reason"], picks=arms, pooled=suggestion)
    return output


def build(base, dest, save=False):
    src = base/"assessment145/sample"
    out = base/"assessment147/sample"
    course_root = base/"assessment148/course"
    controls = read(base/"assessment142/train/verified.json", course.first.collect.TRAIN)
    frozen = read(src/"frozen.json", course.first.PLAN)
    obs = course.equal.observations(base/"assessment142", src, frozen)
    pairs, seconds = course.courses(src, out, read(src/"verified.json", course.PARENT))
    rows = course.equal.join(frozen, obs, pairs, controls)
    for r in rows:
        r["refresh"] = r["seed"] in seconds
    prior = read(course_root/"models.json", MODEL)
    teams = read(course_root/"held-teams.json", TEAMS)
    require(teams["model"] == MODEL and len(rows) == 691 and prior["full"]["held"] is None,
            "Unknown training data")
    folds = {g: train(rows, g) for g in GROUPS}
    pack = dict(**FLAGS, model=MODEL, full=train(rows), held=folds, runner=digest(Path(__file__)))
    if save:
        dest.mkdir(exist_ok=False, parents=True)
    pin = seal(dest/"pooled.json", pack, save)
    pred = {}
    for q, x in zip(frozen["tasks"], obs, strict=True):
        if x["x"] is not None:
            s = q["seed"]
            pred[s] = choose(folds[q["cohort"]], q, x["x"], teams["forecasts"][str(s)])
    results = {}
    for key in SCENARIOS:
        picks = {s: dict(changes=v[key]["picks"]) for s, v in pred.items()}
        results[key] = {k: course.measure(controls, pairs, picks, seconds, k) for k in ARMS}
    score = seal(dest/"training.json", dict(**FLAGS, pooled=pin, synthetic=True, predictions=pred,
                                           results=results), save)
    print(pin, score, pack["full"]["full"])
    for k in SCENARIOS:
        print(k, [(arm, v["changed"], v["hcl"], v["last"]) for arm, v in results[k].items()])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    build(args.base.resolve(), args.base.resolve()/"assessment149/groups", args.save)
