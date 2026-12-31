"""Verify saved policy scores in Rust trajectories and compare matched team outcomes."""
import argparse
import copy
import json
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_ppo import core_ids, proxy, validate, visible
from alpha040_lineups import (PARTIES, CONFIG, CATALOG, ENGINE, bands, checked, digest,
                              read, require, ref, styles)


def outcomes(games):
    data = {}
    for seed, group in games.items():
        scores = set()
        for g in group.values():
            triple = tuple(g["real"][k] for k in ("win","hid","hcl"))
            require(all(type(b) is bool for b in triple) and triple[0] >= triple[1] >= triple[2],
                    "Invalid team result")
            scores.add(triple)
        require(len(scores) == 1, "Team results disagree")
        data[seed] = scores.pop()
    return data


def compare(control, trial):
    require(set(control) == set(trial) and control, "Unmatched openings")
    result = {"matches":len(control)}
    for j, name in enumerate(("main","hidden","clear")):
        wins = sorted(s for s in control if trial[s][j] and not control[s][j])
        losses = sorted(s for s in control if control[s][j] and not trial[s][j])
        result[name] = dict(base=sum(r[j] for r in control.values()),trial=sum(r[j] for r in trial.values()),
                            gains=wins,losses=losses)
    return result


def restore_head(net, stem, np, torch):
    spec = ref.read_verified(Path(str(ref.WEIGHTS)+".json"))
    require(stem.with_suffix(".json").read_bytes() == spec,"Mismatched tensor schema")
    candidate, default = stem.read_bytes(), ref.read_verified(ref.WEIGHTS)
    require(candidate != default and len(candidate) == len(default), "Invalid weights")
    cursor, obj = 0, {}
    for key, shape in json.loads(spec)["tensors"]:
        end = cursor + math.prod(shape)*4
        if key.startswith("out."):
            values = np.frombuffer(candidate[cursor:end],"<f4").copy().reshape(shape)
            require(np.isfinite(values).all(), "Bad head")
            obj[key[4:]] = torch.from_numpy(values)
        else:
            require(candidate[cursor:end]==default[cursor:end], "Changed trunk")
        cursor = end
    require(cursor == len(candidate), "Incomplete export")
    model = copy.deepcopy(net)
    model.out.load_state_dict(obj, strict=True)
    return model


def prove(run, rows, model, teacher, device, np, torch):
    """A plan path alone is insufficient. Check every multi-option step."""
    ids = np.concatenate([np.arange(g["start"],g["start"]+g["n"]) for g in rows])
    ids = ids[run.kc[ids]>1]
    largest, logerr, changed, different = 0., 0., 0, 0
    with torch.no_grad():
        for i in range(0,len(ids),48):
            ix = ids[i:i+48]
            data,ci,cm = ref.batch(run,ix,device,np,torch)
            old,_ = teacher(data)
            got = model(data)[0] if model is not teacher else old
            expected = torch.as_tensor(np.where(cm,run.lg[ci],-1e9), device=device)
            actual = got.log_softmax(1).gather(1,torch.as_tensor(run.a[ix],device=device,dtype=torch.long)[:,None])
            lp = torch.as_tensor(run.logp[ix],device=device)
            err = float((got-expected).abs().max())
            diff = float((lp-actual[:,0]).abs().max())
            require(err < .002 and diff < .002, "Policy identity check failed")
            largest, logerr = max(largest,err), max(logerr,diff)
            changed += int((old.argmax(1)!=got.argmax(1)).sum())
            different += int(((old-expected).abs().amax(1)>.004).sum())
    require(len(ids)>0 and (model is teacher or different>0),"No score evidence")
    return dict(multi=len(ids), teacherTopDiff=changed, beyondTolerance=different,
                maxScoreError=largest,maxLogpError=logerr)


