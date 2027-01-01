"""Reconstruct all four seats' logits and score a pinned, complete match campaign."""
from argparse import ArgumentParser
from collections import Counter
from copy import deepcopy
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_rollout as ref
from alpha040_branch import save, team
from alpha040_distill import HEAD, missing
from alpha040_lineups import CONFIG, ENGINE, digest, read, require, styles
from alpha040_pair import BLOCK, combine
from alpha040_ppo import VOCAB, core_ids, visible
from ark_pair_audit import BASE_MODEL, check_log, match, trajectory
from ark_pair_match import ARMS, SIZE


def schedule(plan):
    groups = plan["blocks"]
    require(len(groups) == len(ref.COHORTS) and type(groups[0]["start"]) is int, "Incomplete campaign")
    first = groups[0]["start"]
    match(groups, [dict(cohort=cohort, start=first+SIZE*i, games=SIZE)
                   for i,cohort in enumerate(ref.COHORTS)], "Wrong roster, order or seed")
    require(plan["primary"] == "hcl" and plan["reference"] == "full" and plan["learner"] == "band_bonus"
            and plan["offline"] is True and plan["greedy"] is True and plan["deviceInputs"] == 0
            and not plan["verifiedLive"] and not plan["deployed"] and plan["rosters"] == ref.COHORTS
            and set(plan["models"]) == set(ARMS) and len(set(plan["models"].values())) == len(ARMS)
            and plan["models"]["full"] == ref.EXPECTED[ref.WEIGHTS.name]
            and plan["models"]["base"] == BASE_MODEL, "Changed comparison target")
    return groups


def first_change(a,b):
    """Only compare actions while the states, legal sets and ordering still agree."""
    for step,(x,y) in enumerate(zip(a,b)):
        require(all(x[k] == y[k] for k in ("view","round","count")), "Unexplained view drift")
        if x["action"] != y["action"]:
            return dict(step=step, round=x["round"], before=x["action"], after=y["action"],
                        fromKind=x["kind"], toKind=y["kind"], view=x["view"])
    require(len(a) == len(b), "Unexplained rollout length drift")


def restore(model, teacher, np, torch):
    raw = model.read_bytes()
    original = ref.read_verified(ref.WEIGHTS)
    spec = ref.read_verified(Path(str(ref.WEIGHTS)+".json"))
    require(Path(str(model)+".json").read_bytes() == spec, "Policy layout changed")
    network = deepcopy(teacher)
    offset, state = 0, network.state_dict()
    for name,shape in json.loads(spec)["tensors"]:
        end = offset+4*math.prod(shape)
        if name in BLOCK:
            require(raw[offset:end] == bytes(end-offset), "Teammate projection not masked")
        elif not name.startswith(HEAD):
            require(original[offset:end] == raw[offset:end], "Frozen parameter changed")
        state[name] = torch.from_numpy(np.frombuffer(raw[offset:end],"<f4").reshape(shape).copy())
        offset = end
    require(offset == len(raw), "Unexpected model size")
    network.load_state_dict(state,strict=True)
    return network


def check_scores(folder, network, teacher, torch, np, device):
    run, ids, focus = ref.load_run(folder,np)
    n = ref.verify_choices(run,ids,np)
    largest = 0.
    with torch.no_grad():
        for own in (False,True):
            positions = ids[focus[ids] == own]
            for j in range(0,len(positions),64):
                data, ci, mask = ref.batch(run,positions[j:j+64],device,np,torch)
                logits,_ = network(missing(data)) if own and network is not teacher else teacher(data)
                gap = np.abs(logits.cpu().numpy()[mask]-run.lg[ci][mask]).max()
                require(np.isfinite(gap) and gap < .002, "Recomputed logits differ")
                largest = max(largest,float(gap))
    return dict(decisions=n,greedySteps=n,bonus=int(focus[ids].sum()),maxError=largest)


def formation(run, game, lookup, bond, np):
    """Last pre-decision R14 snapshot. This does not certify final board placement."""
    left = game["start"]
    positions = np.flatnonzero(run.round[left:left+game["n"]] == 14)
    if not len(positions):
        return None
    i = left+int(positions[-1])
    lo,hi = run.toff[i:i+2]
    tokens = run.ti[lo:hi]
    flag = run.tf[lo:hi,1][(tokens[:,0] == 3) & (tokens[:,1] == bond)]
    require(len(flag)==1 and flag[0] in (0,1), "Missing activation token")
    names = sorted(set(visible(run,game,lookup,np)))
    return dict(cores=names,active=bool(flag[0]),formed=bool(flag[0]) and len(names)>=2,
                lastKind=int(run.ct[run.koff[i]+run.a[i]]), choice=int(run.a[i]))


