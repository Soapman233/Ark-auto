"""One on-policy, clipped Monte Carlo policy update per Rust co-op seat.

Only the last action scoring block is trainable. The model never sees the
terminal proxy in its observations. No holdout file is opened by this program.
"""
from argparse import ArgumentParser
import copy
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_lineups import PARTIES, CATALOG, CONFIG, ENGINE, RUNTIME, bands, checked, digest, read, styles
import alpha040_rollout as ref
from alpha040_rollout import require

BATCH = 48
EPOCHS = 2
LR = 0.00006
CLIP = 0.15
PENALTY = 0.04
VOCAB = RUNTIME/"alpha040/training/econ/versions/v3_1_1/full/vocab.json"
CHESS = RUNTIME/read(CONFIG)["files"]["SH_DATA_DIR"]/"chess.json"


def core_ids(catalog):
    chess = read(CHESS)
    ids = {}
    for i, key in enumerate(read(VOCAB)["chess"], 1):
        piece = chess.get(key, {})
        if piece and not piece["isDiy"]:
            ids.setdefault(piece["name"], []).append((i, piece["baseId"], piece["isGolden"]))
    result = {}
    for name in {name for style in catalog.values() for name in style["core"]}:
        pair = ids.get(name, [])
        require(len(pair) == 2 and len({v[1] for v in pair}) == 1
                and {v[2] for v in pair} == {False,True}, "Ambiguous core "+name)
        result.update({v[0]:name for v in pair})
    return result


def proxy(style, game, board):
    """End bonds and R14 visible units are proxies, not proof of a complete build."""
    real = game["real"]
    bonds = {k:(tier, layers) for k,tier,layers in real["bonds"] if tier > 0}
    active = style["main"] in bonds
    core = sorted(set(board).intersection(style["core"]))
    support = sum(k in bonds for k in style["support"]) / max(1,len(style["support"]))
    level = style["holdLevel"]
    levels = {row[0]:row[2] for row in real["lp"]}
    hold = float(bool(level) and levels.get(4) == level)
    core_share = len(core)/len(style["core"])
    alignment = .45*active + .35*core_share + .20*support
    if level:
        alignment = .90*alignment + .10*hold
    if style["id"] == "meter":
        layers = lambda k:bonds.get(k,(0,0))[1]
        alignment = .50*alignment + .25*min(1,layers("investShip")/100) + .25*min(1,layers("miraShip")/328)
    coop = real["coop"]
    dmg = min(1, max(0, (coop["faDmg"]+coop["hcDmg"])/2))
    result = 1.0*real["win"] + .30*real["hid"] + 1.0*real["hcl"]
    reward = result + .60*dmg + .65*alignment
    return dict(seed=game["seed"], reward=reward, win=real["win"], hidden=real["hid"],
                cleared=real["hcl"], contribution=dmg, alignment=alignment,
                active=active, core=core, coreShare=core_share, level4=levels.get(4))


def visible(run, game, lookup, np):
    """Last pre-decision token set of R14. Ignore hand, overflow and DIY slots."""
    start, n = game["start"], game["n"]
    pos = np.flatnonzero(run.round[start:start+n] == 14)
    if not len(pos):
        return []
    end = start + int(pos[-1])
    ti = run.ti[run.toff[end]:run.toff[end+1]]
    return [lookup[int(x[1])] for x in ti if x[0] == 1 and x[11] == 1 and int(x[1]) in lookup]


def validate(directory, party):
    plan = read(directory/"plan.json")
    done = read(directory/"completed.json")
    require(plan["party"] == party and plan["phase"] == "train" and plan["policies"] == {}
            and plan["settings"]["ECON_COOP_BANDS"] == ",".join(bands(party))
            and "ECON_COOP_NETS" not in plan["settings"] and plan["engine"] == digest(ENGINE)
            and plan["catalog"] == digest(CATALOG) and plan["config"] == digest(CONFIG)
            and plan["args"][5:7] == [str(ref.WEIGHTS),"0"] and plan["count"] >= 2,
            "Bad training split")
    require(done["eligible"] and done["offline"] and done["deviceInputs"] == 0
            and done["gamesHash"] == digest(directory/"games.json"), "Failed or incomplete rollouts")
    checked(read(directory/"games.json")["games"],party,plan["seed"],plan["count"])
    return plan


