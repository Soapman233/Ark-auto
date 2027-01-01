"""Play paired independent four-seat simulations after alpha040_distill.

Only the bonus seat lacks explicit teammate snapshots. Its inferred pool,
candidate list and battle simulator remain available to both policies.
"""
import argparse
import copy
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_rollout as reference
from alpha040_rollout import require
from alpha040_distill import HEAD, missing, seed_rows

BLOCK = {"tm_proj.weight", "tm_proj.bias"}


def export(teacher, student, spec, dest):
    """Neutralise the final teammate projection, including its bias, on both arms."""
    info = json.loads(spec)
    offset, removed = 0, set()
    masked = bytearray(student)
    for name, shape in info["tensors"]:
        end = offset + math.prod(shape)*4
        if not name.startswith(HEAD):
            require(student[offset:end] == teacher[offset:end], "Changed a frozen tensor")
        if name in BLOCK:
            masked[offset:end] = bytes(end-offset)
            removed.add(name)
        offset = end
    require(offset == len(teacher) == len(student) and removed == BLOCK, "Unexpected model")
    dest.write_bytes(masked)
    Path(str(dest)+".json").write_bytes(spec)
    return sha256(masked).hexdigest()


def simulate(directory, pilot, seed, games, *, greedy=False):
    require(1 <= games <= 128 and 0 <= seed <= 2**32-games, "Invalid simulation range")
    report = json.loads((pilot/"report.json").read_bytes())
    excluded = {s for batch in [*report["train"], report["test"]] for s in batch["seeds"]}
    require(not excluded.intersection(range(seed, seed+games)), "Previously seen seeds")
    teacher = reference.read_verified(reference.WEIGHTS)
    spec = reference.read_verified(Path(str(reference.WEIGHTS)+".json"))
    student = (pilot/"bonus-student.f32").read_bytes()
    require(report["teacher"] == sha256(teacher).hexdigest()
            and report["student"] == sha256(student).hexdigest() and teacher != student, "Wrong pilot")
    directory.mkdir(parents=True, exist_ok=False)
    models = {k:export(teacher, raw, spec, directory/k) for k,raw in (("base",teacher), ("candidate",student))}
    plan = dict(seed=seed, games=games, models=models, student=report["student"], teacher=report["teacher"],
                greedy=greedy)
    (directory/"pair.json").write_text(json.dumps(plan, indent=2)+"\n", encoding="utf8")
    for key in models:
        reference.collect(directory/(key+"-run"), games, seed, bonus_net=directory/key, greedy=greedy)


def shared_baseline(plan, previous):
    """Only the same teacher, view, seed block and policy can share a reference."""
    require(all(plan[k] == previous[k] for k in ("games", "seed", "teacher"))
            and plan.get("greedy", False) is previous.get("greedy", False)
            and plan["models"]["base"] == previous["models"]["base"],
            "Unmatched shared reference")