def block(root, group, plan, nets, np, torch, device, lookup, bond, *, arms=ARMS):
    checks, matches, traces = {}, {}, {}
    name, start = group["cohort"], group["start"]
    seeds = range(start,start+SIZE)
    bands = ref.COHORTS[name].split(",")
    require(set(arms)==set(plan["models"]) and arms[-1]=="candidate", "Missing or misordered arms")
    for arm in arms:
        folder = root/group.get("id",name)/arm
        model = ref.WEIGHTS if arm == "full" else root/arm
        cfg = read(CONFIG)
        env = cfg["environment"]
        env.update({k:str(ref.ROOT/".runtime"/v) for k,v in cfg["files"].items()})
        env.update(ECON_COOP_BANDS=ref.COHORTS[name], ECON_COOP_NETS="band_bonus="+str(model))
        if plan.get("dumpBoard") is True:
            env["SH_PREP_DUMP"] = str(folder/"boards.jsonl")
        args = [str(ENGINE),str(folder),"policy",str(SIZE),str(start),str(ref.WEIGHTS),"1","2"]
        match(read(folder/"plan.json"),dict(args=args,settings=env,models=ref.EXPECTED,
              engine=plan["engine"]), "Altered rollout")
        check_log(folder,SIZE)
        run, sections = trajectory(folder,seeds,bands,np)
        checks[arm] = check_scores(folder,nets[arm],nets["full"],torch,np,device)
        matches[arm], traces[arm] = {}, {}
        for s in seeds:
            game, trace = sections[s]
            seats, outcome = team(run.games,s)
            matches[arm][str(s)] = dict(outcome,bands=[g["band"] for g in seats],
                    bans=[g["hardBan"] for g in seats],r14=formation(run,game,lookup,bond,np))
            for i,row in enumerate(trace,game["start"]):
                row["kind"] = int(run.ct[run.koff[i]+run.a[i]])
            traces[arm][s] = trace
        print(name,arm,checks[arm],flush=True)
    deltas = {}
    for arm in arms[:-1]:
        changes = {}
        for s in seeds:
            old,new = (matches[a][str(s)] for a in (arm,"candidate"))
            require(old["bans"] == new["bans"], "Changed bans")
            different = first_change(traces[arm][s],traces["candidate"][s])
            require(different or old == new, "Unexplained outcome drift")
            if different:
                changes[str(s)] = different
        deltas[arm] = changes
    return dict(cohort=name, start=start, checks=checks, byMatch=matches, firstChange=deltas)


def summary(plan, rows, arm):
    require(arm in ARMS[:-1] and len(rows) == len(plan["blocks"]), "Incomplete campaign")
    groups = []
    for expected,item in zip(plan["blocks"],rows):
        require(item["cohort"] == expected["cohort"] and item["start"] == expected["start"], "Block drift")
        p = dict(teacher=plan["models"]["full"], student=plan["models"]["candidate"],
                 seed=item["start"], games=SIZE, greedy=True,
                 models=dict(base=plan["models"][arm],candidate=plan["models"]["candidate"]))
        def pair(key):
            return dict(base=item[key][arm],candidate=item[key]["candidate"])
        groups.append(dict(plan=p,checks=pair("checks"),byMatch=pair("byMatch")))
    scores = combine(groups)
    scores["changedGames"] = sum(len(r["firstChange"][arm]) for r in rows)
    return scores


def run(root, pin, output, device):
    import numpy as np
    import torch
    require(not output.exists() and digest(root/"frozen.json") == pin, "Expected a new report and pinned plan")
    plan = read(root/"frozen.json")
    groups = schedule(plan)
    require(digest(ENGINE) == plan["engine"] and digest(CONFIG) == plan["options"]
            and digest(Path(__file__).with_name("ark_pair_match.py")) == plan["runner"], "Changed engine or run code")
    catalog = styles()
    lookup = core_ids({"court":catalog["court"]})
    bond = read(VOCAB)["bonds"].index(catalog["court"]["main"])+1
    teacher = ref.reference_model(device,torch,np)
    nets = {"full":teacher}
    for arm in ARMS[1:]:
        require(digest(root/arm) == plan["models"][arm], "Model drift")
        nets[arm] = restore(root/arm, teacher, np, torch)
    rows = [block(root,g,plan,nets,np,torch,device,lookup,bond) for g in groups]
    results = {arm:summary(plan,rows,arm) for arm in ARMS[:-1]}
    r14 = {}
    for arm in ARMS:
        states = [m["r14"] for b in rows for m in b["byMatch"][arm].values() if m["r14"]]
        keep = [s for s in states if s["lastKind"] in (0,14) or s["lastKind"] == 15 and s["choice"] == 0]
        r14[arm] = dict(observed=len(states),eligible=len(keep),formed=sum(s["formed"] for s in keep),
                        four=sum(len(s["cores"])==4 for s in keep),
                        lastKinds=dict(Counter(s["lastKind"] for s in states)))
    save(output,dict(plan=pin,primary=plan["primary"],against=results,blocks=rows,
         offline=True,verifiedLive=False,deviceInputs=0,deployed=False,r14=r14))
    for arm,report in results.items():
        print(arm,report["changedGames"],report["scores"]["hcl"])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--pin",required=True)
    parser.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    args = parser.parse_args()
    run(args.root.resolve(),args.pin,args.output.resolve(),args.device)
