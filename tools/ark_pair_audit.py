"""Reconstruct paired economic choices from native trajectories, without simulation.

Use the independently reserved first seed and config digest. A verified pair
is a preference label only. Its forced action is never a PPO policy sample.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch as branch
import alpha040_branch_build as builder
import ark_action_pairs as pairs
from alpha040_lineups import ENGINE, digest, read, require


ARCHIVE_FIRST = 120910000
ARCHIVE_CONFIG = "7a66c82746805dc6c215ce8cf13d96abfb85880ed1921a7631601bf36eedcafe"
# Sources in the original frozen policy and validation report, excluding selected.json.
ARCHIVE_LABELS = "332559301d7a99ca4cff9a6301111733ee66f59e67e22a0ac0e273900cb58623"
COHORT_FIRST = 121910000
COHORT_CONFIG = "c675a3e4c8cb28d147d5df1d61cc741cd6ac0835dff815b4010490b6d12c296c"
# Masked v0.4.0 teacher, including zero projection bias, from alpha040_pair.export.
BASE_MODEL = "9cb90826ad37986c5eb50e08d8273912a0f2edcbe584fd9b30eedc7f511ca42d"


def canonical(value):
    # Preserve JSON types. Python would otherwise accept true in place of 1.
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def match(actual, expected, message):
    require(canonical(actual) == canonical(expected), message)


def split_plan(path, first, config_sha256):
    raw = path.read_bytes()
    actual = sha256(raw).hexdigest()
    pinned = {ARCHIVE_FIRST: ARCHIVE_CONFIG, COHORT_FIRST: COHORT_CONFIG}
    require(type(first) is int and actual == pinned.get(first, config_sha256)
            and config_sha256 in (None, actual), "Unpinned collection plan")
    legacy = first == ARCHIVE_FIRST
    cfg = json.loads(raw)
    curriculum = "cohorts" in cfg
    blocks, size, cut = (15, 16, 10) if curriculum else (4, 32, 3)
    end = first + blocks*size
    require(first >= 0 and end <= 2**32, "Invalid seed range")
    expected = dict(start=first, blocks=blocks, size=size, trainBlocks=list(range(cut)),
                    validBlocks=list(range(cut, blocks)),
                    purpose="preference-training-only", source="masked AlphaArk", range=[6, 13],
                    maxFunds=2, types=[0, 2, 7, 8], main=.4, hiddenEntry=.1, hiddenWin=.5,
                    seedSalt=120033, offline=True, verifiedLive=False, deviceInputs=0)
    if legacy:
        expected.update(validation=1, goldWeight=0)
    else:
        reserved = cfg.get("reserved")
        require(isinstance(reserved, list) and reserved, "Missing excluded seeds")
        other_collections = [[ARCHIVE_FIRST, 128]]
        if first != COHORT_FIRST:
            other_collections.append([COHORT_FIRST, 240])
        for start, count in reserved + other_collections:
            require(type(start) is type(count) is int and start >= 0 and count > 0 and start+count <= 2**32
                    and (start+count <= first or start >= end), "Reserved seed overlap")
        expected.update(reserved=reserved)
        if curriculum:
            expected.update(cohorts=list(branch.ref.COHORTS)*3, rosters=branch.ref.COHORTS, extraPerTrainSeed=2)
    match(cfg, expected, "Unexpected split, sampling rules or seed plan")
    return cfg, legacy


def offline_engine():
    # Locate the existing adapter by its inputs. Never build or run it.
    inputs = builder.sources()
    key = sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    root = builder.BASE/("ark-branch-"+key)
    exe = root/"target/release/sh_env.exe"
    manifest = read(root/"adapter.json")
    require(manifest["inputs"] == inputs and digest(exe) == manifest["binary"], "Unexpected adapter")
    return exe, manifest["binary"]


def layout(games, seeds, bands, offsets):
    require(len(games) == 4*len(seeds), "Missing or extra seats")
    cursor = 0
    for row, (seed, seat) in zip(games, ((s, i) for s in seeds for i in range(4))):
        size = row["n"]
        require(type(size) is int and size > 0 and cursor+size < len(offsets), "Invalid game length")
        require(all(type(row["real"][key]) is bool for key in ("win", "hid", "hcl")), "Non-boolean outcome")
        draft = row["real"]["coop"]["draft"]
        match(sorted(draft), list(enumerate(bands)), "Invalid seat draft")
        match([row["seed"], row["real"]["coop"]["seat"], row["band"], row["start"], row["kstart"], row["k"]],
              [seed, seat, bands[seat], cursor, int(offsets[cursor]), int(offsets[cursor+size]-offsets[cursor])],
              "Noncontiguous game, wrong seed or different seats")
        cursor += size
    require(cursor == len(offsets)-1, "Unassigned decisions")


def trajectory(folder, seeds, bands, np, plan=None, *, changes=None):
    data, meta = read(folder/"games.json"), read(folder/"tok.json")
    n, k, t = meta["N"], meta["K"], meta["T"]
    require(data["mode"] == "policy" and data["N"] == n and data["K"] == k and data["DYN"] == 92
            and meta["TI"] == 12 and meta["TF"] == 32 and meta["lay"] == 144, "Wrong trajectory schema")

    def tensor(name, dtype, *shape):
        return np.memmap(folder/name, dtype=dtype, mode="r").reshape(shape)

    kc, tn = tensor("kc.i32", "<i4", n), tensor("tn.u8", "u1", n)
    koff, toff = np.r_[0, kc.cumsum(dtype=np.int64)], np.r_[0, tn.cumsum(dtype=np.int64)]
    require(koff[-1] == k and toff[-1] == t and (kc > 0).all() and (tn > 0).all(), "Incomplete tensors")
    layout(data["games"], seeds, bands, koff)
    ct = tensor("ct.u8", "u1", k)
    for key, size in (("cp.i16", 4*k), ("cd.f16", 184*k), ("cA.u16", 2*k), ("cB.u16", 2*k),
                      ("cI.u16", 2*k), ("cY.u8", k), ("tmu.i16", 720*n), ("tmf.f16", 384*n),
                      ("tp.f16", 2*t), ("ly.f16", 288*int((ct >= 14).sum()))):
        require((folder/key).stat().st_size == size, "Unexpected length for "+key)
    run = SimpleNamespace(games=data["games"], koff=koff, tn=tn, toff=toff, ct=ct,
                          ti=tensor("ti.i16", "<i2", t, 12), tf=tensor("tf.f16", "<f2", t, 32),
                          a=tensor("a.i16", "<i2", n), lg=tensor("lg.f32", "<f4", k),
                          round=tensor("round.i16", "<i2", n))
    # This checks every seat's chosen index against its logits, and hashes all
    # input tensors, ordered legal choices and logits for the intervened seat.
    require(changes is None or (len(seeds) == 1 and plan is None and isinstance(changes, tuple)),
            'Expected one repeated decision trial')
    trace = branch.timeline(folder, run.games, plan, changes=changes)
    cursor = 0
    sections = {}
    for g in run.games:
        if g["band"] == "band_bonus":
            sections[g["seed"]] = (g, trace[cursor:cursor+g["n"]])
            cursor += g["n"]
    require(cursor == len(trace) and sorted(sections) == list(seeds), "Incomplete bonus timeline")
    # The intervention has probability 1. All other stored log probabilities
    # must come from the legal scores, including after the intervention.
    logp = tensor("logp.f32", "<f4", n)
    expected = run.lg[koff[:-1]+run.a] - np.logaddexp.reduceat(run.lg.astype(float), koff[:-1])
    forced = [plan["step"]] if plan is not None else [x[0] for x in changes or ()]
    for step in forced:
        j = sections[seeds[0]][0]["start"] + step
        require(logp[j] == 0, "Wrong intervention log probability")
        expected[j] = 0.
    require(np.max(np.abs(expected-logp)) < .002, "Stored log probability mismatch")
    return run, sections


def check_log(folder, count, label=None):
    lines = (folder/"engine.log").read_bytes().splitlines()
    require(lines, "Missing engine status")
    status = json.loads(lines[-1])
    gen = status["gen"]
    sizes = read(folder/"tok.json")
    require(status["out"] == str(folder) and status["mode"] == "policy"
            and (status["N"], status["K"]) == (sizes["N"], sizes["K"])
            and status["games"] == 4*count and not status["errors"]
            and gen["applied"] > 0 and not gen["fallback"] and not gen["errors"], "Incomplete execution")
    log = [json.loads(s[11:]) for s in lines if s.startswith(b"ARK_BRANCH ")]
    require(len(log) == int(label is not None), "Unexpected intervention count")
    if label is not None:
        receipt, = log
        original = json.loads(receipt.pop("original"))
        changed = json.loads(receipt.pop("appliedChoice"))
        match(receipt, dict(label["plan"], seed=label["seed"], band="band_bonus"), "Receipt drift")
        pairs.validate_actions(label["actions"], original, changed)
        match([original, changed], [label["original"], label["changed"]], "Receipt action drift")


def confirm_prefix(old, current, plan):
    j = plan["step"]
    require(type(j) is int and 0 <= j < min(len(old), len(current))
            and old[j]["action"] == plan["expected"] != plan["alternative"]
            and old[j]["count"] == plan["count"] and old[j]["round"] == plan["round"]
            and old[:j] == current[:j] and current[j] == dict(old[j], action=plan["alternative"]),
            "Unmatched action, observation or policy prefix")


def check_peers(base, branch_run, previous, current, rnd):
    for a, b in zip(previous, current):
        match([a["band"], a["hardBan"], a["real"]["coop"]["draft"]],
              [b["band"], b["hardBan"], b["real"]["coop"]["draft"]], "Team or ban drift")
        if a["band"] == "band_bonus":
            continue
        # Native trajectories are grouped by seat, not by global wall time.
        # Compare completed rounds only, without assuming same-round ordering.
        def earlier(run, row):
            left = row["start"]
            rounds = run.round[left:left+row["n"]]
            require((rounds[:-1] <= rounds[1:]).all(), "Rounds out of order")
            end = left+int(rounds.searchsorted(rnd))
            lo, hi = run.koff[left], run.koff[end]
            return (run.round[left:end].tobytes(), run.a[left:end].tobytes(),
                    (run.koff[left:end+1]-lo).tobytes(), run.lg[lo:hi].tobytes())
        require(earlier(base, a) == earlier(branch_run, b), "Teammate prefix drift")


def check_selection(selected, label, seed, row, old, outcome, legacy):
    expected = dict(seed=seed, **row)
    if legacy:
        state = dict(row["state"])
        state["deployed"] = state.pop("owned")
        expected["state"] = state
    match(selected, expected, "Selection does not follow the teacher or sampling plan")
    match(label, dict(expected, view=old[row["plan"]["step"]]["view"], before=outcome, after=label["after"],
                      original=label["original"], changed=label["changed"], pairedOutcomeOnly=True,
                      onPolicy=False), "Incorrect state, view, label or usage flag")


def expected_rows(run, sections, salt, extra, per_seed):
    wins = [] if per_seed or not extra else [seed for seed in sections if branch.team(run.games, seed)[1]["hcl"]]
    controls = sorted(wins, key=lambda s: sha256(f"{salt}/{s}".encode()).digest())[:8]
    for seed, (game, trace) in sections.items():
        first = pairs.choose(run, game, salt)
        if not extra:
            yield seed, first, trace
        elif per_seed or seed not in wins or seed in controls:
            rows = pairs.additional(run, game, first["plan"]["step"], per_seed or (4 if seed in wins else 12))
            require(not per_seed or len(rows) == per_seed, "Missing planned additional steps")
            for row in rows:
                yield seed, row, trace


def block_audit(folder, seeds, split, cfg, i, adapter, legacy, np):
    env = branch.setting(folder, "base", seeds[0])
    bands = env["ECON_COOP_BANDS"].split(",")
    ref = branch.ref
    source = folder/"base-run"
    party = dict(cohort=cfg["cohorts"][i]) if "cohorts" in cfg else {}
    match(read(folder/"pair.json"), dict(seed=seeds[0], games=len(seeds), teacher=ref.EXPECTED[ref.WEIGHTS.name],
          models=dict(base=BASE_MODEL), greedy=True, diagnostic=True, **party), "Unexpected control model or block")
    match(read(source/"plan.json")["args"], [str(ENGINE), str(source), "policy", str(len(seeds)),
          str(seeds[0]), str(ref.WEIGHTS), "1", "2"], "Unexpected original invocation")
    check_log(source, len(seeds))
    base, sections = trajectory(source, seeds, bands, np)
    pairs.verify_cohort(cfg, i, folder, base.games)
    seen, counts, files = set(), Counter(), {}
    changed_seeds = set()
    state_hash = sha256()
    for extra in (False, True):
        name, path = ("enriched", "enriched.json") if extra else ("branches", "outcomes.json")
        sub, labels = folder/name, folder/path
        if extra and split == "validation":
            require(not labels.exists() and not sub.exists(), "Enriched validation")
            continue
        choices = read(sub/"selected.json")
        data = read(labels)
        match(data, dict(split=split, deviceInputs=0, onPolicy=False, labels=data["labels"]), "Split drift")
        required = list(expected_rows(base, sections, cfg["seedSalt"], extra, cfg.get("extraPerTrainSeed")))
        require(len(choices) == len(data["labels"]) == len(required) > 0, "Missing or extra labels")
        paths = {sub/str(seed)/f"base-at-{row['plan']['step']}" for seed, row, _ in required}
        require(paths == set(sub.glob("*/base-at-*")), "Unexpected intervention folders")
        for p in (labels, sub/"selected.json"):
            files[p.relative_to(folder.parent).as_posix()] = digest(p)
        for (seed, row, old), selected, label in zip(required, choices, data["labels"]):
            plan = row["plan"]
            j = plan["step"]
            require((seed, j) not in seen, "Repeated intervention")
            seen.add((seed, j))
            previous, before = branch.team(base.games, seed)
            check_selection(selected, label, seed, row, old, before, legacy)
            state_hash.update(canonical([seed, row, old[j]]).encode())
            dest = sub/str(seed)/f"base-at-{j}"
            exe, binary = adapter
            settings = dict(env)
            settings[branch.KEY] = json.dumps({seed:plan}, separators=(",", ":"))
            args = [str(exe), str(dest), "policy", "1", str(seed), str(ref.WEIGHTS), "1", "1"]
            match(read(dest/"plan.json"), dict(offline=True, deviceInputs=0, trainingEligible=False,
                  pairedOutcomeOnly=True, engine=binary, args=args, settings=settings), "Altered branch plan")
            check_log(dest, 1, label)
            if extra or not legacy or (dest/"outcome.json").exists():
                match(read(dest/"outcome.json"), label, "Different individual outcome")
            changed, lines = trajectory(dest, [seed], bands, np, plan)
            current, after = branch.team(changed.games, seed)
            match(label["after"], after, "Intervention outcome drift")
            confirm_prefix(old, lines[seed][1], plan)
            check_peers(base, changed, previous, current, plan["round"])
            counts[name] += 1
            counts[name+"OutcomeChanges"] += int(after != before)
            if after != before:
                changed_seeds.add(seed)
            counts["prefixSteps"] += j+1
            counts["interventionActions"] += len(changed.a)
    return dict(split=split, first=seeds[0], games=len(seeds), baseActions=len(base.a),
                preActionSha256=state_hash.hexdigest(), files=files, changedSeeds=len(changed_seeds),
                **party, **counts)


def audit(root, first, config_sha256=None):
    import numpy as np
    root = root.resolve()
    cfg, legacy = split_plan(root/"config.json", first, config_sha256)
    engine = offline_engine()
    blocks = []
    for i in range(cfg["blocks"]):
        split = "train" if i in cfg["trainBlocks"] else "validation"
        start = first+i*cfg["size"]
        item = block_audit(root/f"block{i}", range(start, start+cfg["size"]), split, cfg, i, engine, legacy, np)
        blocks.append(item)
        print("Verified", split, start, item["branches"], item.get("enriched", 0), flush=True)
    files = {path: h for b in blocks for path, h in b["files"].items() if not path.endswith("/selected.json")}
    labels_hash = sha256(canonical(files).encode()).hexdigest()
    require(not legacy or labels_hash == ARCHIVE_LABELS, "Frozen archive labels changed")
    splits = {key: {field: sum(b.get(field, 0) for b in blocks if b["split"] == key)
                    for field in ("games", "branches", "enriched", "changedSeeds",
                                  "branchesOutcomeChanges", "enrichedOutcomeChanges")}
              for key in ("train", "validation")}
    return dict(verified=True, offline=True, deviceInputs=0, verifiedLive=False, onPolicy=False, labels=labels_hash,
                config=digest(root/"config.json"), legacyOwned=legacy, adapter=engine[1], splits=splits,
                blocks=blocks, games=sum(b["games"] for b in blocks),
                comparisons=sum(b["branches"]+b.get("enriched", 0) for b in blocks))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("report", type=Path)
    cli.add_argument("--first", type=int, required=True)
    cli.add_argument("--config-sha256", help="Required for plans other than the pinned 120 and 121 collections")
    args = cli.parse_args()
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[key] = "1"
    branch.save(args.report, audit(args.source, args.first, args.config_sha256))
