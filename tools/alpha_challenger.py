"""Offline, single-seat PPO adaptation of a locally installed AlphaArk 0.3.2.

Use 'collect', 'fit', 'select', then 'blind' in a fresh local directory. No
network, device interaction, default policy replacement, or model publication.
"""
import argparse
import json
from pathlib import Path
import random
import statistics
import sys

import alpha_coop_eval as coop

GEN = coop.HOME / "placement-v0.2.0.genrs"
PT = coop.HOME / "econ-v0.3.2.pt"
PT_HASH = "2fa480abd517b53e0f01b73ceb3ebe4f52fd7a4e514e204d55493cb09e7a143a"
SPEC = Path(str(coop.TEST) + ".json")
DEFAULT = coop.ROOT / "runs/desktop/assessment078/learn"
SPLITS = {"train": [1547800000, 512], "validation": [1548000000, 64], "blind": [1548200000, 128]}
GROUP_SPLITS = dict(SPLITS, validation=[1548400000, 96], blind=[1548600000, 256])
TEMPORAL_SPLITS = dict(SPLITS, validation=[1548800000, 64], blind=[1549000000, 192])
CANDIDATES = ("epoch-1", "epoch-2", "epoch-3")


def save(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)


def read(path):
    return json.loads(path.read_bytes())


def verify_inputs():
    for p in (coop.TEST, GEN):
        coop.verify(p, coop.HASHES[p])
    coop.verify(SPEC, coop.META)
    coop.verify(PT, PT_HASH)


def openings(rows, other):
    if rows.keys() != other.keys() or any(r["draft"] != other[s]["draft"] for s, r in rows.items()):
        raise ValueError("Mismatched seed or draft")


def collect(root, jobs, grouped=False):
    if grouped:
        if read(root.parent / "plan.json")["train"] != GROUP_SPLITS["train"]:
            raise ValueError("Base rollout seeds changed")
        root.mkdir(exist_ok=False)
        save(root / "plan.json", dict(GROUP_SPLITS, salts=[0, 1, 2], base="econ-v0.3.2",
                                      primary="same gate as first run"))
        for salt in (1, 2):
            flags = dict(coop.config(GEN), SH_TOK="1", SH_LITE="0", SH_NO_OBS="1", ECON_SALT=str(salt))
            for i in range(4):
                seed = GROUP_SPLITS["train"][0] + i * 128
                rows, _ = coop.run(root / f"sample-{salt}-{i}", flags, coop.TEST, 128,
                                   seed, jobs, coop.ENGINE, teammate=coop.TEST, greedy=False)
                openings(rows, read_rows(root.parent / f"sample-{i}", 128, seed))
        return
    root.mkdir(exist_ok=True, parents=True)
    save(root / "plan.json", dict(SPLITS, allies="econ-v0.3.2", greedyEvaluation=True,
                                  primary="no loss of main or hidden wins, positive lower 95% paired damage bound"))
    flags = dict(coop.config(GEN), SH_TOK="1", SH_LITE="0", SH_NO_OBS="1")
    for greedy, name in [(True, "train"), (False, "sample")]:
        for i in range(4):
            coop.run(root / f"{name}-{i}", flags, coop.TEST, 128, SPLITS["train"][0] + i * 128,
                     jobs, coop.ENGINE, teammate=coop.TEST, greedy=greedy)


def score(row):
    return (row["faDmg"] + row["hcDmg"]) / 2


def reward(row):
    # No positive incentive for taking an extra action or delaying the round.
    return (score(row) + 0.0015 * row["teamLp"] + 0.00022 * min(600, row["layers"])
            - 0.00018 * row["decisionCount"] + row["win"] + 0.55 * row["hidden"])


def read_rows(folder, n, seed):
    stats = json.loads((folder / "engine.log").read_text(encoding="utf8").splitlines()[-1])
    if (stats["games"] != 4 * n or stats["errors"] or stats["gen"]["errors"]
            or stats["gen"]["fallback"] or stats["gen"]["applied"] < 1):
        raise ValueError("Missing simulation results")
    return coop.read_matches(read(folder / "games.json"), n, seed)


