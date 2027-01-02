"""Score one-sale handoffs on the entire registered development set including abstentions."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_prefix_trial as trial
from ark_prefix_trial import FLAGS, ROOT, order, audit, funding, experiment, guard, MATCH, digest, read, seal, require

PLAN = "30b3e4d98639fca457da23a568596f4ed25cdf9d403770cb5f368b1807e17d18"


def review(base,jobs,save):
    root = base/ROOT
    done = guard.read(root/"complete.json")
    plan,pin,src,actor = trial.prepare(base,False)
    require(pin==PLAN,"Changed predictions")
    controls = read(base/order.run.ROOT/"verified.json",funding.trial.CONTROL)["rows"]
    originals = {r["seed"]:r for r in controls}
    home = base/funding.ROOT
    reference = {r["seed"]:r for r in read(home/"verified.json",trial.REFERENCE)["rows"]}
    tasks = list(audit.batch.work(plan,src))
    expected = {(str(t["q"]["seed"]),str(n)) for t,n in tasks}
    require(len(originals)==len(controls)==500 and len(reference)==153
            and not any(r["fallback"] for r in controls)
            and expected=={(p.name,d.name) for p in root.iterdir() if p.is_dir() for d in p.iterdir() if d.is_dir()}
            and {s for s,n in expected}=={p.name for p in root.iterdir() if p.is_dir()},"Wrong archives")
    def one(pair):
        t,n = pair
        seed = t["q"]["seed"]
        try:
            dst,cmd = trial.spec(base,src,actor,plan["actor"],t,n)
            return audit.verify_branch(t,n,dst,cmd,home/str(seed),reference[seed])
        except Exception as exc:
            raise ValueError(f"Invalid development prefix {seed}/{n}") from exc
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one,tasks))
    MATCH(done,dict(plan=PLAN,rows=[{k:r[k] for k in ("seed","n","fallback")} for r in rows]),
          "Unverified development trajectory")
    extra = {(r["seed"],r["n"]):r for r in rows}
    paths,forecasts = {},{}
    for t,item in zip(src["tasks"],plan["tasks"],strict=True):
        seed = t["q"]["seed"]
        original = originals[seed]
        path = experiment.reconstruct(t,item["routes"],original,reference[seed],extra)
        require(all(original[k]==path["original"][k] for k in ("win","hid","hcl")),"Changed control")
        paths[seed],forecasts[seed] = path,item["forecast"]
    result = experiment.reports(controls,paths,forecasts)
    primary = result[plan["primary"]]
    passed = (primary["hcl"]>max(result[k]["hcl"] for k in ("original","level","merge","eligible","swap","order"))
              and all(primary[k]>=result["original"][k] for k in ("win","hid"))
              and primary["last"]<=result["original"]["last"])
    summary = dict(**FLAGS,runner=digest(Path(__file__)),plan=PLAN,model=trial.MODEL,rows=rows,
                   promotion=False,developmentGate=passed,summary=result,teams={
                       g:experiment.reports(controls,paths,forecasts,g) for g in experiment.policy.GROUPS})
    print(seal(root/"verified.json",summary,save),passed)
    experiment.display(result)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=5)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    review(args.base.resolve(),args.jobs,args.save)
