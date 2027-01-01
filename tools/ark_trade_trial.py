"""Run named successor actions in an isolated, offline four-seat simulator.

Build the full action list from pre-sale inputs. Keep the two development
cohorts separate; do not select arms or filter samples based on results.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch as branch
from alpha040_lineups import digest, read, require
import ark_pair_audit as audit
import ark_hold_trial as hold
import ark_hold_value as old
import ark_followup_validate as development
import ark_trade_targets as targets
import ark_trade_expand as expansion
from ark_trade_build import build

DEV = "6e9c2d02b8dce1db7f477e74d0976b5510975e86ba8984b779c07383d6994fbe"
SPLITS = {"train":old.TRIAL, "development":DEV,
          "expanded":"d46f6ed9f837410a625b8efb0d89fe44f1f146655d0e5e496fea1ba6ab2c0818"}


def actions(state):
    result = {}
    if state is None:
        return result
    if state["field"] is not None:
        f = state["field"]
        require(f["uid"]==state["uid"] and f["id"]==state["code"] and state["zone"]==2,
                "Not the proposed hand unit")
        result["field"] = dict(kind="field", index=f["index"])
    for card in state["buy"]:
        slot = card["slot"]
        require(type(slot) is int and 0<=slot<8 and f"buy{slot}" not in result and
                card["id"]!=state["code"] and 0<card["price"]<=state["resale"]+state["gold"],
                "Duplicate or impossible purchase")
        result[f"buy{slot}"] = dict(kind="buy",slot=slot,id=card["id"],price=card["price"])
    return result


def freeze(source, selection, controls, split, engine):
    require(digest(controls/"frozen.json")==SPLITS[split], "Wrong control set")
    control = read(controls/"frozen.json")
    reference = hold.build(verify=True)
    baseline = hold.freeze(source,selection,reference)
    groups = baseline["groups"]
    if split=="development":
        groups = development.schedule(read(source/"config.json"))
    elif split=="expanded":
        audit.match(control,expansion.freeze(source,selection,reference),"Changed expanded controls")
        groups = control["groups"]
    audit.match(control["groups"],groups,"Changed source groups")
    require(control["engine"]==digest(reference) and control["trainingOnly"]==(split!="development"),
            "Different reference engine or split")
    book, cases = targets.catalog(),[]
    for g in groups:
        folder = controls/str(g["seed"])/"observe"
        invoke = hold.invocation if split=="train" else development.settings
        audit.match(read(folder/"plan.json"),invoke(reference,source,folder,control,g,"observe"),
                    "Unexpected base settings")
        state = targets.extract(folder,book=book)
        require(state is None or state["seed"]==g["seed"], "Different seed in features")
        cases.append(dict(**g,state=state,actions=actions(state)))
    return dict(offline=True,deviceInputs=0,deployed=False,onPolicy=False,verifiedLive=False,
                engine=digest(engine),source=SPLITS[split],split=split,trainingOnly=split!="development",
                runner=digest(Path(__file__)),extractor=digest(Path(targets.__file__)),cases=cases)


def invocation(engine, controls, folder, plan, case, key):
    source = controls/str(case["seed"])/"observe"
    spec = read(source/"plan.json")
    settings, args = spec["settings"], spec["args"]
    state = case["state"]
    command = {k:state[k] for k in ("seed","step","round","uid","code","expected")}
    command["target"] = case["actions"][key]
    del settings["ARK_HOLD_PLAN"]
    settings.update(ARK_TRADE=json.dumps(command,sort_keys=True),SH_PREP_DUMP=str(folder/"boards.jsonl"))
    args[0:2] = [str(engine),str(folder)]
    return dict(spec,engine=plan["engine"])


def collect(source, selection, controls, split, output, jobs):
    engine = build(verify=True)
    plan = freeze(source,selection,controls,split,engine)
    output.mkdir(parents=True,exist_ok=False)
    branch.save(output/"frozen.json",plan)
    queue = [(row,key) for row in plan["cases"] for key in row["actions"]]
    print("Frozen",digest(output/"frozen.json"),len(queue),flush=True)
    clean = {k:v for k,v in os.environ.items() if not k.upper().startswith(
        ("SH_", "ECON_", "SP_", "UPEVAL_", "ARK_"))}

    def execute(job):
        case, key = job
        folder = output/str(case["seed"])/key
        spec = invocation(engine,controls,folder,plan,case,key)
        folder.mkdir(parents=True,exist_ok=False)
        branch.save(folder/"plan.json",spec)
        with (folder/"engine.log").open("xb") as log:
            run = subprocess.run(spec["args"],cwd=hold.ENGINE.parents[3],env={**clean,**spec["settings"]},
                                 stdout=log,stderr=subprocess.STDOUT,timeout=180)
        return run.returncode

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        failures = []
        for n,code in enumerate(pool.map(execute,queue),1):
            if code:
                row,key = queue[n-1]
                failures.append((row["seed"],key,code))
                print("Execution failed",failures[-1],flush=True)
            if n%10==0 or n==len(queue):
                print("Collected",n,flush=True)
    require(not failures, "Unfinished branches; do not score")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for field in ("source","selection","controls","output"):
        cli.add_argument(field,type=Path)
    cli.add_argument("--split",choices=SPLITS,required=True)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    opt = cli.parse_args()
    collect(opt.source.resolve(),opt.selection.resolve(),opt.controls.resolve(),opt.split,
            opt.output.resolve(),opt.jobs)