def trace_advantage(rewards, values, rounds, openings, decay=.975):
    """Fit a per-round linear baseline on other openings, then compute GAE.

    All replicas of one seed stay in the same fold. No future state is an
    input to the predictor. Only the return target spans future decisions.
    """
    import numpy as np
    sizes = [len(seq) for seq in values]
    steps = np.concatenate(rounds)
    x = np.concatenate(values).astype(np.float64)
    y = np.repeat(rewards, sizes)
    fold = np.repeat(np.array(openings) % 4, sizes)
    if len(x) != len(steps) or len(x) != len(y) or not np.isfinite(x).all():
        raise ValueError("Incomplete value estimates")
    pred = np.empty_like(x)
    for rnd in np.unique(steps):
        idx = np.flatnonzero(steps == rnd)
        for f in range(4):
            test, train = idx[fold[idx] == f], idx[fold[idx] != f]
            if not len(test):
                continue
            if len(train) < 2:
                raise ValueError("No independent opening for round")
            mx, my = x[train].mean(), y[train].mean()
            z = x[train] - mx
            slope = (z * (y[train] - my)).sum() / (1 + (z * z).sum())
            pred[test] = my + slope * (x[test] - mx)
    advantage = np.empty_like(x)
    end = 0
    for size, reward_value in zip(sizes, rewards):
        start, end = end, end + size
        target = reward_value
        for i in range(end-1, start-1, -1):
            advantage[i] = target - pred[i]
            target = decay * target + (1 - decay) * pred[i]
    return np.clip((advantage - advantage.mean()) / max(1e-6, advantage.std()), -3, 3)


