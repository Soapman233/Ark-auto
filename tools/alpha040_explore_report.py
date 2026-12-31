"""Verify PPO re-training and replay paired baseline, fixed and learned Rust trajectories."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_explore_ppo as trainer
from alpha040_lineups import PARTIES, digest, read, ref, require, styles
from alpha040_lineup_report import compare, outcomes

ARMS = ("base", "guide", "trial")


def validate_splits(training, arms, prior):
    require(set(arms) == set(ARMS) and all(set(arms[k]) == set(arms["base"]) for k in ARMS)
            and training and arms["base"], "Unmatched control or missing holdout")
    seeds = set(training) | set(arms["base"])
    require(seeds.isdisjoint(prior) and set(training).isdisjoint(arms["base"]), "Seed reuse")
    return prior | seeds


def check_policy(policy, source, plan, start):
    require(policy["trainer"] == digest(Path(trainer.__file__)) and policy["init"] == start
            and policy["training"] == digest(source/"games.json")
            and policy["trainPlan"] == digest(source/"plan.json")
            and policy["engine"] == plan["engine"] and policy["names"] == list(trainer.NAMES)
            and set(policy["weights"]) == set(policy["seats"]) == set(start)
            and policy["offline"] and not policy["deviceInputs"]
            and not policy["verifiedLive"] and not policy["deployed"], "Unverified policy")


def coverage(run, game, mask, np):
    """Count unique core units simultaneously visible on the field (any vs last R14)."""
    a = game["start"]
    b = a + game["n"]
    lo, hi = run.toff[a], run.toff[b]
    u = run.ti[lo:hi]
    ids = np.where((u[:,0] == 1) & (u[:,11] == 1), mask[u[:,1]], 0)
    counts = np.bitwise_or.reduceat(ids, run.toff[a:b]-lo)
    peak = max(int(n).bit_count() for n in counts)
    r14 = np.flatnonzero(run.round[a:b] == 14)
    last = int(counts[r14[-1]]).bit_count() if len(r14) else None
    start, stop = run.koff[a], run.koff[b]
    choices = run.koff[a:b] + run.a[a:b]
    require(np.all((choices >= start) & (choices < stop)), "Missing choice")
    buys = (run.ct[choices] == 1) & (run.cI[choices] == 0) & (mask[run.cA[choices]] > 0)
    return dict(peak=peak, last=last, buys=int(buys.sum()))


def summarize(items):
    return dict(seats=len(items), buyChoices=sum(r["buys"] for r in items),
                anyCore=sum(r["peak"] > 0 for r in items),
                two=sum(r["peak"] >= 2 for r in items), full=sum(r["peak"] == r["size"] for r in items),
                visible14=sum(r["last"] is not None for r in items),
                two14=sum((r["last"] or 0) >= 2 for r in items),
                full14=sum(r["last"] == r["size"] for r in items),
                finalMainBond=sum(r["bond"] for r in items))


def evaluate(root, device):
    import numpy as np
    import torch

    net = ref.reference_model(device, torch, np).requires_grad_(False)
    catalog = styles()
    lookup = trainer.core_ids(catalog)
    seen = set()
    counts = {k:[] for k in ARMS}
    games = {k:{} for k in ARMS}
    results = {}
    for party, seats in PARTIES.items():
        folder = root/party
        source = folder/"train"
        policy = read(folder/"policy.json")
        start = trainer.initial(party)
        args = net, device, torch, np
        plan, train, run, records, audit = trainer.collect(source, party, "train", start, *args)
        check_policy(policy, source, plan, start)
        trainer.profiles(party, policy["weights"])
        for k in ("multi", "eligible", "changed"):
            require(policy["audit"][k] == audit[k], "Training trajectory changed")
        support = {}
        for seat, sid in enumerate(seats):
            if sid:
                w, info = trainer.update(run, [m[seat] for m in train.values()], catalog[sid],
                                         lookup, records, start[sid], torch, np)
                saved = policy["seats"][sid]
                require(info["support"] == saved["support"]
                        and json.loads(json.dumps(info["rollouts"])) == saved["rollouts"]
                        and np.allclose(w, policy["weights"][sid], atol=1e-5, rtol=0),
                        "Cannot reproduce "+sid)
                support[sid] = info["support"]
        del run, records
        tests = {}
        reports = {}
        print(party, "training verified", flush=True)
        for arm, params in zip(ARMS, ({}, start, policy["weights"])):
            target = folder/arm
            _, matches, run, _, trace = trainer.collect(target, party, arm, params, *args)
            tests[arm] = outcomes(matches)
            games[arm].update(tests[arm])
            done = read(target/"completed.json")
            summary = {}
            for seat, sid in enumerate(seats):
                if not sid:
                    continue
                core = catalog[sid]["core"]
                mask = np.zeros(65536, dtype=np.int64)
                for ident, name in lookup.items():
                    if name in core:
                        mask[ident] = 1 << core.index(name)
                by_style = []
                for seed, group in matches.items():
                    game = group[seat]
                    row = coverage(run, game, mask, np)
                    bond = any(n == catalog[sid]["main"] and t > 0 for n,t,_ in game["real"]["bonds"])
                    by_style.append(dict(row, size=len(core), seed=seed, bond=bond, style=sid))
                summary[sid] = summarize(by_style)
                counts[arm].extend(by_style)
            reports[arm] = dict(trace=trace, styles=summary, eligible=done["eligible"],
                                placementFallback=done["stats"]["gen"]["fallback"],
                                decisions=int(run.N), candidates=int(run.K))
            print(party, arm, trace, flush=True)
            del run
        seen = validate_splits(train, tests, seen)
        results[party] = dict(support=support, train=audit, nTrain=len(train), arms=reports,
                              vsBase=compare(tests["base"], tests["trial"]),
                              vsGuide=compare(tests["guide"], tests["trial"]))
    common = set.intersection(*({(r["seed"], r["style"]) for r in rows if r["last"] is not None}
                                for rows in counts.values()))
    comparisons = {a+"-"+b:compare(games[a],games[b]) for a,b in
                   [("base","guide"), ("base","trial"), ("guide","trial")]}
    report = dict(offline=True, deployed=False, verifiedLive=False, deviceInputs=0,
                  reproducible=True, totalUniqueSeeds=len(seen), comparisons=comparisons,
                  coverage={k:summarize(rows) for k,rows in counts.items()},
                  paired14={k:summarize([r for r in rows if (r["seed"],r["style"]) in common])
                            for k,rows in counts.items()}, groups=results)
    (root/"result.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", encoding="utf8")
    print(report["coverage"], report["paired14"], comparisons)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--device", choices=["cpu","cuda"], default="cpu")
    evaluate(**vars(parser.parse_args()))
