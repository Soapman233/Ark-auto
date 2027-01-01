"""Offline four-seat preference training from matched, single-choice outcomes.

The two choices share one pre-action state. Only team return differences
are labels. Forced trajectories are never input to the policy optimizer.
"""
from argparse import ArgumentParser
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_rollout as ref
import ark_pair_audit as audit
from alpha040_branch import save
from alpha040_distill import HEAD, missing, seed_rows
from alpha040_lineups import read, digest, require
from alpha040_pair import export
from ark_policy_fit import dataset, reward

SETTINGS = dict(epochs=12, lr=0.00008, anchor=0.25, seed=121042, anchorsPerSeed=6)


def target(row):
    """Return index of preferred choice, rejected choice, and absolute utility gain."""
    plan = row["plan"]
    a, b, n = (plan[k] for k in ("expected", "alternative", "count"))
    require(all(type(x) is int and 0 <= x < n for x in (a,b)) and type(n) is int and a != b
            and row["pairedOutcomeOnly"] is True and row["onPolicy"] is False, "Unpaired action")
    delta = reward(row["after"]) - reward(row["before"])
    return (b,a,delta) if delta > 0 else (a,b,-delta)


def training_labels(root, first, pin, np):
    cfg, legacy = audit.split_plan(root/"config.json", first, pin)
    require("cohorts" in cfg and not legacy, "Use the balanced teammate curriculum")
    adapter = audit.offline_engine()
    # Recompute receipt, prefix, candidate and terminal checks on train only.
    blocks = []
    for i in cfg["trainBlocks"]:
        start = first+i*cfg["size"]
        blocks.append(audit.block_audit(root/f"block{i}", range(start,start+cfg["size"]),
                      "train", cfg, i, adapter, legacy, np))
    rows, files = dataset(root, "train", True)
    require(all(files[k] == v for block in blocks for k,v in block["files"].items()
                if not k.endswith("/selected.json")), "Source changed during verification")
    count = Counter(x["seed"] for x in rows)
    require(set(count.values()) == {1+cfg["extraPerTrainSeed"]}, "Unequal weight per seed")
    return cfg, rows, files, blocks