def fit(root, device, grouped=False, temporal=False, *, adaptation=None, rate=0.000035):
    sys.path.insert(0, str(coop.SOURCE / "training/econ/full/attn"))
    import numpy as np
    import torch
    from model import AttnNet, pad_emb
    from tokens import Run

    torch.manual_seed(7801)
    torch.set_num_threads(2)
    rng = np.random.default_rng(7801)
    meta = read(SPEC)
    net = AttnNet(**{k: meta[k] for k in ("d", "heads", "layers", "ffn", "dyn")}).eval()
    init = torch.load(PT, map_location="cpu", weights_only=True)["net"]
    net.load_state_dict(pad_emb(dict(init), net), strict=True)

    def export():
        buf = bytearray()
        state = net.state_dict()
        for name, shape in meta["tensors"]:
            v = state[name].cpu().numpy().astype("<f4")
            if list(v.shape) != shape or not np.isfinite(v).all():
                raise ValueError("Bad tensor " + name)
            buf.extend(v.tobytes())
        return bytes(buf)

    if export() != coop.TEST.read_bytes():
        raise ValueError("Initial CPU export mismatch")
    net.to(device)
    for name, param in net.named_parameters():
        param.requires_grad_(name.startswith(("qmlp.", "qln.", "out.", "ctemb.", "ldyn.", "xattn.")))
    trainable = [p for p in net.parameters() if p.requires_grad]
    optim = torch.optim.AdamW(trainable, lr=rate, weight_decay=0.0)
    traces, games, values = [], [], []
    seeds = []
    source = adaptation.source if adaptation else root.parent if grouped or temporal else root
    for j in range(12 if grouped or temporal else 4):
        salt, i = divmod(j, 4)
        seed = SPLITS["train"][0] + i * 128
        folder = source / "grouped" / f"sample-{salt}-{i}" if salt else source / f"sample-{i}"
        ref = read_rows(source / f"train-{i}", 128, seed)
        rows = read_rows(folder, 128, seed)
        openings(rows, ref)
        run = Run(str(folder), obs=False)
        run.cd = np.memmap(folder / "cd.f16", mode="r", dtype="<f2", shape=(run.K, meta["dyn"]))
        run.cY = np.fromfile(folder / "cY.u8", np.uint8)
        run.adv = np.zeros(run.N, dtype=np.float32)
        selected = []
        for g in run.games[::4]:
            start, n = g["start"], g["n"]
            steps = np.arange(start, start + n)
            if (run.koff[start] != g["kstart"] or run.koff[start+n] != g["kstart"] + g["k"]
                    or g["real"]["coop"]["seat"] != 0):
                raise ValueError("Bad seat boundaries")
            steps = steps[run.kc[steps] > 1]
            selected.append(steps)
            games.append((run, steps))
            # Exploratory teammates can also change. Use the greedy opening as a
            # control variate, not as a counterfactual for the individual action.
            s = g["seed"]
            seeds.append(s)
            values.append(reward(rows[s]) - (0 if temporal else 0.35 * reward(ref[s])))
        run.steps = np.concatenate(selected)
        if adaptation:
            adaptation.prepare(run)
        traces.append(run)
    advantages = np.array(values)
    if grouped:
        # Same seeds, different policy RNG streams. Center within openings.
        # Use a pooled scale so negligible differences do not become large wins.
        groups = advantages.reshape(3, -1)
        if any(np.array_equal(groups[a], groups[b]) for a, b in [(0,1), (0,2), (1,2)]):
            raise ValueError("Duplicate stochastic rollout")
        groups -= groups.mean(0)
    advantages = np.clip((advantages - advantages.mean()) / max(1e-6, advantages.std()), -3, 3)
    if temporal:
        advantages = trace_advantage(values, [r.value[s] for r,s in games],
                                     [r.round[s] for r,s in games], seeds)
        index = 0
        for run, steps in games:
            run.adv[steps] = advantages[index:index+len(steps)]
            index += len(steps)
    else:
        for (run, steps), adv in zip(games, advantages):
            run.adv[steps] = adv

    def get_batch(run, steps):
        def index(offsets, sizes):
            positions = np.arange(sizes.max())
            mask = positions < sizes[:, None]
            return np.where(mask, offsets[steps, None] + positions, 0), mask

        def tensor(x, dtype):
            return torch.as_tensor(x, dtype=dtype, device=device)

        t, tm = index(run.toff, run.tn[steps])
        c, cm = index(run.koff, run.kc[steps])
        b = {k: tensor(getattr(run, k)[c], torch.long) for k in ("ct", "cA", "cB", "cI", "cY")}
        b.update(ti=tensor(run.ti[t], torch.long), tf=tensor(run.tf[t], torch.float32),
                 cp=tensor(np.where(cm[:, :, None], run.cp[c], -1), torch.long),
                 cd=tensor(run.cd[c], torch.float32), tmask=tensor(tm, torch.bool), cmask=tensor(cm, torch.bool))
        old = tensor(run.lg[c], torch.float32).masked_fill(~b["cmask"], -1e9).log_softmax(1)
        a = tensor(run.a[steps, None], torch.long)
        lp = tensor(run.logp[steps], torch.float32)
        if (old.gather(1, a).squeeze(1) - lp).abs().max().item() > 0.001:
            raise ValueError("Logged action probability disagrees with logits")
        if adaptation and hasattr(adaptation, "project"):
            # Check the original exploration distribution before conditioning
            # both policies on the same usable set of actions.
            mask = adaptation.project(run, steps, c, b)
            if (not mask.gather(1, a).all() or (mask & ~b["cmask"]).any()
                    or (mask.sum(1) < 2).any()):
                raise ValueError("Selected action outside training projection")
            b["cmask"] = mask
            old = old.masked_fill(~mask, -1e9).log_softmax(1)
            lp = old.gather(1, a).squeeze(1)
        return b, old, a, lp, tensor(run.adv[steps], torch.float32)

    total = sum(len(r.steps) for r in traces)
    info = dict(source=PT_HASH, engine=coop.digest(coop.ENGINE), device=device, games=len(games),
                decisions=total, optimized=sum(p.numel() for p in trainable), epochs=[])
    if adaptation:
        info["adaptation"] = dict(adaptation.stats)
    print(info, flush=True)
    for name in (adaptation.checkpoints if adaptation else CANDIDATES):
        batches = []
        for run in traces:
            order = run.steps[rng.permutation(len(run.steps))]
            order = order[np.argsort(run.kc[order] // 32, kind="stable")]
            batches.extend((run, order[i:i+256]) for i in range(0, len(order), 256))
        rng.shuffle(batches)
        kl_sum = changed = off_top = 0
        for i, (run, steps) in enumerate(batches):
            b, old, a, lp, adv = get_batch(run, steps)
            logits, _ = net(b)
            cur = logits.log_softmax(1)
            kl = (old.exp() * (old - cur)).sum(1).mean()
            if i == 0 and not info["epochs"] and not 0 <= abs(kl.item()) < 0.0001:
                raise ValueError("PyTorch policy differs from Rust")
            ratio = (cur.gather(1, a).squeeze(1) - lp).clamp(-12, 12).exp()
            gain = torch.minimum(ratio * adv, ratio.clamp(0.85, 1.15) * adv)
            loss = -gain.mean() + 0.4 * kl
            if adaptation:
                loss = loss + adaptation.penalty(run, steps, b, old, cur)
            optim.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(trainable, 0.6, error_if_nonfinite=True)
            optim.step()
            kl_sum += len(steps) * kl.item()
            changed += (old.argmax(1) != cur.argmax(1)).sum().item()
            off_top += (old.argmax(1) != a[:, 0]).sum().item()
        if off_top < total * 0.01:
            raise ValueError("Expected exploratory actions")
        dst = root / "weights" / name
        dst.mkdir(parents=True, exist_ok=False)
        with (dst / "model").open("xb") as f:
            f.write(export())
        (dst / "model.json").write_bytes(SPEC.read_bytes())
        torch.save({"net": net.state_dict()}, dst / "model.pt")
        epoch = dict(name=name, sha256=coop.digest(dst / "model"), meanKL=kl_sum/total,
                     changedOnline=changed, exploratory=off_top)
        print(epoch, flush=True)
        info["epochs"].append(epoch)
        save(dst / "epoch.json", epoch)
    save(root / "fit.json", info)


def comparison(base, candidate):
    openings(base, candidate)
    deltas = [score(candidate[k]) - score(base[k]) for k in sorted(base)]
    rng = random.Random(7802)
    samples = sorted(sum(rng.choices(deltas, k=len(deltas))) / len(deltas) for _ in range(10000))
    b, c = coop.describe(base.values()), coop.describe(candidate.values())
    return dict(reference=b, candidate=c, pairedDamage=statistics.mean(deltas),
                ci95=[samples[249], samples[9750]], better=sum(d > 0 for d in deltas),
                worse=sum(d < 0 for d in deltas),
                lostMain=[k for k in base if base[k]["win"] and not candidate[k]["win"]],
                lostHidden=[k for k in base if base[k]["hidden"] and not candidate[k]["hidden"]],
                gate=bool(c["main"] >= b["main"] and c["hidden"] >= b["hidden"] and samples[249] > 0))


def ranking(report):
    c = report["candidate"]
    return c["main"], c["hidden"], report["pairedDamage"], c["teamLp"]


def evaluate(root, stage, jobs, grouped=False, temporal=False):
    folder = root / stage
    seed, n = (TEMPORAL_SPLITS if temporal else GROUP_SPLITS if grouped else SPLITS)[stage]
    fit_info = read(root / "fit.json")
    if fit_info["source"] != PT_HASH or fit_info["engine"] != coop.digest(coop.ENGINE):
        raise ValueError("Model or simulation engine changed since fitting")
    model_hashes = {e["name"]: e["sha256"] for e in fit_info["epochs"]}
    if len(fit_info["epochs"]) != len(CANDIDATES) or tuple(model_hashes) != CANDIDATES:
        raise ValueError("Unexpected training checkpoints")
    if stage == "validation":
        names = CANDIDATES
    else:
        frozen = read(root / "selection.json")
        reports = read(root / "validation" / "report.json")
        if tuple(reports) != CANDIDATES:
            raise ValueError("Incomplete validation")
        best = max(reports, key=lambda k: ranking(reports[k]))
        names = (best,)
        if (frozen["name"] != best or frozen["reference"] != coop.HASHES[coop.TEST]
                or frozen["deployment"] is not False or model_hashes[best] != frozen["sha256"] or folder.exists()):
            raise ValueError("Changed selection or blind set has already been opened")

    for name in names:
        path = root / "weights" / name / "model"
        coop.verify(path, model_hashes[name])
        coop.verify(Path(str(path) + ".json"), coop.META)

    def play(name, policy):
        return coop.run(folder / name, coop.config(GEN), policy, n, seed, jobs, coop.ENGINE,
                        teammate=coop.TEST, greedy=True)[0]

    ref = play("reference", coop.TEST)
    reports = {}
    for name in names:
        path = root / "weights" / name / "model"
        rows = play(name, path)
        reports[name] = comparison(ref, rows)
        print(name, reports[name], flush=True)
    store_reports(root, stage, reports, model_hashes)


def store_reports(root, stage, reports, model_hashes):
    save(root / stage / "report.json", reports)
    if stage == "validation":
        best = max(reports, key=lambda k: ranking(reports[k]))
        save(root / "selection.json", dict(name=best, sha256=model_hashes[best],
                                           reference=coop.HASHES[coop.TEST], deployment=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["collect", "fit", "select", "blind"])
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=8)
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--grouped", action="store_true", help="Second experiment with three rollouts per seed")
    mode.add_argument("--temporal", action="store_true", help="Third experiment, reuse the grouped training data")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.grouped:
        root = root / "grouped"
    elif args.temporal:
        root = root / "temporal"
    verify_inputs()
    if args.temporal and args.stage == "collect":
        if read(root.parent / "grouped/plan.json")["salts"] != [0,1,2]:
            raise ValueError("Use the three existing training streams")
        root.mkdir(exist_ok=False)
        return save(root/"plan.json", dict(TEMPORAL_SPLITS, decay=.975, folds=4, base="econ-v0.3.2",
                                          primary="same gate as first run"))
    if args.stage == "collect":
        return collect(root, args.jobs, args.grouped)
    splits = TEMPORAL_SPLITS if args.temporal else GROUP_SPLITS if args.grouped else SPLITS
    if any(read(root / "plan.json")[k] != v for k, v in splits.items()):
        raise ValueError("Unexpected sample split")
    if args.stage == "fit":
        return fit(root, args.device, args.grouped, args.temporal)
    evaluate(root, "validation" if args.stage == "select" else "blind", args.jobs, args.grouped, args.temporal)


if __name__ == "__main__":
    main()
