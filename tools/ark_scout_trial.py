"""Precommit and collect paired four-seat games. No result inspection during collection."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_scout_collect as scout
import ark_scout_single as single
from ark_scout_collect import audit, branch, collect, digest, expansion, read, require

FIRST, PER_TEAM = 135930000, 820
WEIGHTS = "2082f2803dfff5dd6c507d4e817f73e1569bc80ac75e6c10a483f8fdf66c156d"
SINGLE = "8a9ad3535336c34f6e08ceccab3a62d5d84348e55b9460a3956e2d9296106601"
ORIGINAL = "05b17616538476f82860a80c03b580f1a3aec220f161be8e7a853ab8e93b83f2"
CANDIDATES = ("single", "learned", "direct", "directSingle")


def schedule(cfg):
    teams = list(branch.ref.COHORTS)
    require(len(teams) == 5 and cfg["cohorts"][:5] == teams, "Unexpected teams")
    early = scout.prior.previous
    # Each predecessor validates its own prior exclusions. Include non-training
    # splits too, including the previous two scout cohorts and the original controls.
    used = cfg["reserved"] + [[cfg["start"], cfg["blocks"]*cfg["size"]], [audit.ARCHIVE_FIRST, 128]]
    for mod in (collect.previous, collect.expansion, expansion.prior, early):
        used.append([mod.FIRST, len(mod.schedule(cfg))])
    used.append([expansion.FIRST, 5*expansion.PER_TEAM])
    for mod in (collect, scout.prior, scout):
        used.extend([first, 5*n] for first, n in mod.SPLITS.values())
    require(all(f+n <= FIRST or FIRST+5*PER_TEAM <= f for f, n in used), "Opening reused")
    return [dict(seed=FIRST+5*j+i, block=i, cohort=team)
            for j in range(PER_TEAM) for i, team in enumerate(teams)]


def freeze(source, prior):
    cfg, _ = audit.split_plan(source/"config.json", audit.COHORT_FIRST, audit.COHORT_CONFIG)
    engine = scout.build(verify=True)
    base = scout.frozen(source, "development", engine)
    require(digest(prior/"model.json") == WEIGHTS and digest(prior/"single.json") == SINGLE,
            "Unexpected challenger")
    model, _ = single.freeze(source, prior, "verify")
    require(base["original"] == ORIGINAL and base["intervention"] == "observe"
            and base["teacher"] == "unmasked-0.4.0" and base["primary"] == "hcl"
            and base["seat"] == 0 and base["round"] == 15 and base["trials"] == 6,
            "Changed baseline")
    require(all("ECON_COOP_NETS" not in env and not any(k.startswith("ARK_") for k in env)
                and env["ECON_MODE"] == "mode_multi_abyss"
                and env["ECON_COOP_BANDS"] == cfg["rosters"][name]
                for name, env in base["banks"].items()), "Unexpected teacher")
    code = {m.__name__: digest(Path(m.__file__)) for m in
            (scout, single, single.check, single.policy, collect, audit, branch, expansion)}
    code["trial"] = digest(Path(__file__))
    code["budget"] = digest(Path(__file__).with_name("ark_scout_budget.py"))
    plan = dict(base, split="independent", groups=schedule(cfg), independent=True,
                model=WEIGHTS, ablation=SINGLE, code=code, contender="single",
                selection="single.restrict on R15, before settlement, no execution penalty beyond model",
                controls=["unmodified full 0.4.0", "observe with zero interventions"],
                diagnostics=list(CANDIDATES[1:]), secondary=["win", "hid", "R14 distinct deployed court cores"],
                interval="exact paired gain minus loss, marginal tails 0.0125, two-sided sign test",
                failure="abort incomplete/mismatched pairs, retain original on layout fallback, no exclusions",
                requireNoFallback=True, requirePositiveLower95=True, requireChangedOutcome=True,
                requireNoMainRegression=True, requireNoEntryRegression=True,
                releaseAuthorized=False, peek=False)
    return plan, model, engine


def spec(engine, folder, plan, group, arm):
    if arm == "original":
        return collect.invocation(collect.ENGINE, folder, dict(plan, engine=plan["original"]), group)
    require(arm == "observe" or (type(arm) is int and 1 <= arm <= 10), "Unexpected layout")
    return scout.invocation(engine, folder, plan, group, None if arm == "observe" else arm)


def play(engine, root, plan, task, mode):
    group, arm = task
    changed = type(arm) is int
    path = root/("replay" if changed else arm)/(str(group["seed"])+(f"-{arm}" if changed else ""))
    cfg = spec(engine, path, plan, group, arm)
    if mode == "launch" or (mode == "resume" and not path.exists()):
        collect.run(path, cfg)
    audit.match(read(path/"plan.json"), cfg, "Launch drift")
    fallback = collect.previous.layout_fallbacks(path)
    require(not changed or not fallback, "Changed layout used fallback")
    return fallback


def choices(model, obs):
    if obs is None:
        return dict.fromkeys(CANDIDATES, 0)
    wide = single.policy.choose(model, obs)
    limited = single.restrict(model, obs)
    subset = [0]+[k for k, x in enumerate(obs["options"]) if x["kind"] == "single"]
    compact = dict(obs, options=[obs["options"][k] for k in subset])
    direct = single.policy.choose(model, compact)["probe"]
    return dict(single=limited["index"], learned=wide["index"],
                direct=wide["probe"], directSingle=subset[direct])


def forecast(root, plan, model, fallbacks):
    require(len(fallbacks) == len(plan["groups"])*2, "Incomplete controls")
    rows = []
    for i, g in enumerate(plan["groups"]):
        orig, observed = fallbacks[2*i:2*i+2]
        require(type(orig) is int and orig >= 0 and orig == observed, "Different fallback count")
        home = root/"observe"/str(g["seed"])
        obs = single.check.observation(home)
        rows.append(dict(**g, fallback=orig, pick=choices(model, None if orig else obs)))
    return dict(plan=digest(root/"frozen.json"), rows=rows, weights=WEIGHTS)


def changes(plan, predictions):
    items = []
    for g, row in zip(plan["groups"], predictions["rows"], strict=True):
        require(all(g[k] == row[k] for k in g) and set(row["pick"]) == set(CANDIDATES),
                "Changed prediction")
        choices = list(row["pick"].values())
        require(all(type(x) is int and 0 <= x <= 10 for x in choices)
                and (not row["fallback"] or not any(choices)), "Bad choice")
        items.extend((g, x) for x in sorted(set(choices)-{0}))
    return items


def pool(name, tasks, fn, jobs):
    start = time.monotonic()
    results = []
    with ThreadPoolExecutor(max_workers=jobs) as executor:
        futures = [executor.submit(fn, x) for x in tasks]
        try:
            for i, f in enumerate(futures, 1):
                results.append(f.result())
                if i % 50 == 0 or i == len(futures):
                    print(name, i, "/", len(futures), round(time.monotonic()-start, 1), flush=True)
        except BaseException:
            for f in futures:
                f.cancel()
            raise
    return results


def run(source, prior, root, stage, jobs, pin):
    plan, model, engine = freeze(source, prior)
    if stage == "freeze":
        root.mkdir(parents=True, exist_ok=False)
        expansion.seal(root/"frozen.json", plan, "launch")
        return
    require(pin == digest(root/"frozen.json"), "Must supply original precommit SHA-256")
    expansion.seal(root/"frozen.json", plan, "verify")
    fn = lambda t: play(engine, root, plan, t, stage)
    tasks = [(g, arm) for g in plan["groups"] for arm in ("original", "observe")]
    counts = pool("controls", tasks, fn, jobs)
    out = forecast(root, plan, model, counts)
    expansion.seal(root/"forecast.json", out, stage)
    tasks = changes(plan, out)
    pool("replays", tasks, fn, jobs)
    done = dict(controls=len(counts), interventions=len(tasks), plan=pin,
                predictions=digest(root/"forecast.json"))
    expansion.seal(root/"complete.json", done, stage)
    return plan, out, tasks


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source", "prior", "root"):
        cli.add_argument(name, type=Path)
    cli.add_argument("stage", choices=("freeze", "launch", "resume", "verify"))
    cli.add_argument("--pin")
    cli.add_argument("--jobs", type=int, choices=range(1, 17), default=10)
    args = cli.parse_args()
    run(args.source.resolve(), args.prior.resolve(), args.root.resolve(), args.stage, args.jobs, args.pin)
