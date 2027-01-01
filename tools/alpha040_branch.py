"""Diagnose changed greedy choices in four-seat offline matches.

Replay both masked policies on the same seed. Exchange just one choice,
retaining the original model on all other decisions. Outputs are diagnostic
and cannot count toward a benchmark or be used as on-policy samples.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch_build import build
from alpha040_lineups import CONFIG, ENGINE, digest, read, ref, require

ARMS = ("base", "candidate")
KEY = "ARK_OFFLINE_BRANCH"


def save(path, record):
    with path.open("x", encoding="utf8") as f:
        json.dump(record, f, ensure_ascii=False, allow_nan=False, indent=2)


def team(rows, seed):
    match = sorted((r for r in rows if r["seed"] == seed), key=lambda r:r["real"]["coop"]["seat"])
    require(len(match) == 4 and [g["real"]["coop"]["seat"] for g in match] == [0, 1, 2, 3]
            and all(not g["err"] and g["real"]["coop"]["mode"] == "mode_multi_abyss" for g in match)
            and [g["band"] for g in match].count("band_bonus") == 1, "Invalid team or mode")
    votes = {tuple(g["real"][k] for k in ("win","hid","hcl")) for g in match}
    require(len(votes) == 1, "Inconsistent team outcome")
    result = votes.pop()
    require(all(type(v) is bool for v in result) and result[0] >= result[1] >= result[2], "Invalid outcome")
    return match, dict(zip(("win","hid","hcl"), result))


def selection(actions, best, target, plan):
    changed = [i for i,(a,b) in enumerate(zip(actions,best)) if a != b]
    require(len(actions) == len(best), "Missing action")
    if not target or plan is None:
        require(not changed, "Unexpected intervention")
        return
    j = plan["step"]
    require(changed == [j] and best[j] == plan["expected"] and actions[j] == plan["alternative"],
            "Missing, repeated or wrong intervention")


def setting(folder, arm, seed):
    manifest = read(folder/"pair.json")
    require(manifest.get("greedy") is True and manifest["seed"] <= seed < manifest["seed"]+manifest["games"]
            and manifest["teacher"] == ref.EXPECTED[ref.WEIGHTS.name], "Wrong block or teacher")
    model = (folder/arm).resolve()
    require(digest(model) == manifest["models"][arm] and
            digest(Path(str(model)+".json")) == ref.EXPECTED[ref.WEIGHTS.name+".json"], "Changed seat policy")
    plan = read(folder/(arm+"-run")/"plan.json")
    cfg = read(CONFIG)
    env = cfg["environment"]
    if "cohort" in manifest:
        cohort = manifest["cohort"]
        require(cohort in ref.COHORTS and arm == "base" and manifest.get("diagnostic") is True,
                "Unexpected training cohort")
        env["ECON_COOP_BANDS"] = ref.COHORTS[cohort]
    runtime = ref.ROOT/".runtime"
    env.update({key:str(runtime/name) for key,name in cfg["files"].items()})
    env["ECON_COOP_NETS"] = "band_bonus=" + str(model)
    require(plan["engine"] == digest(ENGINE) and plan["settings"] == env and plan["models"] == ref.EXPECTED
            and plan["args"][2:7] == ["policy",str(manifest["games"]),str(manifest["seed"]),str(ref.WEIGHTS),"1"],
            "Original engine, seed range or input settings differ")
    return env


def simulate(engine, folder, output, seed, arm, plan, *, paired_label=False):
    if paired_label:
        require(plan and arm == "base" and read(folder.parent/"config.json").get("purpose") ==
                "preference-training-only", "Interventions need a separate data collection plan")
    settings = setting(folder, arm, seed)
    target = output/str(seed)/(arm if plan is None else f"{arm}-at-{plan['step']}")
    target.mkdir(parents=True, exist_ok=False)
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("SH_","ECON_","SP_","UPEVAL_",KEY))}
    settings[KEY] = json.dumps({} if plan is None else {seed:plan}, separators=(",",":"))
    args = [str(engine), str(target), "policy", "1", str(seed), str(ref.WEIGHTS), "1", "1"]
    # No intervention is an on-policy sample. Only separately planned pairs
    # may supply their outcome difference to the preference estimator.
    save(target/"plan.json", dict(offline=True, deviceInputs=0, trainingEligible=False,
                                  pairedOutcomeOnly=paired_label,
                                  engine=digest(engine), args=args, settings=settings))
    with (target/"engine.log").open("xb") as f:
        subprocess.run(args, cwd=ENGINE.parents[3], env={**env, **settings}, stdout=f,
                       stderr=subprocess.STDOUT, check=True, timeout=180)
    log = (target/"engine.log").read_bytes().splitlines()
    status = json.loads(log[-1])
    require(status["games"] == 4 and not status["errors"] and not status["gen"]["fallback"]
            and status["gen"]["applied"] > 0 and not status["gen"]["errors"], "Simulation or layout error")
    receipts = [json.loads(s[11:]) for s in log if s.startswith(b"ARK_BRANCH ")]
    require(len(receipts) == int(bool(plan)), "Unexpected branch count")
    if receipts:
        expected = dict(plan, seed=seed, band="band_bonus")
        require(all(receipts[0].get(k)==v for k,v in expected.items()), "Unmatched branch receipt")
    return target, receipts


def repeat_selection(actions, best, changes):
    """Verify all overrides of one seat in one offline game, including their order."""
    require(len(actions) == len(best), "Missing choice")
    observed = [(i, a, b) for i, (a, b) in enumerate(zip(best, actions)) if a != b]
    require(all(type(v) is int and v >= 0 for row in changes for v in row)
            and observed == list(changes), "Incorrect sustained intervention")


def timeline(folder, games, plan=None, *, changes=None):
    """Use native half precision tensors. Compare every input and its candidate ordering."""
    import numpy as np
    data = read(folder/"tok.json")
    def load(file, dtype):
        return np.memmap(folder/file, dtype, mode="r")
    def offsets(lengths):
        return np.r_[0, lengths.cumsum(dtype=np.int64)]
    n = data["N"]
    ks, ts = offsets(load("kc.i32","<i4")), offsets(load("tn.u8","u1"))
    require(len(ks) == len(ts) == n+1 and n == sum(g["n"] for g in games)
            and ks[-1] == data["K"] and ts[-1] == data["T"], "Invalid tensor lengths")
    off = {"t":ts, "c":ks, "s":np.arange(n+1), "l":offsets(load("ct.u8","u1") >= 14)[ks]}
    inputs = []
    for axis, keys in (("t","ti.i16 tf.f16"), ("c","ct.u8 cA.u16 cB.u16 cI.u16 cY.u8 cp.i16 cd.f16"),
                       ("l","ly.f16"), ("s","tmu.i16 tmf.f16"), ("t","tp.f16"), ("s","round.i16")):
        for key in keys.split():
            length = off[axis][-1]
            if not length:
                require((folder/key).stat().st_size == 0, "Unexpected layout data")
                continue
            inputs.append((off[axis],load(key,"u1").reshape(length,-1)))
    chosen, scores, rounds = load("a.i16","<i2"),load("lg.f32","<f4"),load("round.i16","<i2")
    require(len(chosen) == len(rounds) == n and len(scores) == ks[-1]
            and np.isfinite(scores).all() and (np.diff(ks)>0).all(), "Incomplete logits")
    require(changes is None or (plan is None and len(games) == 4
            and sum(g['band'] == 'band_bonus' for g in games) == 1), 'Expected one controlled seat')
    focus = []
    for game in games:
        target = game["band"] == "band_bonus"
        actions, best = [], []
        for i in range(game["start"],game["start"]+game["n"]):
            low, high = ks[i:i+2]
            k = int(chosen[i])
            logits = scores[low:high]
            require(0 <= k < len(logits), "Illegal candidate")
            actions.append(k)
            best.append(int(logits.argmax()))
            if target:
                sha = hashlib.sha256()
                for offset, tensor in inputs:
                    sha.update(tensor[offset[i]:offset[i+1]])
                focus.append(dict(view=sha.hexdigest(), action=k, count=len(logits),
                                  round=int(rounds[i]), logits=hashlib.sha256(logits).hexdigest()))
        if target and changes is not None:
            repeat_selection(actions, best, changes)
        else:
            selection(actions,best,target,plan)
    return focus


def outcome(real):
    # Runtime of the layout and swap solver varies even for identical choices.
    return {k:[{t:v for t,v in row.items() if t != "ms"} for row in rows]
            if k in ("lc","sw") else rows for k,rows in real.items()}


def control(folder, target, arm, seed, games):
    """Compare the engine copy with archived unpatched rollouts for ALL four seats."""
    source = folder/(arm+"-run")
    old, _ = team(read(source/"games.json")["games"],seed)
    with ZipFile(source/"evaluation-tensors.zip") as z:
        for field,width,index,length in (("a.i16",2,"start","n"),("round.i16",2,"start","n"),
                                         ("kc.i32",4,"start","n"),("lg.f32",4,"kstart","k")):
            previous, current = z.read(field), (target/field).read_bytes()
            for a,b in zip(old,games):
                require(a[length] == b[length] and a["band"] == b["band"]
                        and outcome(a["real"]) == outcome(b["real"]) and a["hardBan"] == b["hardBan"],
                        "Control match differs from archive")
                def part(data, row):
                    start = row[index] * width
                    return data[start:start+row[length]*width]
                require(part(previous,a) == part(current,b), "Control drift in "+field)


def choice(left, right, step):
    require(type(step) is int and 0 <= step < min(len(left),len(right)), "Missing decision")
    x,y = left[step],right[step]
    require(x["view"] == y["view"] and x["count"] == y["count"] and x["round"] == y["round"]
            and x["action"] != y["action"], "Distinct choices on the same observation required")
    return dict(step=step, round=x["round"], count=x["count"], expected=x["action"], alternative=y["action"])


def run_case(engine, folder, out, seed, extra=()):
    controls, lines, original = {}, {}, {}
    for arm in ARMS:
        target, _ = simulate(engine,folder,out,seed,arm,None)
        games, original[arm] = team(read(target/"games.json")["games"], seed)
        control(folder,target,arm,seed,games)
        controls[arm] = [(g["band"],g["hardBan"]) for g in games]
        lines[arm] = timeline(target,games)
    require(controls["base"] == controls["candidate"], "Changed team")
    pairs = list(zip(lines["base"], lines["candidate"]))
    first = next((i for i,(a,b) in enumerate(pairs) if a["action"] != b["action"]), None)
    require(first is not None and all(a["view"] == b["view"] for a,b in pairs[:first+1]),
            "No matched first difference")
    changed = []
    for step in [first,*extra]:
        for arm, other in (ARMS, ARMS[::-1]):
            plan = choice(lines[arm],lines[other],step)
            target, receipts = simulate(engine,folder,out,seed,arm,plan)
            games, result = team(read(target/"games.json")["games"],seed)
            require(controls[arm] == [(g["band"],g["hardBan"]) for g in games], "Changed seat or ban")
            branch = timeline(target,games,plan)
            prev = lines[arm]
            require(branch[:step] == prev[:step] and branch[step] == dict(prev[step],action=plan["alternative"]),
                    "Intervention changed the prefix or policy")
            receipt = receipts[0]
            changed.append(dict(arm=arm, step=step, round=plan["round"], view=branch[step]["view"],
                                before=json.loads(receipt["original"]), after=json.loads(receipt["appliedChoice"]),
                                result=result))
    return dict(seed=seed, original=original, first=first, changed=changed)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path,help="Greedy alpha040_pair block with evaluation-tensors.zip in both runs")
    cli.add_argument("output",type=Path)
    cli.add_argument("seed",type=int)
    cli.add_argument("--extra",type=int,nargs="*",default=[],help="Additional steps where the observations match again")
    args=cli.parse_args()
    for file in ref.EXPECTED:
        ref.read_verified((ref.SOURCE if file.endswith(".py") else ref.WEIGHTS.parent)/file)
    result=run_case(build(), args.source.resolve(), args.output.resolve(), args.seed, args.extra)
    save(args.output/str(args.seed)/"results.json", dict(offline=True, verifiedLive=False, deviceInputs=0,
                                                      trainingEligible=False, **result))
    print(json.dumps(result))


if __name__=="__main__":
    main()
