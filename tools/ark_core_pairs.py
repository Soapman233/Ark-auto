"""Counterfactuals at the first proposed sale of a last visible court core.

Use only the pinned training split. Compare the best non-sale and ending prep
immediately. Both are single decisions, followed by the unmodified policy.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch as branch
import ark_action_pairs as pairs
import ark_pair_audit as audit
from alpha040_lineups import digest, read, require, styles
from alpha040_ppo import core_ids


def alternatives(types, logits, choice):
    """One non-sale comparison, plus forced End only if it differs."""
    require(len(types) == len(logits) and types[choice] == 2, "Expected sale")
    legal = [j for j, k in enumerate(types) if 0 <= k <= 8 and k != 2]
    end = [j for j in legal if types[j] == 0]
    if not legal:
        return {}
    require(len(end) <= 1, "Ambiguous end")
    best = max(legal, key=lambda j: logits[j])
    result = {"nonSale": best}
    if end and end[0] != best:
        result["end"] = end[0]
    return result


def attach(run, folder, np):
    run.ids = np.memmap(folder / "cA.u16", "<u2", mode="r")
    run.ptr = np.memmap(folder / "cp.i16", "<i2", mode="r").reshape(-1, 2)


def choose(run, game, lookup):
    for step in range(game["n"]):
        i = game["start"] + step
        lo, hi = map(int, run.koff[i:i+2])
        a, rnd = int(run.a[i]), int(run.round[i])
        if not 1 <= rnd <= 14 or run.ct[lo+a] != 2:
            continue
        code = int(run.ids[lo+a])
        name = lookup.get(code)
        if not name:
            continue
        begin, end = run.toff[i:i+2]
        tokens = run.ti[begin:end]
        copies = [j for j, x in enumerate(tokens) if x[0] == 1 and lookup.get(int(x[1])) == name]
        pointer = int(run.ptr[lo+a, 0])
        require(pointer in copies and tokens[pointer, 1] == code, "Unbound sale")
        if len(copies) != 1:
            continue
        kinds = run.ct[lo:hi].tolist()
        scores = run.lg[lo:hi].tolist()
        options = alternatives(kinds, scores, a)
        if not options:
            continue
        f = run.tf[begin]
        state = dict(round=rnd, gold=round(float(f[1])*20, 2), life=round(float(f[2])*40),
                     room=round(float(f[9])*10), zone=int(tokens[pointer, 11]), core=name,
                     elite=bool(run.tf[begin+pointer, 0]))
        require(state["zone"] in (1, 2, 3), "Invalid sale location")
        return {tag: dict(state=state, actions=[2, kinds[b]], gap=scores[a]-scores[b],
                          plan=dict(step=step, round=rnd, count=hi-lo, expected=a, alternative=b))
                for tag, b in options.items()}
    return {}


def prepare(source, np, lookup):
    cfg, _ = audit.split_plan(source / "config.json", audit.COHORT_FIRST, audit.COHORT_CONFIG)
    tasks = []
    for i in cfg["trainBlocks"]:
        folder = source / f"block{i}"
        dest = folder / "base-run"
        start = cfg["start"] + i * cfg["size"]
        seeds = list(range(start, start+cfg["size"]))
        bands = branch.setting(folder, "base", start)["ECON_COOP_BANDS"].split(",")
        require(digest(folder / "base")==audit.BASE_MODEL, "Unexpected base model")
        audit.check_log(dest, len(seeds))
        run, sections = audit.trajectory(dest, seeds, bands, np)
        pairs.verify_cohort(cfg, i, folder, run.games)
        attach(run, dest, np)
        for seed in seeds:
            game, trace = sections[seed]
            options = choose(run, game, lookup)
            group, before = branch.team(run.games, seed)
            team = [(g["band"],g["hardBan"]) for g in group]
            for tag, row in options.items():
                old = trace[:row["plan"]["step"]+1]
                tasks.append((tag, (seed, folder, row, old, team, before), run, group))
    return tasks


def run(source, output, jobs, verify=False):
    import numpy as np
    engine, pin = audit.offline_engine()
    lookup = core_ids(dict(court=styles()["court"]))
    tasks = prepare(source, np, lookup)
    selected = [dict(tag=tag, seed=s, **r) for tag, (s, _, r, *_), _, _ in tasks]
    require(tasks and len({(t, a[0]) for t, a, _, _ in tasks}) == len(tasks), "Empty or repeated branch")
    spec = dict(config=audit.COHORT_CONFIG, engine=pin, model=audit.BASE_MODEL, offline=True,
                deviceInputs=0, deployed=False, verifiedLive=False, trainOnly=True,
                onPolicy=False, selected=selected)
    if verify:
        audit.match(read(output / "selected.json"), spec, "Trial selection changed")
    else:
        output.mkdir(parents=True, exist_ok=False)
        branch.save(output / "selected.json", spec)
    print("Planned", len(tasks), "alternatives from", len({a[0] for _, a, _, _ in tasks}), "seeds", flush=True)

    def treatment(task):
        tag, sample, base, group = task
        seed, folder, row, old, team, before = sample
        plan = row["plan"]
        root = output / tag
        dest = root / str(seed) / f"base-at-{plan['step']}"
        if not verify:
            pairs.intervene(engine, root, sample)
        label = read(dest / "outcome.json")
        audit.check_log(dest, 1, label)
        settings = branch.setting(folder, "base", seed)
        settings[branch.KEY] = json.dumps({seed: plan}, separators=(",", ":"))
        args = [str(engine), str(dest), "policy", "1", str(seed), str(branch.ref.WEIGHTS), "1", "1"]
        audit.match(read(dest / "plan.json"), dict(offline=True, deviceInputs=0, trainingEligible=False,
                    pairedOutcomeOnly=True, engine=pin, args=args, settings=settings), "Wrong branch policy")
        run, sections = audit.trajectory(dest, [seed], [b for b, _ in team], np, plan)
        game, trace = sections[seed]
        audit.confirm_prefix(old, trace, plan)
        peers, after = branch.team(run.games, seed)
        audit.check_peers(base, run, group, peers, plan["round"])
        audit.match(label, dict(seed=seed, before=before, after=after, view=old[-1]["view"],
                    original=label["original"], changed=label["changed"], pairedOutcomeOnly=True,
                    onPolicy=False, **row), "Label drift")
        attach(run, dest, np)
        later = []
        for i in range(game["start"]+plan["step"]+1, game["start"]+game["n"]):
            j = run.koff[i]+run.a[i]
            if run.ct[j]==2 and lookup.get(int(run.ids[j]))==row["state"]["core"]:
                later.append(int(run.round[i]))
        return dict(tag=tag, laterSaleOfSameName=later, **label)

    results = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for result in pool.map(treatment, tasks):
            results.append(result)
            if len(results)%10 == 0:
                print("Verified", len(results), flush=True)
    if verify:
        audit.match(read(output / "labels.json"), results, "Changed results")
    else:
        branch.save(output / "labels.json", results)
    print("Verified all", len(results), flush=True)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--verify", action="store_true")
    cli.add_argument("--jobs", type=int, choices=range(1,5), default=2)
    args = cli.parse_args()
    run(args.source.resolve(), args.output.resolve(), args.jobs, args.verify)
