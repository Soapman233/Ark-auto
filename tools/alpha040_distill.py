"""Offline AlphaArk 0.4.0 pilot. Teach the bonus seat without teammate snapshots.

Only the action head is updated. The student sees the original legal candidates
and pool features. This tests conditional imitation, not win rate or live play.
"""
import argparse
import copy
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_rollout as reference
from alpha040_rollout import require

BATCH, EPOCHS, LR, SEED = 32, 2, 3e-5, 990040
HEAD = ("qmlp.", "qln.", "out.", "ctemb.", "ldyn.", "xattn.")


def seed_rows(games):
    seats = {}
    for g in games:
        if g["band"] == "band_bonus":
            key = g["seed"]
            require(key not in seats, "Multiple bonus seats in one match")
            seats[key] = (g["start"], g["start"] + g["n"])
    require(seats and len(seats)*4 == len(games), "One bonus seat per match required")
    return seats


def provenance(directories, *, greedy=False):
    groups, used = [], set()
    common = None
    for directory in directories:
        plan = json.loads((directory/"plan.json").read_bytes())
        # Older plans recorded extra comparison models. The trainer verifies
        # Python sources separately, before importing the reference network.
        require("ECON_COOP_NETS" not in plan["settings"]
                and all(plan["models"].get(k) == v for k,v in reference.EXPECTED.items()
                    if not k.endswith(".py")) and plan["args"][6] == str(int(greedy))
                and Path(plan["args"][5]).name == reference.WEIGHTS.name, "Wrong teacher")
        signature = (plan["engine"], plan["settings"])
        require(common is None or common == signature, "Different engine or settings")
        common = signature
        games = json.loads((directory/"games.json").read_bytes())["games"]
        seeds = seed_rows(games)
        mode, count, first = plan["args"][2:5]
        require(mode == "policy" and 1 <= int(count) <= 128
                and sorted(seeds) == list(range(int(first), int(first)+int(count))), "Unexpected seeds")
        status = json.loads((directory/"engine.log").read_bytes().splitlines()[-1])
        require(status["games"] == len(games) and not status["errors"] and not status["gen"]["errors"]
                and status["gen"]["applied"] and not status["gen"]["fallback"], "Incomplete games")
        require(not used.intersection(seeds), "Training and evaluation must use distinct matches")
        used.update(seeds)
        sig = sha256()
        for p in sorted(directory.iterdir()):
            if p.is_file() and p.name not in {"engine.log", "plan.json"}:
                sig.update(p.name.encode() + b"\0" + sha256(p.read_bytes()).digest())
        groups.append(dict(seeds=sorted(seeds), data=sig.hexdigest(), engine=plan["engine"],
                           plan=sha256((directory/"plan.json").read_bytes()).hexdigest()))
    return groups


def missing(data):
    # Other inputs (notably pool counts) are still teacher observations.
    return {k:v for k,v in data.items() if k not in ("tmu","tmf")}


def team_advantages(games):
    """One shared, terminal return per match. Never feed outcome labels to the actor."""
    teams = {}
    for game in games:
        real = game["real"]
        seat = real["coop"]["seat"]
        values = tuple(real[k] for k in ("win", "hid", "hcl"))
        team = teams.setdefault(game["seed"], {})
        require(type(seat) is int and 0 <= seat < 4 and seat not in team
                and all(type(v) is bool for v in values) and values[0] >= values[1] >= values[2],
                "Invalid team result")
        team[seat] = values
    scores = {}
    for seed, team in teams.items():
        require(len(team) == 4 and len(set(team.values())) == 1, "Missing or inconsistent seats")
        win, entry, clear = team[0]
        scores[seed] = .4 * win + .1 * entry + .5 * clear
    n = len(scores)
    require(n > 1 and len(set(scores.values())) > 1, "No team return signal")
    mean = sum(scores.values()) / n
    scale = max(.2, math.sqrt(sum((r-mean)**2 for r in scores.values()) / n))
    # Leave the current episode out of its own baseline.
    return {seed:max(-3., min(3., (r-mean)*n/(n-1)/scale)) for seed, r in scores.items()}


