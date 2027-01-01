"""Collect fresh counterfactual outcomes, separate from all benchmark rollouts.

Each pair contains one original four-seat match and one single economic
choice intervention. The intervention must reproduce the original prefix,
input tensors and logits. Never send the forced action to a PPO trainer.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch as branch
from ark_policy import KINDS
from alpha040_lineups import read, require

SENSITIVE = {0, 2, 7, 8}


def validate_actions(kinds, original, changed):
    require(isinstance(kinds, (tuple, list)) and len(kinds) == 2, "Invalid action kinds")
    for kind, action in zip(kinds, (original, changed)):
        require(type(kind) is int and 0 <= kind < len(KINDS) and isinstance(action, dict)
                and action.get("kind") == KINDS[kind], "Action type mismatch")


def proposal(kinds, logits):
    """Use the highest rival of a different kind in the same legal action set."""
    require(len(kinds) == len(logits) and all(math.isfinite(x) for x in logits), "Invalid candidates")
    order = sorted(range(len(kinds)), key=lambda j: -logits[j])
    if not order or not 0 <= kinds[order[0]] <= 8:
        return None
    a = order[0]
    for b in order[1:]:
        if 0 <= kinds[b] <= 8 and kinds[b] != kinds[a]:
            return (a, b) if {kinds[a], kinds[b]} & SENSITIVE else None
    return None


def feature_row(run, i, step):
    token = run.toff[i]
    require(run.tn[i] > 0 and run.ti[token, 0] == 0, "Missing global token")
    f = run.tf[token]
    rnd, funds = int(run.round[i]), float(f[1])*20
    if not (6 <= rnd <= 13 and 0 <= funds <= 2.001):
        return None
    left, right = run.koff[i:i+2]
    kinds = run.ct[left:right].tolist()
    scores = run.lg[left:right].tolist()
    best = proposal(kinds, scores)
    if best is None:
        return None
    a, b = best
    require(a == run.a[i], "Teacher was not greedy")
    # All features seen by the learner are observable before this action.
    state = dict(round=rnd, gold=round(funds, 2), life=round(float(f[2])*40),
                 level=round(float(f[3])*6), room=round(float(f[9])*10),
                 owned=round(float(f[12])*18), freeRefresh=round(float(f[5])*3))
    plan = dict(step=step, round=rnd, count=len(kinds), expected=a, alternative=b)
    return dict(plan=plan, state=state, actions=[kinds[a], kinds[b]], gap=scores[a]-scores[b])


def choose(run, game, salt):
    # Fix the sampled decision independently of the outcome. No victory,
    # final-board or future shop data can be a predictor.
    rows = (feature_row(run, game["start"]+j, j) for j in range(game["n"]))
    options = [x for x in rows if x is not None]
    require(options, "No eligible decision for this seed")
    def priority(row):
        key = f"{salt}/{game['seed']}/{row['plan']['step']}".encode()
        return hashlib.sha256(key).digest()
    return min(options, key=priority)


def additional(run, game, skip, count):
    """Sample competing choices across rounds without repeating an intervention."""
    rows = [feature_row(run, game["start"]+j, j) for j in range(game["n"]) if j != skip]
    available = [x for x in rows if x is not None]
    # First visit each round once, then consider further choices in margin order.
    seen = {}
    def priority(row):
        rnd = row["state"]["round"]
        rank = seen.get(rnd, 0)
        seen[rnd] = rank+1
        return rank, row["gap"], row["plan"]["step"]
    available.sort(key=lambda x:x["gap"])
    return sorted(available, key=priority)[:count]


def verify_cohort(cfg, i, source, games):
    """Check both the precommitted roster and the actual four seats of every match."""
    cohorts = branch.ref.COHORTS
    if "cohorts" not in cfg:
        require("rosters" not in cfg and "extraPerTrainSeed" not in cfg
                and "cohort" not in read(source/"pair.json"), "Unplanned teammate rotation")
        return
    require(cfg["cohorts"] == list(cohorts)*3 and cfg["rosters"] == cohorts
            and cfg["extraPerTrainSeed"] == 2 and cfg["blocks"] == 15 and cfg["size"] == 16
            and cfg["trainBlocks"] == list(range(10)) and cfg["validBlocks"] == list(range(10,15))
            and type(i) is int and 0 <= i < 15, "Altered teammate curriculum")
    cohort = cfg["cohorts"][i]
    info = read(source/"pair.json")
    first = cfg["start"] + i*cfg["size"]
    require(info.get("cohort") == cohort and info["seed"] == first and info["games"] == cfg["size"]
            and len(games) == 4*cfg["size"], "Unplanned roster or opening")
    wanted = cohorts[cohort].split(",")
    for seed in range(first, first+cfg["size"]):
        rows, _ = branch.team(games, seed)
        for seat, g in enumerate(rows):
            draft = g["real"]["coop"]["draft"]
            require(g["band"] == wanted[seat] and len(draft) == 4
                    and dict(draft) == dict(enumerate(wanted)), "Substituted commander")


def prepare(folder, salt, *, enrich=False):
    import numpy as np
    from alpha040_distill import seed_rows
    from alpha040_pair import export
    from tempfile import TemporaryDirectory
    source = folder/"base-run"
    info = read(folder/"pair.json")
    seeds = list(range(info["seed"], info["seed"]+info["games"]))
    branch.setting(folder, "base", seeds[0])
    ref = branch.ref
    ref.read_verified(ref.SOURCE/"tokens.py")
    if str(ref.SOURCE) not in sys.path:
        sys.path.insert(0, str(ref.SOURCE))
    teacher = ref.read_verified(ref.WEIGHTS)
    spec = ref.read_verified(Path(str(ref.WEIGHTS)+".json"))
    with TemporaryDirectory() as tmp:
        require(export(teacher,teacher,spec,Path(tmp)/"ref") == info["models"]["base"],
                "Unexpected teacher policy")
    run, ids, _ = ref.load_run(source, np)
    ref.verify_choices(run, ids, np)
    require(sorted(seed_rows(run.games)) == seeds, "Wrong seed range")
    extra = None
    if "cohort" in info:
        cfg = read(folder.parent/"config.json")
        i = (seeds[0]-cfg["start"])//cfg["size"]
        verify_cohort(cfg, i, folder, run.games)
        require(salt == cfg["seedSalt"] and (not enrich or i in cfg["trainBlocks"]), "Altered sampling plan")
        extra = cfg["extraPerTrainSeed"]
    trace = branch.timeline(source, run.games)
    if enrich:
        previous = read(folder/"outcomes.json")
        require(previous["split"] == "train" and previous["onPolicy"] is False and previous["deviceInputs"] == 0,
                "Do not enrich validation")
        originals = {x["seed"]:x for x in previous["labels"]}
        require(sorted(originals) == seeds and len(previous["labels"]) == len(seeds), "Incomplete prior labels")
        if extra is None:
            winners = sorted(x["seed"] for x in previous["labels"] if x["before"]["hcl"])
            controls = sorted(winners, key=lambda s: hashlib.sha256(f"{salt}/{s}".encode()).digest())[:8]
    samples = []
    cursor = 0
    for game in run.games:
        if game["band"] != "band_bonus":
            continue
        seed = game["seed"]
        line = trace[cursor:cursor+game["n"]]
        cursor += game["n"]
        row = choose(run, game, salt)
        step = row["plan"]["step"]
        require(step < len(line) and row["plan"]["round"] == line[step]["round"], "Missing prefix")
        games, outcome = branch.team(run.games, seed)
        team = [(g["band"], g["hardBan"]) for g in games]
        if not enrich:
            samples.append((seed, folder, row, line[:step+1], team, outcome))
        else:
            original = originals[seed]
            validate_actions(original["actions"], original.get("original"), original.get("changed"))
            state = dict(original["state"])
            # Early archives stored the all_chess count under the wrong label.
            if "deployed" in state and "owned" not in state:
                state["owned"] = state.pop("deployed")
            require(state == row["state"] and original["before"] == outcome
                    and original["view"] == line[step]["view"] and original["pairedOutcomeOnly"] is True
                    and all(original[k] == row[k] for k in ("plan","actions","gap")), "Drifted original label")
            if extra is not None or not outcome["hcl"] or seed in controls:
                alternatives = additional(run, game, step, extra or (4 if outcome["hcl"] else 12))
                require(extra is None or len(alternatives) == extra, "Insufficient competing choices")
                for alt in alternatives:
                    require(alt["plan"]["step"] != step, "Repeated intervention")
                    samples.append((seed, folder, alt, line[:alt["plan"]["step"]+1], team, outcome))
    require(cursor == len(trace) and (enrich or len(samples) == len(seeds)), "Incomplete teacher")
    return samples


def intervene(engine, output, sample):
    seed, folder, row, old, team, before = sample
    plan = row["plan"]
    dest, receipts = branch.simulate(engine, folder, output, seed, "base", plan, paired_label=True)
    games, after = branch.team(read(dest/"games.json")["games"], seed)
    require(team == [(g["band"], g["hardBan"]) for g in games], "Team or ban drift")
    line = branch.timeline(dest, games, plan)
    j = plan["step"]
    require(line[:j] == old[:j] and line[j] == dict(old[j], action=plan["alternative"]),
            "Different observation, model or action prefix")
    receipt, = receipts
    evidence = dict(seed=seed, before=before, after=after, view=old[j]["view"],
                    original=json.loads(receipt["original"]), changed=json.loads(receipt["appliedChoice"]),
                    pairedOutcomeOnly=True, onPolicy=False, **row)
    validate_actions(row["actions"], evidence["original"], evidence["changed"])
    branch.save(dest/"outcome.json", evidence)
    return evidence


def initialize(root, first, jobs, excluded, *, curriculum=False):
    """Collect a 96/32 or balanced 160/80 development split, never a benchmark."""
    from alpha040_pair import export
    ref = branch.ref
    cohorts = list(ref.COHORTS)*3 if curriculum else []
    blocks, size, split = (len(cohorts), 16, 2*len(ref.COHORTS)) if curriculum else (4, 32, 3)
    total = blocks*size
    require(type(first) is int and 0 <= first <= 2**32-total and not root.exists(),
            "Expected a fresh training range and output")
    require(isinstance(excluded, list) and excluded, "Declare the held-out ranges")
    for start, count in excluded:
        require(type(start) is int and type(count) is int and start >= 0 and count >= 1
                and start+count <= 2**32 and (start+count <= first or start >= first+total),
                "Overlap with previously reserved seeds")
    teacher = ref.read_verified(ref.WEIGHTS)
    spec = ref.read_verified(Path(str(ref.WEIGHTS)+".json"))
    branch.build()
    root.mkdir(parents=True)
    extra = dict(cohorts=cohorts, extraPerTrainSeed=2, rosters=ref.COHORTS) if curriculum else {}
    branch.save(root/"config.json", dict(start=first, blocks=blocks, size=size,
                trainBlocks=list(range(split)), validBlocks=list(range(split, blocks)), **extra,
                purpose="preference-training-only", source="masked AlphaArk", range=[6,13], maxFunds=2,
                types=sorted(SENSITIVE), main=.4, hiddenEntry=.1, hiddenWin=.5, seedSalt=120033,
                offline=True, verifiedLive=False, deviceInputs=0, reserved=excluded))

    def run(i):
        folder = root/f"block{i}"
        folder.mkdir()
        model = export(teacher,teacher,spec,folder/"base")
        seed = first+size*i
        party = dict(cohort=cohorts[i]) if curriculum else {}
        branch.save(folder/"pair.json", dict(seed=seed, games=size, teacher=hashlib.sha256(teacher).hexdigest(),
                    models=dict(base=model), greedy=True, diagnostic=True, **party))
        ref.collect(folder/"base-run",size,seed,bonus_net=folder/"base",greedy=True,**party)
        print("Collected controls", i, size, flush=True)

    with ThreadPoolExecutor(max_workers=min(4,jobs)) as pool:
        list(pool.map(run, range(blocks)))


def collect(root, jobs, *, enrich=False):
    cfg = read(root/"config.json")
    require(cfg["purpose"] == "preference-training-only" and cfg["offline"] is True
            and cfg["deviceInputs"] == 0 and cfg["verifiedLive"] is False
            and cfg["range"] == [6,13] and cfg["maxFunds"] == 2 and set(cfg["types"]) == SENSITIVE,
            "Unsupported training plan")
    train, valid = map(set, (cfg["trainBlocks"], cfg["validBlocks"]))
    require(train and valid and not train & valid and train | valid == set(range(cfg["blocks"])),
            "Overlapping split")
    engine = branch.build()
    for i in range(cfg["blocks"]):
        if enrich and i not in train:
            continue
        source = root/f"block{i}"
        if "cohorts" in cfg:
            verify_cohort(cfg, i, source, read(source/"base-run/games.json")["games"])
        dest = source/("enriched" if enrich else "branches")
        samples = prepare(source, cfg["seedSalt"], enrich=enrich)
        start = cfg["start"]+cfg["size"]*i
        expected = set(range(start, start+cfg["size"]))
        actual = {x[0] for x in samples}
        require((actual <= expected if enrich else actual == expected) and samples
                and len({(x[0],x[2]["plan"]["step"]) for x in samples}) == len(samples), "Wrong block")
        dest.mkdir(exist_ok=False)
        branch.save(dest/"selected.json", [dict(seed=s, **row) for s,_,row,*_ in samples])
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            labels = list(pool.map(lambda x: intervene(engine, dest, x), samples))
        branch.save(source/("enriched.json" if enrich else "outcomes.json"),
                    dict(split="train" if i in train else "validation",
                         onPolicy=False, deviceInputs=0, labels=labels))
        print("Verified block", i, len(labels), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--jobs", type=int, default=4, choices=range(1,9))
    parser.add_argument("--enrich", action="store_true", help="Training-only extra decisions per the collection plan")
    parser.add_argument("--initialize", type=int, metavar="SEED", help="Collect new controls first")
    parser.add_argument("--curriculum", action="store_true", help="Use 240 seeds with five teammate sets")
    parser.add_argument("--controls-only", action="store_true", help="Stop after initialization")
    parser.add_argument("--reserved", type=Path, help="JSON list of [first, count] blocks excluded from training")
    args = parser.parse_args()
    if args.initialize is not None:
        if args.enrich or args.reserved is None:
            parser.error("Initialization requires --reserved and cannot use --enrich")
        initialize(args.root.resolve(), args.initialize, args.jobs, read(args.reserved), curriculum=args.curriculum)
        if args.controls_only:
            sys.exit(0)
    elif args.reserved is not None or args.curriculum or args.controls_only:
        parser.error("--reserved, --curriculum and --controls-only apply only to --initialize")
    collect(args.root.resolve(), args.jobs, enrich=args.enrich)