def evaluate(directory, device, *, base_directory=None):
    """Check which weights actually generated each seat's logits before scoring."""
    import numpy as np
    import torch

    ref = reference.reference_model(device, torch, np)
    plan = json.loads((directory/"pair.json").read_bytes())
    if base_directory is not None:
        shared_baseline(plan, json.loads((base_directory/"pair.json").read_bytes()))
    greedy = plan.get("greedy", False)
    require(type(greedy) is bool, "Invalid policy mode")
    expected = list(range(plan["seed"], plan["seed"]+plan["games"]))
    arms, checks = {}, {}
    config = None
    for key in ("base", "candidate"):
        source = base_directory if key == "base" and base_directory is not None else directory
        model = source/key
        raw = model.read_bytes()
        require(sha256(raw).hexdigest() == plan["models"][key], "Model changed")
        loc = source/(key+"-run")
        settings = json.loads((loc/"plan.json").read_bytes())
        require(settings["args"][2:7] == ["policy", str(plan["games"]), str(plan["seed"]),
                                         str(reference.WEIGHTS), str(int(greedy))], "Wrong rollout configuration")
        stats = json.loads((loc/"engine.log").read_bytes().splitlines()[-1])
        require(stats["games"] == 4*plan["games"] and not stats["errors"] and not stats["gen"]["errors"]
                and stats["gen"]["applied"] and not stats["gen"]["fallback"], "Incomplete match or layout fallback")
        require(settings["settings"].pop("ECON_COOP_NETS") == "band_bonus="+str(model), "Wrong seat")
        sig = (settings["settings"], settings["engine"], settings["args"][2:])
        require(config is None or config == sig, "Different rollout settings")
        config = sig
        net = copy.deepcopy(ref)
        offset = 0
        state = net.state_dict()
        spec = Path(str(model)+".json").read_bytes()
        require(spec == reference.read_verified(Path(str(reference.WEIGHTS)+".json")), "Changed model layout")
        for name, shape in json.loads(spec)["tensors"]:
            n = math.prod(shape)
            value = np.frombuffer(raw, "<f4", n, offset).copy().reshape(shape)
            if name in BLOCK:
                require(not value.any(), "Teammate projection active")
            state[name] = torch.from_numpy(value)
            offset += 4*n
        require(offset == len(raw), "Unexpected seat weights")
        net.load_state_dict(state, strict=True)
        run, ids, bonus = reference.load_run(loc, np)
        greedy_steps = reference.verify_choices(run, ids, np) if greedy else 0
        require(sorted(seed_rows(run.games)) == expected, "Unpaired match")
        worst, count = 0., 0
        with torch.no_grad():
            for own in (True, False):
                steps = ids[bonus[ids] == own]
                for j in range(0, len(steps), 32):
                    batch, ci, mask = reference.batch(run, steps[j:j+32], device, np, torch)
                    scores, _ = net(missing(batch)) if own else ref(batch)
                    gap = np.abs(scores.cpu().numpy()[mask] - run.lg[ci][mask]).max()
                    require(np.isfinite(gap) and gap < .002, "Seat scores differ from rollout")
                    worst = max(worst, float(gap))
                    count += len(ci)
        checks[key] = dict(decisions=count, bonus=int(bonus[ids].sum()), maxError=worst, greedySteps=greedy_steps)
        rows = arms[key] = {}
        for seed in expected:
            team = sorted((g for g in run.games if g["seed"] == seed), key=lambda g:g["real"]["coop"]["seat"])
            values = {}
            for metric in ("win","hid","hcl"):
                value, = {g["real"][metric] for g in team}
                require(type(value) is bool, "Invalid team result")
                values[metric] = value
            rows[seed] = dict(values, bands=[g["band"] for g in team], bans=[g["hardBan"] for g in team])
    a,b = arms["base"], arms["candidate"]
    require(all(a[s][k] == b[s][k] for s in expected for k in ("bands","bans")), "Different seat or ban")
    score = {}
    for k in ("win","hid","hcl"):
        score[k] = dict(base=sum(a[s][k] for s in expected), candidate=sum(b[s][k] for s in expected),
                        gains=[s for s in expected if not a[s][k] and b[s][k]],
                        losses=[s for s in expected if a[s][k] and not b[s][k]])
    return dict(offline=True, deployed=False, deviceInputs=0, plan=plan, checks=checks, scores=score, byMatch=arms)


def combine(reports):
    """Count a match once. Bootstrap whole pairs and test discordant outcomes."""
    used, identity, pairs = set(), None, []
    for r in reports:
        p = r["plan"]
        require(type(p.get("greedy", False)) is bool, "Invalid policy mode")
        if p.get("greedy"):
            for arm in ("base","candidate"):
                check = r.get("checks", {}).get(arm, {})
                require(type(check.get("decisions")) is int and check.get("greedySteps") == check["decisions"] > 0,
                        "Greedy choices were not verified")
        signature = (p["models"], p["teacher"], p["student"], p.get("greedy", False))
        require(identity is None or identity == signature, "Mixed policies")
        identity = signature
        expected = set(range(p["seed"], p["seed"]+p["games"]))
        require(not used.intersection(expected), "Overlapping seeds")
        used.update(expected)
        a, b = (r["byMatch"][k] for k in ("base","candidate"))
        require(set(a) == set(b) == set(map(str,expected)), "Incomplete block")
        for seed in sorted(expected):
            left, right = a[str(seed)], b[str(seed)]
            require(all(left[k] == right[k] for k in ("bands","bans")), "Different seat or ban")
            for row in (left, right):
                require(all(type(row[k]) is bool for k in ("win","hid","hcl"))
                        and row["win"] >= row["hid"] >= row["hcl"], "Invalid team result")
            pairs.append((seed,left,right))
    n = len(pairs)
    require(n > 0, "Empty comparison")
    scores = {}
    for key in ("win","hid","hcl"):
        require(all(type(a[key]) is type(b[key]) is bool for _,a,b in pairs), "Invalid outcome")
        gains = [s for s,a,b in pairs if not a[key] and b[key]]
        losses = [s for s,a,b in pairs if a[key] and not b[key]]
        m = len(gains) + len(losses)
        tail = sum(math.comb(m,j) for j in range(min(len(gains),len(losses))+1))
        rng = random.Random(990040)
        diff = [b[key]-a[key] for _,a,b in pairs]
        samples = sorted(sum(rng.choices(diff, k=n))/n for _ in range(10000))
        scores[key] = dict(base=sum(a[key] for _,a,_ in pairs), candidate=sum(b[key] for _,_,b in pairs),
                           difference=sum(diff)/n, gains=gains, losses=losses,
                           exactTwoSided=min(1., 2*tail / 2**m),
                           bootstrap95=[samples[249],samples[9749]] if m else None)
    return dict(matches=n, student=identity[2], greedy=identity[3], scores=scores)