def experiment(train, test, output, device, *, team_ppo=False):
    sources = provenance([*train, test])
    require(not output.exists(), "Use a new directory for each run")
    import numpy as np
    import torch
    import torch.nn.functional as F

    torch.manual_seed(SEED)
    rng = np.random.default_rng(SEED)
    teacher = reference.reference_model(device, torch, np)
    teacher.requires_grad_(False)
    student = copy.deepcopy(teacher)
    for name, p in student.named_parameters():
        p.requires_grad_(name.startswith(HEAD))
    head = [p for p in student.parameters() if p.requires_grad]
    size = sum(p.numel() for p in head)
    require(size == 261377, "Incorrect action head")
    optimizer = torch.optim.AdamW(head, lr=LR, weight_decay=0)

    def load(directory):
        run, ids, bonus = reference.load_run(directory, np)
        return run, ids[bonus[ids]]

    def encode(run, ix):
        data, ci, cm = reference.batch(run, ix, device, np, torch)
        with torch.no_grad():
            full, _ = teacher(data)
            logits = torch.tensor(np.where(cm, run.lg[ci], -1e9), dtype=torch.float32, device=device)
            require((full.argmax(1) == logits.argmax(1)).all().item()
                    and (full - logits).abs().max().item() < .002, "Teacher/Rust mismatch")
            chosen = torch.as_tensor(run.a[ix], device=device, dtype=torch.long)
            actual = full.log_softmax(1).gather(1, chosen[:,None]).squeeze(1)
            require((actual - torch.as_tensor(run.logp[ix], device=device)).abs().max().item() < .002,
                    "Teacher/Rust log probability mismatch")
            target = logits.softmax(1)
        return data, target, logits.argmax(1)

    def divergence(net, data, target):
        scores, _ = net(data)
        kl = F.kl_div(scores.log_softmax(1), target, reduction="none").sum(1)
        return kl, scores.argmax(1)

    runs = [load(folder) for folder in train]
    rl = None
    if team_ppo:
        games = [g for run, _ in runs for g in run.games]
        advantages = team_advantages(games)
        # Within an episode a long preparation sequence must not outvote
        # the whole return of a shorter one. Use the same scaling per batch.
        mean_steps = sum(len(ids) for _,ids in runs) / len(advantages)
        for run, ids in runs:
            run.advantage = np.zeros(run.N, np.float32)
            for seed, (start, end) in seed_rows(run.games).items():
                n = int((run.kc[start:end] > 1).sum())
                require(n > 0, "No on-policy decisions")
                run.advantage[start:end] = advantages[seed] * mean_steps / n
        rl = dict(episodes=len(advantages), reward=dict(win=.4, hid=.1, hcl=.5), clip=.15,
                  coefficient=.1, negative=sum(v < 0 for v in advantages.values()))
    losses = []
    for _ in range(EPOCHS):
        batches = [(run, ix) for run, ids in runs
                   for ix in np.array_split(rng.permutation(ids), (len(ids)+BATCH-1)//BATCH)]
        for j in rng.permutation(len(batches)):
            run, ix = batches[j]
            data, target, _ = encode(run, ix)
            masked = divergence(student, missing(data), target)[0].mean()
            full, _ = student(data)
            logp = full.log_softmax(1)
            loss = (masked + F.kl_div(logp, target, reduction="none").sum(1).mean()) * .5
            if rl:
                # The Rust actions were sampled with teammate data present.
                # Only that view can supply the on-policy probability ratio.
                a = torch.as_tensor(run.a[ix], device=device, dtype=torch.long)
                old = torch.as_tensor(run.logp[ix], device=device)
                ratio = (logp.gather(1, a[:,None])[:,0] - old).exp()
                advantage = torch.as_tensor(run.advantage[ix], device=device)
                clipped = ratio.clamp(1-rl["clip"], 1+rl["clip"])
                loss = loss - rl["coefficient"] * torch.minimum(ratio*advantage, clipped*advantage).mean()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(head, 1, error_if_nonfinite=True)
            optimizer.step()
            losses.append(loss.item())

    # Freeze parameters and save locally before computing held-out metrics.
    student.requires_grad_(False)
    meta = json.loads(reference.read_verified(Path(str(reference.WEIGHTS) + ".json")))
    state = student.state_dict()
    raw = b"".join(state[k].cpu().numpy().astype("<f4").tobytes() for k, _ in meta["tensors"])
    digest = sha256(raw).hexdigest()
    require(digest != reference.EXPECTED[reference.WEIGHTS.name], "No parameter change")
    output.mkdir(parents=True, exist_ok=False)
    (output/"bonus-student.f32").write_bytes(raw)

    by_match = []
    run, ids = load(test)
    with torch.no_grad():
        for seed, (start, end) in sorted(seed_rows(run.games).items()):
            selected = ids[(ids >= start) & (ids < end)]
            require(len(selected) > 0, "No bonus decisions")
            row = dict(seed=seed, decisions=len(selected), fixed=0, regressed=0,
                       oldKL=0., newKL=0., fullKL=0., oldMismatch=0, newMismatch=0, fullMismatch=0)
            for offset in range(0, len(selected), BATCH):
                data, target, top = encode(run, selected[offset:offset+BATCH])
                errors = {}
                for key, net, view in (("old", teacher, missing(data)), ("new", student, missing(data)),
                                        ("full", student, data)):
                    kl, action = divergence(net, view, target)
                    row[key+"KL"] += kl.double().sum().item()
                    errors[key] = action != top
                    row[key+"Mismatch"] += errors[key].sum().item()
                row["fixed"] += (errors["old"] & ~errors["new"]).sum().item()
                row["regressed"] += (~errors["old"] & errors["new"]).sum().item()
            by_match.append(row)
    total = {k:sum(r[k] for r in by_match) for k in row if k != "seed"}
    for item in [total, *by_match]:
        for key in ("oldKL", "newKL", "fullKL"):
            item[key] /= item["decisions"]
        require(item["oldMismatch"] - item["newMismatch"] == item["fixed"] - item["regressed"],
                "Unbalanced changes")
    return dict(offline=True, deviceInputs=0, winRateMeasured=False, deployed=False, device=device,
                torchVersion=str(torch.__version__), train=sources[:-1], test=sources[-1], seed=SEED,
                trainDecisions=sum(len(rows) for _,rows in runs), parameters=size, epochs=EPOCHS, lr=LR,
                maxBatch=BATCH, updates=len(losses), meanTrainLoss=sum(losses)/len(losses),
                student=digest, teacher=reference.EXPECTED[reference.WEIGHTS.name], teamPpo=rl,
                matchesImproved=sum(r["newKL"] < r["oldKL"] for r in by_match), total=total, byMatch=by_match)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--train", type=Path, required=True, nargs="+")
    parser.add_argument("--test", type=Path, required=True)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--team-ppo", action="store_true", help="Also optimize paired four-seat terminal rewards")
    args = parser.parse_args()
    result = experiment(args.train, args.test, args.output, args.device, team_ppo=args.team_ppo)
    (args.output/"report.json").write_text(json.dumps(result, indent=2, allow_nan=False)+"\n", encoding="utf8")
    print(json.dumps(result["total"], allow_nan=False))
