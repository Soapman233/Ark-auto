"""Score the precommitted single-operator policy only after the complete independent trial."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from math import isfinite
from pathlib import Path
from time import monotonic
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_final_board as board
import ark_paired
import ark_scout_audit as check
import ark_scout_trial as trial
from ark_scout_trial import audit, branch, digest, expansion, read, require


PIN = "7f3e77e8fc7b229d28b62535ae09e52312490fdbc0bffa786524b0bd7a3c7c9d"


def complete(root):
    """Check the seal before even opening a trajectory, including on verification."""
    require((root/"complete.json").is_file(), "Wait for all control and intervention games")
    require(digest(root/"frozen.json") == PIN, "Unexpected registration")
    done = read(root/"complete.json")
    require(done["controls"] == 10*trial.PER_TEAM and done["plan"] == PIN
            and done["predictions"] == digest(root/"forecast.json"), "Incomplete run")
    return done


def folders(root, groups, tasks):
    expected = {str(g["seed"]) for g in groups}
    replay = {str(g["seed"])+"-"+str(i) for g, i in tasks}
    require(len(expected) == len(groups) and len(replay) == len(tasks), "Duplicate task")
    for arm, names in (("original", expected), ("observe", expected), ("replay", replay)):
        home = root/arm
        actual = {p.name for p in home.iterdir() if p.is_dir()} if home.is_dir() else set()
        require(actual == names and all((home/name/"games.json").is_file() for name in names),
                "Missing or unexpected trajectory in "+arm)


@lru_cache(maxsize=1)
def vocabulary():
    vocab, ids = board._vocabulary()
    return set(vocab), ids


def formation(home, seed):
    """R14 distinct deployed court operators. Do not equate this with active bonds."""
    games = board._index(read(home/"plan.json"), read(home/"games.json")["games"])
    seat = games[seed, board.BAND]["real"]
    require(seat["coop"]["seat"] == 0, "Wrong evaluation seat")
    rounds, names = 0, None
    with (home/"boards.jsonl").open(encoding="utf-8-sig") as f:
        for line in f:
            rec = json.loads(line)
            st = rec["q"]["st"]
            if st["band"] != board.BAND:
                continue
            rounds += 1
            require(st["seed"] == seed and st["round"] == rounds, "Missing focus preparation")
            if rounds == 14:
                _, names = board._frame(st, rec["a"], seat, *vocabulary())
    require(rounds == len(seat["lp"]) and (names is None) == (rounds < 14), "Missing R14 evidence")
    return names


def primary_receipt(obs, action):
    if not action:
        return
    opt = obs["options"][action]
    require(opt["kind"] == "single" and opt["moved"] == 1, "Primary route changed the formation")
    start, end = (check.board(x["board"]) for x in (obs["options"][0], opt))
    require(start.keys() == end.keys(), "Changed inventory")
    diff = [k for k in start if start[k] != end[k]]
    require(len(diff) == 1, "Wrong movement count")
    uid, = diff
    require(start[uid][2] == "chess" and start[uid][2:] == end[uid][2:]
            and end[uid][0] not in {p[0] for p in start.values()}, "Expected one unswapped operator")


def settlement(home, games):
    """A unanimous but corrupt per-seat result must not overrule the engine."""
    status = json.loads((home/"engine.log").read_bytes().splitlines()[-1])
    require(len(games) == 4 and status["games"] == 4, "Not a whole team")
    times = []
    for g in games:
        real = g["real"]
        for key, field in (("faWin", "win"), ("hidden", "hid"), ("hcClear", "hcl"),
                           ("fa", "fa"), ("hc", "hc")):
            value = status[key]
            require(type(value) in (int, float) and isfinite(value) and value == real[field],
                    "Engine and seat outcomes disagree")
        sec = real["coop"]["hcSec"]
        require((sec is not None) is real["hcl"] and (sec is None or
                (type(sec) in (int, float) and isfinite(sec) and sec > 0)), "Invalid boss timer")
        times.append(sec)
    require(len(set(times)) == 1, "Different team boss times")


def audit_one(root, engine, plan, group, prediction):
    seed = group["seed"]
    original, observe = (root/arm/str(seed) for arm in ("original", "observe"))
    cfg = trial.spec(engine, original, plan, group, "original")
    require(not any(line.startswith(b"ARK_") for line in (original/"engine.log").read_bytes().splitlines()),
            "Instrumented original")
    audit.match(read(original/"plan.json"), cfg, "Wrong original engine")
    # The observation arm's full four-seat trajectory is checked against its
    # logits. The unmodified control must match all 22 tensors, boards and games.
    row = check.case(observe, engine, plan, group)
    check.same_inputs(original, observe, control=True)
    audit.match(read(original/"tok.json"), read(observe/"tok.json"), "Different tensor metadata")
    before, result = branch.team(read(original/"games.json")["games"], seed)
    settlement(original, before)
    settlement(observe, read(observe/"games.json")["games"])
    require(row["fallback"] == prediction["fallback"] and all(result[k] is row[k] for k in result),
            "Control result changed")
    obs, pick = row.get("observation"), prediction["pick"]
    primary_receipt(obs, pick["single"])
    primary_receipt(obs, pick["directSingle"])
    outcomes = {}
    for i in sorted(set(pick.values())-{0}):
        path = root/"replay"/f"{seed}-{i}"
        alt = check.case(path, engine, plan, group, prior=observe, action=i)
        require(not alt["fallback"] and alt["hid"] is row["hid"] and alt["win"] is row["win"],
                "Earlier outcome changed")
        after, value = branch.team(read(path/"games.json")["games"], seed)
        require(all(alt[k] is value[k] for k in value), "Changed replay result")
        settlement(path, after)
        require(all(a["real"]["coop"]["pairs"] == b["real"]["coop"]["pairs"]
                    for a, b in zip(before, after, strict=True)), "Different actual pairing")
        opt = obs["options"][i]
        outcomes[str(i)] = dict(hcl=alt["hcl"], share=alt["hc"], moved=opt["moved"], kind=opt["kind"],
                                receipt=digest(path/"engine.log"), settlement=digest(path/"games.json"))
    return dict(**group, **result, share=row["hc"], core=formation(original, seed),
                fallback=row["fallback"], skipped=row["skipped"], probes=bool(obs),
                searched=bool(obs and len(obs["options"]) > 1), pick=pick, outcomes=outcomes,
                original=digest(original/"games.json"), observe=digest(observe/"engine.log"))


def metrics(rows, arm):
    require(rows and arm in trial.CANDIDATES, "No planned observations")
    before, after, selections, moves = [], [], 0, 0
    for row in rows:
        i = row["pick"][arm]
        before.append(row["hcl"])
        if i:
            alt = row["outcomes"][str(i)]
            after.append(alt["hcl"])
            selections += 1
            moves += alt["moved"]
        else:
            after.append(row["hcl"])
    return dict(hcl=ark_paired.paired(before, after), changed=selections, pieces=moves)


def ablation(rows):
    """Same one-operator action set, learned selection versus raw probe wins."""
    def won(row, index):
        return row["outcomes"][str(index)]["hcl"] if index else row["hcl"]
    rule, learned = [], []
    overlap = Counter()
    for r in rows:
        a, b = r["pick"]["directSingle"], r["pick"]["single"]
        label = ("sameMove" if a == b else "differentMove") if a and b else (
            "directOnly" if a else "learnedOnly" if b else "neither")
        overlap[label] += 1
        rule.append(won(r, a))
        learned.append(won(r, b))
    return dict(choices=dict(overlap), learnedVersusDirectSingle=ark_paired.paired(rule, learned))


def cohort(rows):
    counts = Counter(len(r["core"]) for r in rows if r["core"] is not None)
    return dict(n=len(rows), main=sum(r["win"] for r in rows), entry=sum(r["hid"] for r in rows),
                preview=sum(r["probes"] for r in rows), search=sum(r["searched"] for r in rows),
                r14=dict(missing=len(rows)-sum(counts.values()), distinct={str(k): counts[k] for k in range(5)},
                         activeBond=None),
                fallbacks=sum(bool(r["fallback"]) for r in rows),
                diagnostic=ablation(rows),
                strategies={arm: metrics(rows, arm) for arm in trial.CANDIDATES})


def summarize(plan, rows):
    expected = plan["groups"]
    require(len(rows) == 5*trial.PER_TEAM == len(expected) == len({r["seed"] for r in rows})
            and plan["contender"] == "single", "Not the registered full trial")
    for r, g in zip(rows, expected, strict=True):
        audit.match({k: r[k] for k in ("seed", "block", "cohort")}, g, "Wrong paired opening")
        require(type(r["fallback"]) is int and r["fallback"] >= 0
                and (not r["fallback"] or not any(r["pick"].values()))
                and set(r["pick"]) == set(trial.CANDIDATES)
                and set(r["outcomes"]) == {str(x) for x in r["pick"].values() if x}
                and all(type(r[k]) is bool for k in ("win", "hid", "hcl"))
                and r["win"] >= r["hid"] >= r["hcl"]
                and (r["hid"] or not any(r["pick"].values())), "Broken opening")
    all_rows = cohort(rows)
    teams = {team: cohort([r for r in rows if r["cohort"] == team]) for team in branch.ref.COHORTS}
    require(all(t["n"] == trial.PER_TEAM for t in teams.values()), "Unbalanced trial")
    primary = all_rows["strategies"]["single"]
    interval = primary["hcl"]
    # main and entry are shared because audit_one requires exact equality.
    passed = (not all_rows["fallbacks"] and primary["changed"] > 0
              and interval["gains"] > interval["losses"] and interval["lower95"] > 0.)
    return dict(overall=all_rows, teams=teams, contender="single", independent=True,
                offline=True, superiority=passed, verifiedLive=False, deviceInputs=0,
                releaseAllowed=False, deployed=False, plan=PIN,
                layoutFallbacks=[r["seed"] for r in rows if r["fallback"]])


def initialize(root, engine, plan):
    global ARGS
    ARGS = root, engine, plan


def one(pair):
    return audit_one(*ARGS, *pair)


def run(source, prior, root, jobs, save):
    done = complete(root)
    plan, forecast, tasks = trial.run(source, prior, root, "verify", jobs, PIN)
    require(len(tasks) == done["interventions"], "Wrong replay manifest")
    folders(root, plan["groups"], tasks)
    engine = trial.scout.build(verify=True)
    pairs = zip(plan["groups"], forecast["rows"], strict=True)
    rows = []
    start = monotonic()
    with ProcessPoolExecutor(max_workers=jobs, initializer=initialize, initargs=(root, engine, plan)) as pool:
        for i, row in enumerate(pool.map(one, pairs, chunksize=4), 1):
            rows.append(row)
            if not i % 100:
                print("Audited", i, round(monotonic()-start, 1), flush=True)
    report = summarize(plan, rows)
    require(complete(root) == done, "Registration changed during verification")
    mode = "launch" if save else "verify"
    expansion.seal(root/"pairs.json", dict(rows=rows, complete=digest(root/"complete.json")), mode)
    report.update(pairs=digest(root/"pairs.json"), arithmetic=digest(Path(ark_paired.__file__)),
                  auditor=digest(Path(__file__)))
    expansion.seal(root/"report.json", report, mode)
    print(report["overall"], report["superiority"], flush=True)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for arg in ("source", "prior", "root"):
        cli.add_argument(arg, type=Path)
    cli.add_argument("--jobs", type=int, choices=range(1, 9), default=4)
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    run(args.source.resolve(), args.prior.resolve(), args.root.resolve(), args.jobs, args.save)