def train(root, output, first, pin, device):
    import numpy as np
    import torch
    import torch.nn.functional as F
    start = time.perf_counter()
    require(not output.exists(), "Use a fresh destination")
    cfg, rows, files, blocks = training_labels(root, first, pin, np)
    targets = [target(row) for row in rows]
    changed = {r["seed"] for r,t in zip(rows,targets) if t[2] > 0}
    require(len(changed) >= 3, "Insufficient changed matches")
    torch.manual_seed(SETTINGS["seed"])
    rng = np.random.default_rng(SETTINGS["seed"])
    teacher = ref.reference_model(device, torch, np)
    teacher.requires_grad_(False)
    student = deepcopy(teacher)
    for name, p in student.named_parameters():
        p.requires_grad_(name.startswith(HEAD))
    params = [p for p in student.parameters() if p.requires_grad]
    require(sum(p.numel() for p in params) == 261377, "Unexpected head")
    optimizer = torch.optim.AdamW(params, lr=SETTINGS["lr"], weight_decay=0)
    batches = []
    def tensor(v, dtype=torch.long):
        return torch.as_tensor(v, device=device, dtype=dtype)
    for i in cfg["trainBlocks"]:
        run, ids, mask = ref.load_run(root/f"block{i}"/"base-run", np)
        slots = seed_rows(run.games)
        labels = [r for r in rows if r["seed"] in slots]
        indices = [slots[r["seed"]][0]+r["plan"]["step"] for r in labels]
        picked = set(indices)
        # Sample extra unaltered decisions, uniformly within each opening.
        # Keep them out of the signed term, even if the final match was won.
        for left,right in sorted(slots.values()):
            options = [k for k in range(left,right) if k not in picked and run.kc[k] > 1]
            indices.extend(rng.choice(options, size=SETTINGS["anchorsPerSeed"], replace=False))
        require(mask[indices].all() and len(set(indices)) == len(indices), "Seat drift or duplicate anchor")
        prefer, reject, delta = map(list,zip(*(target(r) for r in labels)))
        count = len(labels)
        for offset in range(0,len(indices),32):
            ix = np.asarray(indices[offset:offset+32])
            data, ci, cm = ref.batch(run, ix, device, np, torch)
            data = missing(data)
            with torch.no_grad():
                old,_ = teacher(data)
                stored = tensor(np.where(cm,run.lg[ci],-1e9),torch.float32)
                require((old.argmax(1) == stored.argmax(1)).all().item()
                        and (old-stored).abs().max().item() < .002, "Pre-action Rust logits drift")
            end = min(count,offset+len(ix))
            batches.append((data, old, tensor(prefer[offset:end]),tensor(reject[offset:end]),
                            tensor(delta[offset:end], torch.float32)))
    total = sum(len(x[1]) for x in batches)
    require(sum(len(x[2]) for x in batches) == len(rows), "Training coverage changed")
    moments = []
    def objective(update):
        optimizer.zero_grad(set_to_none=True)
        loss_sum = kl_sum = 0.
        aligned = 0
        for data,old,a,b,w in batches:
            now,_ = student(data)
            kl = F.kl_div(now.log_softmax(1),old.softmax(1),reduction="sum")/total
            # Increase the preferred action's log odds relative to the
            # unmodified teacher. Equal outcomes contribute only to the KL.
            ix = torch.arange(len(a),device=device)
            diff = now-old
            gain = diff[ix,a]-diff[ix,b]
            pref = (w*F.softplus(-gain)).sum()/len(rows)
            if update:
                (pref+kl*SETTINGS["anchor"]).backward()
            loss_sum += pref.item()
            kl_sum += kl.item()
            aligned += int(((gain > 0) & (w > 0)).sum().item())
        if update:
            torch.nn.utils.clip_grad_norm_(params, 1, error_if_nonfinite=True)
            optimizer.step()
        return dict(preferenceLoss=loss_sum, kl=kl_sum, improvedMargins=aligned)
    fitted = time.perf_counter()
    for _ in range(SETTINGS["epochs"]):
        moments.append(objective(True))
    with torch.no_grad():
        moments.append(objective(False))
    elapsed = time.perf_counter()
    original = ref.read_verified(ref.WEIGHTS)
    spec = ref.read_verified(Path(str(ref.WEIGHTS)+".json"))
    state = student.state_dict()
    raw = b"".join(state[k].cpu().numpy().astype("<f4").tobytes() for k,_ in json.loads(spec)["tensors"])
    output.mkdir(parents=True,exist_ok=False)
    candidate = export(original,raw,spec,output/"candidate")
    require(candidate != audit.BASE_MODEL, "Unchanged student")
    report = dict(method="anchored-return-pairs-v1", sources=files, config=digest(root/"config.json"),
                  code=digest(Path(__file__)), settings=SETTINGS, device=device, candidate=candidate,
                  teacher=sha256(original).hexdigest(), base=audit.BASE_MODEL,
                  games=sum(b["games"] for b in blocks), seeds=sorted(set(r["seed"] for r in rows)),
                  comparisons=len(rows), changedGames=len(changed), informative=sum(t[2]>0 for t in targets),
                  anchors=total-len(rows), train=moments, trainSeconds=elapsed-fitted, totalSeconds=elapsed-start,
                  offline=True, deployed=False, verifiedLive=False, deviceInputs=0, onPolicy=False)
    save(output/"training.json",report)
    print(json.dumps({k:v for k,v in report.items() if k not in ("sources","seeds","train")}))
    print(moments[0],moments[-1])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--first", type=int, required=True)
    parser.add_argument("--config-sha256")
    parser.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    args = parser.parse_args()
    train(args.root.resolve(), args.output.resolve(), args.first, args.config_sha256, args.device)