def student_reference(reports, previous):
    """Compare two independently audited students against each other by seed."""
    require(len(previous) == len(reports) > 0, "One prior student per block required")
    combine(previous)
    combine(reports)
    blocks = []
    for old, new in zip(previous, reports):
        left, right = old["plan"], new["plan"]
        shared_baseline(right, left)
        require(left["student"] != right["student"]
                and left["models"]["candidate"] != right["models"]["candidate"]
                and old["byMatch"]["base"] == new["byMatch"]["base"],
                "Identical challengers or reference drift")
        plan = dict(right, teacher=left["student"],
                    models=dict(base=left["models"]["candidate"], candidate=right["models"]["candidate"]))
        blocks.append(dict(plan=plan,
                           checks=dict(base=old["checks"]["candidate"], candidate=new["checks"]["candidate"]),
                           byMatch=dict(base=old["byMatch"]["candidate"], candidate=new["byMatch"]["candidate"])))
    return combine(blocks)


def full_reference(files, folders):
    """Replace the masked baseline with audited original four-seat rollouts."""
    from alpha040_distill import provenance
    require(len(files) == len(folders), "One full-information run per paired block required")
    greedy = json.loads(files[0].read_bytes())["plan"].get("greedy", False)
    provenance(folders, greedy=greedy)
    blocks = []
    for report, folder in zip(files, folders):
        block = json.loads(report.read_bytes())
        pilot = block["plan"]
        audit = json.loads(Path(str(folder)+".json").read_bytes())
        require(audit["passed"] and audit.get("greedy", False) is greedy
                and (not greedy or audit["greedySteps"] == audit["decisions"] > 0)
                and audit["weights"] == pilot["teacher"]
                and audit["matches"] == pilot["games"] and audit["optimizerSteps"] == 0,
                "Expected a full teacher audit")
        base = json.loads((folder/"plan.json").read_bytes())
        other = json.loads((report.with_suffix("")/"candidate-run/plan.json").read_bytes())
        other["settings"].pop("ECON_COOP_NETS")
        require((base["settings"],base["engine"],base["args"][2:]) ==
                (other["settings"],other["engine"],other["args"][2:]), "Unmatched reference")
        games = json.loads((folder/"games.json").read_bytes())["games"]
        rows = {}
        for s in seed_rows(games):
            team = sorted((g for g in games if g["seed"] == s), key=lambda g:g["real"]["coop"]["seat"])
            require([g["real"]["coop"]["seat"] for g in team] == [0,1,2,3], "Missing seat")
            row = rows[str(s)] = dict(bands=[g["band"] for g in team], bans=[g["hardBan"] for g in team])
            for k in ("win","hid","hcl"):
                row[k], = {g["real"][k] for g in team}
        block["byMatch"]["base"] = rows
        blocks.append(block)
    return dict(reference="full", **combine(blocks))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--pilot", type=Path, help="Create new paired rollouts from this local pilot")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--games", type=int)
    parser.add_argument("--greedy", action="store_true", help="Use the top-scoring action on all four seats")
    parser.add_argument("--combine", type=Path, nargs="+", help="Combine the first JSON report with these reports")
    parser.add_argument("--full", type=Path, nargs="+", help="Full teacher folders with adjacent audit JSON files")
    parser.add_argument("--base-directory", type=Path, help="Re-audit the matching base run from another pair")
    parser.add_argument("--previous", type=Path, nargs="+", help="Compare with previous audited student reports")
    parser.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    args = parser.parse_args()
    dest = args.directory.resolve()
    if args.greedy and not args.pilot:
        parser.error("--greedy needs --pilot")
    if args.base_directory and (args.pilot or args.combine or args.full or args.previous):
        parser.error("--base-directory is only for auditing an existing pair")
    if args.full and args.previous:
        parser.error("Select either full teachers or previous students")
    if args.combine or args.full or args.previous:
        if args.pilot or args.games is not None or args.seed is not None:
            parser.error("Combining reports cannot collect new games")
        files = [dest, *(args.combine or [])]
        if args.full:
            stats = full_reference(files, args.full)
        elif args.previous:
            stats = student_reference([json.loads(f.read_bytes()) for f in files],
                                      [json.loads(f.read_bytes()) for f in args.previous])
        else:
            stats = combine([json.loads(f.read_bytes()) for f in files])
        print(json.dumps(stats, indent=2))
        sys.exit(0)
    if args.pilot and args.seed is not None and args.games is not None:
        simulate(dest, args.pilot.resolve(), args.seed, args.games, greedy=args.greedy)
    elif args.pilot or args.seed is not None or args.games is not None:
        parser.error("--pilot, --seed and --games must be supplied together")
    result = evaluate(dest, args.device, base_directory=args.base_directory and args.base_directory.resolve())
    print(json.dumps(result, indent=2, allow_nan=False))
