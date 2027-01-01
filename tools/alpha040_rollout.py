"""Audit the v0.4.0 Rust -> PyTorch interface on a local four-seat rollout.

Pass a directory created by sh_env with SH_TOK=1, a known policy mode,
no search, no trials and the same 0.4.0 weights for all seats. No game
client, network, optimizer step or saved model is used.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".runtime/alpha040/training/econ/full/attn"
WEIGHTS = ROOT / ".runtime/ark-full/ArkHarness/models/alpha-ark/econ-v0.4.0"
EXPECTED = {
    "econ-v0.4.0": "fff9ab4cd64867fc10311d0bebe95e0bcd771b8488c649d2595e3241e853af3f",
    "econ-v0.4.0.json": "38fc2d6619bb91cce96203ab951a26ac0dee55e8ebf788a4f21ebe04c718064a",
    "model.py": "e8d80733c0a523cd5dccb15b26fe40250e9948a28db176b6bfee7a1488f69ef6",
    "tokens.py": "e3bd7409b3c7d432ac3112c67b3ab41426fc78f28aaf8f1610102253b7f208de",
    "placement-v0.3.0.genrs": "b3a5b983090815574388e5d53534c6b194c93095cae14b90e76d66c655e1fca6",
    "layer-table-coop-v0.4.0.json": "cdf89a7395c4b94a81dde5e4c9d543aff952c3bfc50193d8f436bc100aa7f596",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read_verified(path):
    data = path.read_bytes()
    if path.suffix == ".py":
        data = data.replace(b"\r\n", b"\n")
    require(hashlib.sha256(data).hexdigest() == EXPECTED[path.name], f"Unexpected file {path.name}")
    return data


# Rotate teammates only. Keep the same learner, slot, difficulty and rules.
COHORTS = {
    "standard": "band_bonus,band_amiya,band_fund,band_takecare",
    "sargon": "band_bonus,band_bond,band_sargon,band_jesica",
    "ursus": "band_bonus,band_bond,band_kjerag2,band_ursus",
    "iberia": "band_bonus,band_limit,band_victoria,band_iberia",
    "yan": "band_bonus,band_yan2,band_fund,band_limit",
}


def collect(directory, games, seed, *, bonus_net=None, greedy=False, cohort=None, dump_board=False):
    """Create fresh offline data with the local engine. Never replace a previous run."""
    require(1 <= games <= 128 and seed is not None and 0 <= seed <= 2**32-games, "Invalid count or seed")
    runtime = ROOT/".runtime"
    upstream = runtime/"alpha040"
    engine = upstream/"engine/target/release/sh_env.exe"
    config = json.loads(Path(__file__).with_suffix(".json").read_bytes())
    settings = config["environment"]
    if cohort is not None:
        require(cohort in COHORTS and greedy is True and bonus_net is not None, "Invalid training cohort")
        settings["ECON_COOP_BANDS"] = COHORTS[cohort]
    if dump_board:
        require(dump_board is True and greedy is True and directory.is_absolute(), "Invalid final board capture")
        settings["SH_PREP_DUMP"] = str(directory/"boards.jsonl")
    for key, name in config["files"].items():
        path = runtime/name
        require(path.exists(), str(path))
        settings[key] = str(path)
    for name in EXPECTED:
        read_verified((SOURCE if name.endswith(".py") else WEIGHTS.parent)/name)
    if bonus_net is not None:
        require(bonus_net.is_absolute() and bonus_net.is_file() and "," not in str(bonus_net),
                "Invalid local bonus model")
        settings["ECON_COOP_NETS"] = "band_bonus=" + str(bonus_net)
    require(engine.is_file(), "Build v0.4.0 sh_env first")
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("SH_","ECON_","SP_","UPEVAL_"))}
    jobs = 1 if games <= 2 else 2
    require(type(greedy) is bool, "Expected a boolean policy mode")
    args = [str(engine),str(directory),"policy",str(games),str(seed),str(WEIGHTS),str(int(greedy)),str(jobs)]
    directory.mkdir(parents=True,exist_ok=False)
    plan = dict(args=args,settings=settings,models=EXPECTED,engine=hashlib.sha256(engine.read_bytes()).hexdigest())
    (directory/"plan.json").write_text(json.dumps(plan,indent=2)+"\n",encoding="utf8")
    with (directory/"engine.log").open("xb") as stream:
        subprocess.run(args,cwd=upstream,env={**env,**settings},stdout=stream,stderr=subprocess.STDOUT,
                       timeout=max(180,games*60),check=True)
    stats = json.loads((directory/"engine.log").read_bytes().splitlines()[-1])
    require(stats["games"] == games*4 and not stats["errors"] and not stats["gen"]["errors"]
            and stats["gen"]["applied"] and not stats["gen"]["fallback"], "Incomplete rollout")


def restore(torch, np):
    for name in ("model.py", "tokens.py"):
        read_verified(SOURCE/name)
    sys.path.insert(0, str(SOURCE))
    from model import AttnNet
    meta = json.loads(read_verified(Path(str(WEIGHTS) + ".json")))
    net = AttnNet(**{k:meta[k] for k in ("d","heads","layers","ffn","dyn")},
                  team=True, pool=True, lay=True, swap=True)
    raw = read_verified(WEIGHTS)
    offset, state = 0, {}
    for name, shape in meta["tensors"]:
        size = int(np.prod(shape))
        require(name not in state, "Duplicate tensor")
        array = np.frombuffer(raw, "<f4", size, offset).copy().reshape(shape)
        state[name] = torch.from_numpy(array)
        offset += size * 4
    net.load_state_dict(state, strict=True)
    actual = net.state_dict()
    require(b"".join(actual[k].numpy().astype("<f4").tobytes() for k in state) == raw, "Bad export")
    return net.eval()


def batch(run, index, device, np, torch):
    """Pad tokens and candidates independently. Layout rows use padded candidate indices."""
    def tensor(array, dtype=torch.long):
        return torch.as_tensor(array, dtype=dtype, device=device)

    def padded(offsets):
        sizes = offsets[index+1] - offsets[index]
        col = np.arange(sizes.max())[None, :]
        mask = col < sizes[:, None]
        return np.where(mask, offsets[index, None] + col, 0), mask

    ti, tm = padded(run.toff)
    ci, cm = padded(run.koff)
    data = {key:tensor(getattr(run, key)[ci].astype(np.int64)) for key in ("ct","cA","cB","cI","cY")}
    data.update(ti=tensor(run.ti[ti] * tm[...,None]), tf=tensor(run.tf[ti],torch.float32),
                tp=tensor(run.tp[ti],torch.float32), tmask=tensor(tm,torch.bool),
                tmu=tensor(run.tmu[index]), tmf=tensor(run.tmf[index],torch.float32),
                cmask=tensor(cm,torch.bool), cd=tensor(run.cd[ci],torch.float32),
                cp=tensor(np.where(cm[...,None],run.cp[ci],-1)))
    row, col = np.nonzero(cm & run.islay[index,None])
    if len(row):
        data["ly"] = tensor(run.ly[run.lyoff[index[row]]+col], torch.float32)
        data["lyk"] = tensor(row * cm.shape[1] + col)
    return data, ci, cm


def reference_model(device, torch, np):
    torch.set_num_threads(1)
    torch.set_float32_matmul_precision("highest")
    if device == "cuda":
        # Match the reference float32 attention path during parity testing.
        torch.backends.mha.set_fastpath_enabled(False)
        torch.backends.cuda.enable_flash_sdp(False)
        torch.backends.cuda.enable_mem_efficient_sdp(False)
        torch.backends.cuda.enable_cudnn_sdp(False)
        torch.backends.cuda.enable_math_sdp(True)
    return restore(torch, np).to(device)


def load_run(directory, np, target_band="band_bonus"):
    """Validate a complete four-seat trajectory after loading the reference model."""
    from tokens import Run
    run = Run(str(directory), obs=False)
    require(run.meta.get("lay") == 144 and run.tp is not None and run.tmu is not None
            and run.tmf is not None and run.ly is not None, "Missing 0.4.0 inputs")
    require(run.raw["DYN"] == 92 and run.koff[-1] == run.K and len(run.lg) == run.K
            and all(len(v) == run.N for v in (run.kc, run.a, run.logp, run.value)) and (run.kc > 0).all(),
            "Inconsistent dimensions")
    require((directory/"cd.f16").stat().st_size == run.K*92*2, "Missing dynamics. Disable SH_LITE.")
    run.cd = np.fromfile(directory/"cd.f16","<f2").reshape(run.K,92)
    run.cY = np.fromfile(directory/"cY.u8","u1").reshape(run.K)
    seeds, target = {}, np.zeros(run.N, bool)
    cursor = 0
    for g in run.games:
        co = g["real"]["coop"]
        require(not g["err"] and co["mode"] == "mode_multi_abyss" and g["n"] > 0 and g["start"] == cursor,
                "Incorrect game order or mode")
        seats = seeds.setdefault(g["seed"], set())
        require(co["seat"] not in seats, "Duplicate seat")
        seats.add(co["seat"])
        target[cursor:cursor+g["n"]] = g["band"] == target_band
        cursor += g["n"]
    require(cursor == run.N and all(seats == set(range(4)) for seats in seeds.values()), "Incomplete match")
    ids = np.flatnonzero(run.kc > 1)
    require(len(ids) and target[ids].any() and np.all((run.a[ids] >= 0) & (run.a[ids] < run.kc[ids])),
            "No requested seat decisions or invalid actions")
    return run, ids, target


def verify_choices(run, ids, np):
    """Check every recorded choice against its own legal candidates, including ties."""
    for step in ids:
        scores = run.lg[run.koff[step]:run.koff[step+1]]
        require(np.isfinite(scores).all() and run.a[step] == scores.argmax(),
                "Non-greedy action in a greedy rollout")
    return len(ids)


def audit(directory, device):
    import numpy as np
    import torch
    net = reference_model(device, torch, np)
    run, ids, bonus = load_run(directory, np)
    mode = json.loads((directory/"plan.json").read_bytes())["args"][6]
    require(mode in ("0", "1"), "Unknown action selection mode")
    greedy_steps = verify_choices(run, ids, np) if mode == "1" else 0
    variants = {"full":(), "noTeam":("tmu","tmf"), "noPool":("tp",),
                "noLayoutOrSwap":("ly","lyk"), "noPoolLayoutSwap":("tp","ly","lyk")}
    diffs = {k:dict(all=0,bonus=0) for k in variants}
    errors = np.zeros(3)
    examples = []
    best = None
    with torch.no_grad():
        for start in range(0,len(ids),32):
            ix = ids[start:start+32]
            data, ci, cm = batch(run,ix,device,np,torch)
            expected = np.where(cm,run.lg[ci],-np.inf)
            for key,omit in variants.items():
                scores, value = net({k:v for k,v in data.items() if k not in omit})
                got = scores.cpu().numpy()
                require(np.isfinite(got[cm]).all(), "Nonfinite action score")
                if key == "full":
                    best = got.argmax(1)
                    lp = scores.log_softmax(1).cpu().numpy()[np.arange(len(ix)),run.a[ix]]
                    err = [np.abs(got[cm]-expected[cm]).max(),np.abs(lp-run.logp[ix]).max(),
                           np.abs(value.cpu().numpy().reshape(-1)-run.value[ix]).max()]
                    errors = np.maximum(errors,err)
                changed = got.argmax(1) != (expected.argmax(1) if key == "full" else best)
                diffs[key]["all"] += int(changed.sum())
                diffs[key]["bonus"] += int(changed[bonus[ix]].sum())
                if key == "full":
                    for j in np.flatnonzero(changed):
                        if len(examples) >= 5:
                            break
                        pick, actual = int(expected[j].argmax()), int(best[j])
                        examples.append(dict(step=int(ix[j]), expected=pick, got=actual,
                                             gap=float(expected[j,pick]-expected[j,actual])))

    # A backward pass on a single minibatch checks trainability. No optimizer,
    # checkpoint or claim about reward improvement follows from this probe.
    for name, p in net.named_parameters():
        p.requires_grad_(name.startswith(("qmlp.","qln.","out.","ctemb.","ldyn.","xattn.")))
    head = [p for p in net.parameters() if p.requires_grad]
    steps = ids[bonus[ids]][:32]
    x, _, _ = batch(run,steps,device,np,torch)
    scores, _ = net(x)
    loss = torch.nn.functional.cross_entropy(scores, torch.tensor(run.a[steps],dtype=torch.long,device=device))
    loss.backward()
    norm = float(torch.nn.utils.clip_grad_norm_(head, float("inf"), error_if_nonfinite=True))
    passed = bool(np.isfinite(errors).all() and max(errors) < .002 and diffs["full"]["all"] == 0 and norm > 0)
    return dict(passed=passed, greedy=mode == "1", greedySteps=greedy_steps,
                matches=len(run.games)//4, seats=len(run.games), steps=run.N, candidates=run.K,
                decisions=len(ids), bonusDecisions=int(bonus[ids].sum()), scored=int(run.kc[ids].sum()),
                layoutSteps=int((run.ct[run.koff[ids]] == 14).sum()), swapSteps=int((run.ct[run.koff[ids]] == 15).sum()),
                maxAbs=dict(zip(("score","logp","value"),errors.tolist())), top1Changes=diffs, mismatches=examples,
                weights=EXPECTED[WEIGHTS.name], parameters=sum(p.numel() for p in net.parameters()),
                gradientParameters=sum(p.numel() for p in head), gradientNorm=norm, gradientBatch=len(steps),
                device=device, torchVersion=str(torch.__version__), optimizerSteps=0, deviceInputs=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--device", choices=("cpu","cuda"), default="cpu")
    parser.add_argument("--collect", type=int, metavar="GAMES", help="Generate samples in a new folder")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--greedy", action="store_true", help="Collect top-scoring decisions for evaluation only")
    args = parser.parse_args()
    if args.collect is not None:
        collect(args.directory.resolve(),args.collect,args.seed,greedy=args.greedy)
    elif args.seed is not None or args.greedy:
        parser.error("--seed and --greedy need --collect")
    report = audit(args.directory.resolve(),args.device)
    print(json.dumps(report,allow_nan=False,indent=2))
    raise SystemExit(0 if report["passed"] else 1)
