"""Fill missing R13 training comparisons against staying and two desktop choices."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import math
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_swap_expand as expand
from ark_swap_expand import audit,branch,collect,digest,read,require,swap


def shortlist(record):
    """Stable first-index ties. Selection has no access to the simulator's team inputs."""
    scores=record["logits"]
    n=len(scores)
    ly=record["ly"]
    require(record["team"] is False and 2<=n<=8 and len(ly)==144*n
            and all(math.isfinite(v) for v in scores+ly),"Wrong observation")
    by_score=sorted(range(1,n),key=lambda i:-scores[i])
    return dict(stay=0,top=by_score[0],strength=max(by_score,key=lambda i:ly[144*i+134]))


def records(source,prior,latest):
    groups=expand.schedule(source,prior)
    table={g["seed"]:g for k in ("matched","wins","early") for g in groups[k]}
    data=latest/"desk/tokens.jsonl"
    meta=read(latest/"desk/summary.json")
    require(meta["trainingOnly"] is True and digest(data)==meta["tokens"] and meta["captured"]==len(table),
            "Wrong diagnostic file")
    seen=set()
    with data.open(encoding="utf8") as f:
        for line in f:
            r=json.loads(line)
            s=r["seed"]
            g=table[s]
            require(s not in seen and r["aligned"] is r["layerMatch"] is True and r["n"]==g["count"]
                    and r["training"]==g["expected"],"Training alignment changed")
            seen.add(s)
            yield g,r["sample"]
    require(seen==set(table),"Incomplete observations")


def schedule(source,prior,latest):
    jobs=[]
    for g,record in records(source,prior,latest):
        wanted=shortlist(record)
        missing=sorted(set(wanted.values())-{g["expected"],*g["arms"].values()})
        for i in missing:
            jobs.append(dict(case=dict(g,arms=wanted),index=i))
    return jobs


def run(source,prior,latest,out,workers,launch):
    exe,sha=audit.offline_engine()
    jobs=schedule(source,prior,latest)
    spec=dict(jobs=jobs,engine=sha,source=digest(prior/"train/frozen.json"),
              observations=digest(latest/"desk/tokens.jsonl"),script=digest(Path(__file__)),
              offline=True,trainingOnly=True,verifiedLive=False,deviceInputs=0)
    if launch:
        out.mkdir(parents=True,exist_ok=False)
        branch.save(out/"frozen.json",spec)
    audit.match(read(out/"frozen.json"),spec,"Different training schedule")
    print("Training branches",len(jobs),digest(out/"frozen.json"),flush=True)
    def play(job):
        return swap.one(prior/"train",out,exe,sha,job["case"],job["index"],launch)
    rows=[]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for row in pool.map(play,jobs):
            rows.append(row)
            if len(rows)%10==0:
                print(len(rows),flush=True)
    report=dict(plan=digest(out/"frozen.json"),results=rows)
    if launch:
        branch.save(out/"report.json",report)
    audit.match(read(out/"report.json"),report,"Changed outcomes")
    print("Verified",len(rows))
    return rows


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","prior","latest","out"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    cli.add_argument("--launch",action="store_true")
    a=cli.parse_args()
    run(a.source.resolve(),a.prior.resolve(),a.latest.resolve(),a.out.resolve(),a.jobs,a.launch)