def analyze(root, device, isolated):
    import numpy as np
    import torch
    teacher = ref.reference_model(device,torch,np).requires_grad_(False)
    catalog = styles()
    lookup = core_ids(catalog)
    groups, base, trial, used, hashes = {}, {}, {}, set(), set()
    for party, ids in PARTIES.items():
        family = root/party
        plan = validate(family/"train",party)
        train_seeds = set(range(plan["seed"],plan["seed"]+plan["count"]))
        params = read(family/"model/result.json")
        require(params["training"] == digest(family/"train/games.json") and params["teacher"] == digest(ref.WEIGHTS)
                and set(params["models"]) == set(filter(None,ids)), "Unexpected update")
        learned = {}
        for sid,desc in params["models"].items():
            stem = family/"model"/sid
            require(desc["sha256"] == digest(stem) and desc["sha256"] not in hashes,"Repeated or changed head")
            hashes.add(desc["sha256"])
            learned[sid] = restore_head(teacher,stem,np,torch)

        def check_arm(folder, change):
            recipe, done = read(folder/"plan.json"),read(folder/"completed.json")
            switched = {catalog[s]["commander"]:params["models"][s]["sha256"] for s in change}
            settings = recipe["settings"].copy()
            netpaths = settings.pop("ECON_COOP_NETS",None)
            require(recipe["phase"] == ("trial" if change else "base") and recipe["party"] == party
                    and settings == plan["settings"] and recipe["policies"] == switched and
                    bool(netpaths) == bool(change) and recipe["engine"] == plan["engine"] == digest(ENGINE)
                    and recipe["catalog"] == digest(CATALOG) and recipe["config"] == digest(CONFIG)
                    and done["offline"] and done["deviceInputs"] == 0
                    and done["gamesHash"] == digest(folder/"games.json"), "Invalid arm")
            matches = checked(read(folder/"games.json")["games"],party,recipe["seed"],recipe["count"])
            result = outcomes(matches)
            run, _, _ = ref.load_run(folder,np,target_band=bands(party)[0])
            evidence = {}
            for seat,sid in enumerate(ids):
                rows = [match[seat] for match in matches.values()]
                if change and sid not in change and folder.parent.name == "isolated":
                    continue
                net = learned[sid] if sid in change else teacher
                score = prove(run,rows,net,teacher,device,np,torch)
                if sid:
                    observed = [proxy(catalog[sid],g,visible(run,g,lookup,np)) for g in rows]
                    score.update(active=sum(int(row["active"]) for row in observed),
                                 coreVisible=sum(int(bool(row["core"])) for row in observed),
                                 allCore=sum(int(row["coreShare"]==1) for row in observed),
                                 alignment=sum(row["alignment"] for row in observed)/len(observed))
                evidence[sid or "fixed"] = score
            return result, dict(eligible=done["eligible"],games=done["gamesHash"],seats=evidence,
                                fallback=done["stats"]["gen"]["fallback"])

        b, before = check_arm(family/"base",set())
        t, after = check_arm(family/"trial",set(learned))
        require(not train_seeds.intersection(b) and not used.intersection(train_seeds.union(b)),
                "Shared seed across splits")
        used.update(train_seeds.union(b))
        base.update(b)
        trial.update(t)
        comparison = compare(b,t)
        singles = {}
        if isolated:
            for sid in learned:
                single, result = check_arm(family/"isolated"/sid,{sid})
                singles[sid] = dict(pair=compare(b,single),**result)
        groups[party] = dict(base=before,trial=after,pair=comparison,isolated=singles)
        print(party,comparison["clear"],flush=True)
    combined = compare(base,trial)
    require(len(hashes)==len(catalog),"Candidate count")
    return dict(offline=True,verifiedLive=False,deviceInputs=0,deploy=False,
                teams=groups,models=len(hashes),overall=combined)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    ap.add_argument("--isolated",action="store_true")
    args = ap.parse_args()
    out = analyze(**vars(args))
    name = "paired-seats.json" if args.isolated else "paired.json"
    (args.root/name).write_text(json.dumps(out,indent=2)+"\n",encoding="utf8")
    print(out["overall"])
