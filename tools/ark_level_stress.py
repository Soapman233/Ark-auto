"""Post-hoc sensitivity on development data. Do not train or select a threshold here."""
from argparse import ArgumentParser
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_level_review import run, PREDICTIONS, require, digest, seal, trial
from ark_paired import paired

VERIFIED = "ff7b61ce5a4ac8aae3da08778ae490aeb718e96ab00c09c5e52bd311a5c77aea"
CLOCKS = (15000,30000,45000,60000,75000,85000,89000,89900)
CONFIDENCE = (.94,.95,.97,.99)


def scenario(rows,index,device,left,score):
    original,chosen,flips = [],[],[]
    feasible = last = overflow = fallback = 0
    for row in rows:
        seed = row["seed"]
        original.append(row["hcl"])
        if seed not in index:
            chosen.append(row["hcl"])
            continue
        t = index[seed]
        f = t["forecast"]
        v = trial.policy.scenario(device,left)
        v["scores"]["upgrade"] = score
        pick = trial.policy.choose(t["point"]["x"],f["value"],v)
        if left==89900 and score==.99:
            run.MATCH(pick,f["decisions"][device],"Frozen decision changed")
        arm = pick["arm"]
        if arm!=t["point"]["base"]:
            require(pick["feasible"] and pick["needMs"]<left and score>=.95,"Unexpected intervention")
            flips.append(seed)
        feasible += int(pick["feasible"])
        selected = row[arm]
        chosen.append(selected["hcl"])
        last += selected["last"]
        overflow += int(selected["overflow"])
        fallback += int(bool(selected["fallback"]))
    return dict(device=device,ms=left,upgradeScore=score,changed=flips,feasible=feasible,
                last=last,overflow=overflow,fallback=fallback,**paired(original,chosen))


def run_stress(base,save):
    root = base/trial.ROOT
    data = trial.read(root/"verified.json",VERIFIED)
    decisions = trial.read(root/"forecasts.json",PREDICTIONS)
    require(data["runner"]==digest(Path(__file__).with_name("ark_level_review.py"))
            and data["forecasts"]==PREDICTIONS and data["plan"]==decisions["plan"]==run.PLAN
            and data["independent"] is False and data["development"] is True,"Unexpected archive")
    model = trial.policy_for(base)
    index = {t["group"]["seed"]:t for t in decisions["tasks"]}
    require(len(data["rows"])==trial.SIZE and len(index)==189,"Missing samples")
    for t in index.values():
        run.MATCH(trial.experiment.forecast(model,t["point"]),t["forecast"],"Unbound model")
    results = [scenario(data["rows"],index,k,left,s)
               for k in ("pc","adb") for s in CONFIDENCE for left in CLOCKS]
    result = dict(**trial.FLAGS,archive=VERIFIED,runner=digest(Path(__file__)),sensitivity=True,
                  postHoc=True,promotion=False,results=results)
    print(seal(root/"stress.json",result,save))
    for r in results:
        if r["upgradeScore"]==.99 or r["ms"]==89900:
            print(r["device"],r["ms"],r["upgradeScore"],r["feasible"],len(r["changed"]),
                  r["candidate"],r["gains"],r["losses"],r["last"])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--save",action="store_true")
    args=cli.parse_args()
    run_stress(args.base.resolve(),args.save)
