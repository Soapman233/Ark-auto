"""Evaluate a preview budget using archived training and development games only."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
from math import fsum
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_own_board as board
import ark_own_risk as risk

GROUPS = ("standard","sargon","ursus","iberia","yan")
# Record digests of the two already-reviewed 134 splits. Never open the
# later independent trial for feature engineering, fitting or evaluation.
TRAIN = "3b39a8214acc69d155a2d42c2420a498460d4ec1876ebf01856ebdff4ff76eb1"
DEV = "d7fcce1a8fa444a64f3cb33358ed298c3bf9a1f722c23147b5417881eb7683e0"
SINGLE = "5e11b81bcba73e13a904ee4d3125a66cbde36d142bfb28dbed4ad6e49974da2e"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path, digest):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest()==digest, "Changed archive")
    return json.loads(raw)


def seal(path, data, save):
    s = json.dumps(data,sort_keys=True,allow_nan=False,ensure_ascii=False,indent=2)
    if save:
        with path.open("x",encoding="utf8",newline="\n") as f:
            f.write(s+"\n")
    require(path.read_text(encoding="utf8")==s+"\n","Experiment changed")
    return sha256(path.read_bytes()).hexdigest()


def samples(root, train):
    split = "train" if train else "development"
    data = read(root/split/"verified.json",TRAIN if train else DEV)
    require(data["split"]==split and data["offline"] and not data["deployed"]
            and not data["verifiedLive"] and data["deviceInputs"]==0,"Wrong split")
    out = []
    seen = set()
    for row in data["rows"]:
        seed = row["seed"]
        require(seed not in seen and not row["fallback"] and row["cohort"] in GROUPS,"Duplicate or fallback")
        seen.add(seed)
        if not row.get("observation"):
            continue
        first = row["observation"]["options"][0]
        require(first["kind"]=="keep" and first["moved"]==0 and type(row["hcl"]) is bool
                and row["hid"] is True,"Missing original pre-combat board")
        own = first["board"]
        out.append(dict(seed=seed, group=row["cohort"], board=own, loss=not row["hcl"],
                        token=any(p[3]=="token" for p in own),
                        roster=Counter(p[4].rsplit("_",1)[0] for p in own if p[3]=="chess")))
    return data["rows"],out


def distance(a,b):
    shared = sum(min(n,b[k]) for k,n in a.items())
    return max(a.total(),b.total())-shared


def quotas(samples):
    sizes = Counter(s["group"] for s in samples)
    n = len(samples)
    m = int(n*risk.FRACTION)
    q = {g:sizes[g]*m//n for g in GROUPS}
    order = sorted(GROUPS,key=lambda g:-(sizes[g]*m%n))
    for g in order[:m-sum(q.values())]:
        q[g]+=1
    return q


def allocate(values,k):
    """Fractional counts represent a uniform draw among exact cutoff ties."""
    require(0<=k<=len(values),"Invalid quota")
    if not k:
        return [0.]*len(values)
    boundary = sorted(values,reverse=True)[k-1]
    p = (k-sum(v>boundary for v in values))/values.count(boundary)
    return [p if v==boundary else float(v>boundary) for v in values]


def fit(rows):
    return risk.fit((r["board"],r["loss"]) for r in rows)


def assess(model, rows, k):
    predictions = [risk.score(model,r["board"]) for r in rows]
    return dict(zip((r["seed"] for r in rows),[
        dict(estimate=p, prevalence=model["misses"]/model["n"], fixed=int(p>model["threshold"]),
             rank=rank, summons=token, random=k/len(rows))
        for p,rank,token in zip(predictions,allocate(predictions,k),allocate([r["token"] for r in rows],k),
                               strict=True)],strict=True))


def summarize(rows,pred,target):
    require(len(rows)==len(pred) and set(pred)=={r["seed"] for r in rows},"Missing predictions")
    out = dict(n=len(rows), losses=sum(r["loss"] for r in rows), recorded=sum(target.values()))
    for k in ("estimate","prevalence"):
        out[k+"Brier"] = fsum((pred[r["seed"]][k]-r["loss"])**2 for r in rows)/len(rows)
    for k in ("rank","summons","random","fixed"):
        out[k] = dict(budget=fsum(p[k] for p in pred.values()),
                      losses=fsum(pred[r["seed"]][k] for r in rows if r["loss"]),
                      recorded=fsum(p[k] for i,p in pred.items() if target[i]))
    return out


def train_report(raw,rows):
    target = {r["seed"]:not r["hcl"] and any(a["victory"] for a in r["labels"][1:])
              for r in raw if r.get("observation")}
    q = quotas(rows)
    folds = {}
    for cutoff in (-1,0,1):
        predictions, sizes = {}, {}
        for g in GROUPS:
            test = [r for r in rows if r["group"]==g]
            train = [r for r in rows if r["group"]!=g and (cutoff<0 or
                     all(distance(r["roster"],s["roster"])>cutoff for s in test))]
            sizes[g] = len(train)
            predictions.update(assess(fit(train),test,q[g]))
        folds[str(cutoff)] = dict(train=sizes,summary=summarize(rows,predictions,target),
                                  predictions=predictions)
    return dict(train=TRAIN, quotas=q, folds=folds)


def replay(root,raw,rows,forecasts):
    # This diagnostic reuses only the original unmodified game and the
    # already rerun single-unit choice. No unseen branch is assigned a win.
    other = read(root/"development/single-result.json",SINGLE)
    plans = read(root/"development/single-forecast.json",other["prediction"])["rows"]
    items = {r["seed"]:r for r in other["changes"]}
    require(len(items)==len(other["changes"]),"Duplicated settlement")
    keep = sum(r["hcl"] for r in raw)
    total = keep
    selected = {}
    target = {}
    probes = all_probes = 0
    for r,p in zip(raw,plans,strict=True):
        i = r["seed"]
        require(i==p["seed"] and bool(p["pick"])==(i in forecasts),"Missing or misaligned plan")
        if i not in forecasts:
            require(i not in items,"Absent seat changed")
            continue
        pick = p["pick"]
        require(bool(pick["index"])==(i in items),"Missing replay")
        all_probes+=pick["probes"]
        if forecasts[i]["fixed"]:
            probes+=pick["probes"]
        target[i] = False
        if i in items:
            t = items[i]
            require(t["index"]==pick["index"] and t["before"] is r["hcl"]
                    and t["kind"]=="single" and t["moved"]==1,"Wrong outcome")
            target[i] = not t["before"] and t["after"]
            if forecasts[i]["fixed"]:
                total += int(t["after"])-int(t["before"])
                selected[i] = t
    require(keep==other["overall"]["original"] and all_probes==other["proposedProbes"],"Changed comparator")
    return dict(n=len(raw),main=sum(r["win"] for r in raw),entry=sum(r["hid"] for r in raw),
                original=keep, unrestricted=other["overall"]["candidate"], fixed=total,
                allProbes=all_probes,fixedProbes=probes,selected=selected,
                summary=summarize(rows,forecasts,target))


def run(root,out,save):
    out.mkdir(exist_ok=True,parents=True)
    raw,rows = samples(root,True)
    model = fit(rows)
    stamp = dict(train=TRAIN, penalty=risk.PENALTY, budget=risk.FRACTION, offline=True,
                 deviceInputs=0, deployed=False, verifiedLive=False, model=model,
                 sources={Path(f).name:sha256(Path(f).read_bytes()).hexdigest()
                          for f in (board.__file__,risk.__file__,__file__)})
    model_hash = seal(out/"model.json",stamp,save)
    train = train_report(raw,rows)
    seal(out/"training.json",dict(model=model_hash,**train),save)
    dev,check = samples(root,False)
    require(not {r["seed"] for r in raw}.intersection(r["seed"] for r in dev),"Overlapping games")
    # Only the board is scored. Group quotas are diagnostics for comparing
    # rankings at equal load. The scheduling threshold is training-only.
    q = quotas(check)
    forecasts = {}
    for g in GROUPS:
        forecasts.update(assess(model,[r for r in check if r["group"]==g],q[g]))
    pred_hash = seal(out/"forecast.json",dict(model=model_hash,development=DEV,predictions=forecasts),save)
    result = replay(root,dev,check,forecasts)
    seal(out/"development.json",dict(forecast=pred_hash,single=SINGLE,independent=False,**result),save)
    print(json.dumps(dict(training={k:v["summary"] for k,v in train["folds"].items()},
                          development=result),indent=2))


if __name__=="__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("archive134",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--save",action="store_true")
    args = p.parse_args()
    run(args.archive134,args.output,args.save)
