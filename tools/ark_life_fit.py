"""Opening-balanced matched outcome regression for three distinct economic interventions."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_life_labels as labels
import ark_life_value as policy
from ark_life_labels import audit, branch, digest, expansion, point, read, replay, require


def delta(a,b,c):
    for row in (a,b):
        require(all(type(row[k]) is bool for k in ("hcl","win","hid","nextSeat","r14"))
                and type(row["steps"]) is int and row["steps"]>0,"Invalid labels")
    def match(row,kind):
        return c["kind"]=="buy" and c["code"] in row[kind]
    return [int(b["hcl"] and not a["hcl"]),int(a["hcl"] and not b["hcl"]),
            b["win"]-a["win"],b["hid"]-a["hid"],b["nextSeat"]-a["nextSeat"],b["r14"]-a["r14"],
            bool(b["coreSales"])-bool(a["coreSales"]),match(b,"offeredSales")-match(a,"offeredSales"),
            match(b,"fielded")-match(a,"fielded"),b["steps"]-a["steps"]]


def records(data,extras=None):
    require(len({r["q"]["seed"] for r in data})==len(data),"Repeated opening")
    rows = {a:[] for a in policy.KINDS}
    for r in data:
        q = r["q"]
        o = policy.observation(q)
        policy.validate(o)
        counts = Counter(c["kind"] for c in o["choices"])
        for c,v in zip(o["choices"],r["alternatives"],strict=True):
            key = c["kind"]
            # Each kind is fitted independently. Five available operators from
            # a single shop share one unit of weight in the purchase estimator.
            rows[key].append(dict(seed=q["seed"],team=q["cohort"],weight=1/counts[key],
                                  x=policy.features(o,c)+([] if extras is None else extras[q["seed"]][c["index"]]),y=delta(r["original"],v,c)))
    return rows


def fit(data,*,extras=None,additional=()):
    import numpy as np
    teams = list(branch.ref.COHORTS)
    require(len(teams)==5 and set(teams)=={r["q"]["cohort"] for r in data},"Missing team")
    require(bool(additional)==(extras is not None),"Incomplete feature extension")
    names = list(policy.FEATURES)+list(additional)
    model = dict(offline=True,verifiedLive=False,deployed=False,deviceInputs=0,version=policy.VERSION,
                 folds=teams,features=names,targets=list(policy.TARGETS),
                 rule=policy.RULE,heads={})
    for kind,rows in records(data,extras).items():
        def solve(skip):
            kept = [r for r in rows if r["team"]!=skip]
            x = np.array([r["x"] for r in kept],dtype=float)
            y = np.array([r["y"] for r in kept],dtype=float)
            w = np.array([r["weight"] for r in kept],dtype=float)
            require(len(x)>0 and x.shape==(len(kept),len(names)) and
                    y.shape==(len(kept),len(policy.TARGETS)) and np.isfinite(x).all()
                    and np.isfinite(y).all() and abs(w.sum()-len({r["seed"] for r in kept}))<1e-7,
                    "Unbalanced training design")
            matrix = x.T*w
            return np.linalg.solve(matrix@x+policy.RULE["ridge"]*np.eye(x.shape[1]),matrix@y).tolist()
        model["heads"][kind] = dict(support=len({r["seed"] for r in rows}),n=len(rows),
            saves=len({r["seed"] for r in rows if r["y"][0]}),
            losses=len({r["seed"] for r in rows if r["y"][1]}),
            weights=solve(None),folds=[solve(t) for t in teams])
    return model


def sources(batch):
    paths = [Path(m.__file__) for m in (point,replay,labels,policy)]+[Path(__file__)]
    return dict(manifest=digest(batch/"pairs/frozen.json"),training=digest(batch/"labels.json"),
                code={p.name:digest(p) for p in paths})


def load_model(batch):
    keys = labels.board._vocabulary()[0]
    items = read(labels.board.CHESS)
    require({i for i,k in enumerate(keys,1) if items[k]["isDiy"]}==policy.DIY,"Catalog changed")
    archive = read(batch/"labels.json")
    training = read(batch/"pairs/frozen.json")
    require(archive["trainingOnly"] is True and archive["script"]==digest(Path(labels.__file__))
            and archive["manifest"]==digest(batch/"pairs/frozen.json") and training["pilot"]==replay.PILOT
            and len(training["tasks"])==122,"Stale archive")
    audit.match([r["q"] for r in archive["data"]],training["tasks"],"Different observations")
    model = dict(fit(archive["data"]),sources=sources(batch))
    audit.match(read(batch/"model.json"),model,"Training drift")
    return model


def train(batch,mode):
    data = read(batch/"labels.json")["data"]
    model = dict(fit(data),sources=sources(batch))
    expansion.seal(batch/"model.json",model,mode)
    load_model(batch)
    choices = Counter()
    for r in data:
        proposal = policy.choose(model,policy.observation(r["q"]))
        choices[proposal["kind"]] += 1
    stats = {k:{n:v[n] for n in ("n","support","saves","losses")} for k,v in model["heads"].items()}
    report = dict(heads=stats,proposals=dict(choices),trainingOnly=True,model=digest(batch/"model.json"))
    expansion.seal(batch/"training.json",report,mode)
    print(stats,choices)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("batch",type=Path)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    train(args.batch.resolve(),"launch" if args.save else "verify")
