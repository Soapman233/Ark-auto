"""Run registered development arms; permit no outcome selection or discarded openings."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_guard_fit as fit
from ark_guard_fit import audit, data, digest, expansion, read, require, run, value
from ark_swap_review import paired


def compare(controls,rows,picks):
    require(len(rows)==len(picks)==len({r["q"]["seed"] for r in rows}) and set(picks)<=set(controls),
            "Mismatched groups")
    selected = dict(controls)
    applied = 0
    picked = []
    for r in rows:
        s = r["q"]["seed"]
        key = picks[s]
        a = r["outcomes"]["refresh"]
        audit.match({k:a[k] for k in controls[s]},controls[s],"Different control")
        b = r["outcomes"][key]
        selected[s] = b
        if key!="refresh" and (key!="safe-refresh" or r["protection"][key]["changed"]):
            applied += 1
        picked.append(b)
    def metric(k):
        return paired([v[k] for v in controls.values()],[v[k] for v in selected.values()])
    return dict(n=len(controls),eligible=len(rows),applied=applied,
                **{k:metric(k) for k in ("win","hid","hcl","r14")},
                sales=sum(len(b["lateSales"]) for b in picked),
                salesOfInitialFamilies=sum(b["heldSales"] for b in picked),
                steps=sum(b["totalSteps"] for b in picked),cores14=sum(b["cores14"] or 0 for b in picked),
                complete14=sum(b["cores14"]==4 for b in picked))


def score(path,plan,archive,picks=None):
    controls = {}
    for g in plan["openings"]:
        s = g["seed"]
        games = read(path/str(s)/"games.json")["games"]
        controls[s] = dict(**data.labels.branch.team(games,s)[1],r14=len(games[0]["real"]["lp"])>=14)
    rows = archive["rows"]
    require(len(controls)==len(plan["openings"]) and archive["split"]==plan["split"],"Wrong baseline")
    audit.match([r["q"] for r in rows],plan["tasks"],"Foreign choices")
    result = {arm:compare(controls,rows,{r["q"]["seed"]:arm for r in rows}) for arm in value.ARMS}
    if picks is not None:
        require([p["seed"] for p in picks]==[r["q"]["seed"] for r in rows],"Misaligned predictions")
        result["learned"] = compare(controls,rows,{p["seed"]:p["plan"] for p in picks})
    return result


def experiment(source,batch,mode,jobs):
    plan = fit.register(source,batch,"verify")
    root = batch/"evaluation"
    split = "development"
    if mode=="launch":
        root.mkdir(exist_ok=False)
    if mode=="launch":
        (root/"pairs").mkdir()
        (root/"field").mkdir()
        expansion.seal(root/"pairs/frozen.json",plan["control"],mode)
    def pairs():
        result = run.run(source,batch,split,root,"resume" if mode=="launch" else mode,jobs)
        audit.match(plan["control"],result,"Unregistered development")
        data.protect.run(batch,split,root,True,mode,jobs)
    def refresh():
        data.protect.run(batch,split,root,False,mode,jobs)
    # Both arms need the same queue. Freeze it once before starting the parallel replays.
    expansion.seal(root/"forecast.json",plan,mode)
    with ThreadPoolExecutor(max_workers=2) as pool:
        extra = pool.submit(refresh)
        pairs()
        extra.result()
    archive = data.collect(source,batch,split,root,mode,jobs)
    summary = score(batch/split,plan["control"],archive,plan["forecast"])
    training = score(batch/"train",read(batch/"pairs/frozen.json"),read(batch/"verified.json"))
    report = dict(training=training,development=summary,independent=False,verifiedLive=False,
                  deviceInputs=0,plan=digest(root/"forecast.json"),verified=digest(root/"verified.json"))
    expansion.seal(root/"report.json",report,mode)
    print(summary["learned"])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("batch",type=Path)
    acts = cli.add_mutually_exclusive_group()
    acts.add_argument("--launch",action="store_true")
    acts.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    a = cli.parse_args()
    experiment(a.source.resolve(),a.batch.resolve(),"launch" if a.launch else "resume" if a.resume else "verify",a.jobs)