def fit(net, run, style, lookup, rng, device, torch, np):
    games = [g for g in run.games if g["band"] == style["commander"]]
    rows = [proxy(style, g, visible(run, g, lookup, np)) for g in games]
    returns = np.asarray([r["reward"] for r in rows])
    require(len(returns) > 1 and np.isfinite(returns).all() and returns.std() > 1e-6, "No return signal")
    # Same-seat leave-one-out baseline. Each trajectory gets equal total weight.
    baseline = (returns.sum()-returns)/(len(returns)-1)
    adv = ((returns-baseline)/max(.2,returns.std())).clip(-3,3)
    weight = np.zeros(run.N, np.float32)
    benefits = np.zeros(run.N, np.float32)
    for g, value in zip(games,adv):
        sl = slice(g["start"],g["start"]+g["n"])
        count = int((run.kc[sl]>1).sum())
        require(count > 0,"Seat made no choices")
        weight[sl] = 1/count
        benefits[sl] = value
    ids = np.flatnonzero((weight>0)&(run.kc>1))
    weight *= len(ids)/len(games)
    head = copy.deepcopy(net.out).requires_grad_(True)
    optimizer = torch.optim.Adam(head.parameters(), lr=LR)
    cached, captured = [], []
    handle = net.out.register_forward_pre_hook(lambda layer,args: captured.append(args[0]))
    max_error, flips = 0., 0
    try:
        with torch.no_grad():
            for ix in np.array_split(rng.permutation(ids), (len(ids)+BATCH-1)//BATCH):
                data, ci, cm = ref.batch(run, ix, device, np, torch)
                orig, _ = net(data)
                z = captured.pop()
                # Preserve layout and swap biases and padded masks outside out().
                offset = orig - net.out(z).squeeze(-1)
                captured.clear()
                old = torch.as_tensor(np.where(cm,run.lg[ci],-1e9), device=device)
                actions = torch.as_tensor(run.a[ix], device=device, dtype=torch.long)[:,None]
                lp = torch.as_tensor(run.logp[ix],device=device)
                diff = (orig.log_softmax(1).gather(1,actions)[:,0]-lp).abs().max().item()
                err = (orig-old).abs().max().item()
                require(diff < .002 and err < .002, "Rust/PyTorch policy mismatch")
                max_error = max(max_error,diff,err)
                flips += int((old.argmax(1)!=orig.argmax(1)).sum())
                cached.append((z,offset,old,actions,lp,torch.as_tensor(benefits[ix],device=device),
                               torch.as_tensor(weight[ix],device=device)))
    finally:
        handle.remove()
    losses = []
    for _ in range(EPOCHS):
        for ix in rng.permutation(len(cached)):
            z,offset,old,a,lp,advantages,w = cached[ix]
            scores = head(z).squeeze(-1)+offset
            new = scores.log_softmax(1)
            ratio = (new.gather(1,a)[:,0]-lp).exp()
            gain = torch.minimum(ratio*advantages,ratio.clamp(1-CLIP,1+CLIP)*advantages)
            kl = (old.softmax(1)*(old.log_softmax(1)-new)).sum(1)
            loss = ((-gain + PENALTY*kl)*w).mean()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(head.parameters(), .5, error_if_nonfinite=True)
            optimizer.step()
            losses.append(float(loss.detach()))
    n_changed, total_kl = 0, 0.
    with torch.no_grad():
        for z,offset,old,*_ in cached:
            scores = head(z).squeeze(-1)+offset
            total_kl += float((old.softmax(1)*(old.log_softmax(1)-scores.log_softmax(1))).sum())
            n_changed += int((old.argmax(1)!=scores.argmax(1)).sum())
    require(np.isfinite(losses).all() and np.isfinite(total_kl), "Nonfinite result")
    info = dict(matches=len(rows), decisions=len(ids), trainRows=rows, updates=len(losses),
                rustMaxError=max_error, rustArgmaxDifferences=flips, changedTop=n_changed,
                trainKL=total_kl/len(ids), trainable=sum(p.numel() for p in head.parameters()))
    return head,info


def save(net, head, output, np):
    spec = ref.read_verified(Path(str(ref.WEIGHTS)+".json"))
    model = copy.deepcopy(net)
    model.out.load_state_dict(head.state_dict(),strict=True)
    state = model.state_dict()
    raw = b"".join(state[n].cpu().numpy().astype("<f4").tobytes() for n,_ in json.loads(spec)["tensors"])
    base = ref.read_verified(ref.WEIGHTS)
    require(len(raw)==len(base) and raw!=base and np.isfinite(np.frombuffer(raw,"<f4")).all(),
            "Bad policy export")
    output.write_bytes(raw)
    output.with_suffix(".json").write_bytes(spec)
    return digest(output)


def experiment(root, parties, device):
    import numpy as np
    import torch
    catalog = styles()
    lookup = core_ids(catalog)
    net = ref.reference_model(device,torch,np).requires_grad_(False)
    for party in parties:
        start = time.perf_counter()
        directory = root/party/"train"
        plan = validate(directory,party)
        run, _, _ = ref.load_run(directory,np,target_band=bands(party)[0])
        dest = root/party/"model"
        dest.mkdir(exist_ok=False)
        info = dict(offline=True, deviceInputs=0, verifiedLive=False, party=party, seed=plan["seed"],
                    training=digest(directory/"games.json"), source=digest(Path(__file__)),
                    engine=plan["engine"], teacher=digest(ref.WEIGHTS), catalog=digest(CATALOG),
                    vocab=digest(VOCAB), chess=digest(CHESS), device=device,
                    epochs=EPOCHS, learningRate=LR, clip=CLIP, penalty=PENALTY, batch=BATCH, models={})
        for seat,sid in enumerate(PARTIES[party]):
            if sid is None:
                continue
            seed = plan["seed"]+seat
            torch.manual_seed(seed)
            head, res = fit(net,run,catalog[sid],lookup,np.random.default_rng(seed),device,torch,np)
            res.update(sha256=save(net,head,dest/sid,np), shuffleSeed=seed, seat=seat)
            info["models"][sid] = res
            print(party,sid,res["decisions"],res["updates"],res["changedTop"],res["trainKL"],flush=True)
        info["seconds"] = time.perf_counter()-start
        (dest/"result.json").write_text(json.dumps(info,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("parties",nargs="+",choices=PARTIES)
    parser.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    experiment(**vars(parser.parse_args()))
