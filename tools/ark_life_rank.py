"""Diagnose forced operator choice across training cohorts. Never select a policy on a test set."""
from argparse import ArgumentParser
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_life_roster as roster
from ark_life_roster import audit, digest, expansion, fit, point, policy, read, require

RANKERS = ("originalLogit","tier","base","roster")


def rank(q,models,extra,logits):
    """Rank before looking at the outcomes. Use only weights excluding the whole current cohort."""
    o = policy.observation(q)
    policy.validate(o)
    cards = [c for c in o["choices"] if c["kind"]=="buy"]
    require(cards and len(logits)==q["count"] and all(map(policy.number,logits)),"Missing card scores")
    scores = {}
    for c in cards:
        i = c["index"]
        x = policy.features(o,c)
        scores[i] = dict(originalLogit=logits[i],tier=c["tier"])
        for name in ("base","roster"):
            model = models[name]
            teams = model["folds"]
            require(len(set(teams))==len(teams)==5 and q["cohort"] in teams,"Wrong held group")
            w = model["heads"]["buy"]["folds"][teams.index(q["cohort"])]
            y = policy.effect(w,x if name=="base" else x+extra[i])
            scores[i][name] = policy.value(y)
    return {name:max(scores,key=lambda i:(scores[i][name],-i)) for name in RANKERS}


def compare(row,picks):
    q = row["q"]
    branches = {c["index"]:(c,a) for c,a in zip(q["choices"],row["alternatives"],strict=True)
                if c["kind"]=="buy"}
    require(set(picks)==set(RANKERS) and all(i in branches for i in picks.values()),"Unknown purchase")
    def outcome(i):
        c,a = branches[i]
        return dict(index=i,code=c["code"],sold=c["code"] in a["offeredSales"],
                    field=c["code"] in a["fielded"],coreSales=len(a["coreSales"]),
                    **{k:a[k] for k in ("win","hid","hcl","r14","nextSeat")})
    hidden = {a["hcl"] for c,a in branches.values()}
    return dict(seed=q["seed"],group=q["cohort"],variable=len(hidden)>1,possible=True in hidden,
                refresh=row["original"]["hcl"],picks={k:outcome(i) for k,i in picks.items()})


def summary(rows):
    require(rows and len({r["seed"] for r in rows})==len(rows),"Duplicate or empty set")
    data = dict(shops=len(rows),variable=sum(r["variable"] for r in rows),
                possible=sum(r["possible"] for r in rows),refresh=sum(r["refresh"] for r in rows))
    for name in RANKERS:
        pairs = [(r["picks"]["originalLogit"],r["picks"][name]) for r in rows]
        data[name] = dict(changed=sum(a["index"]!=b["index"] for a,b in pairs),
                          saves=sum(not a["hcl"] and b["hcl"] for a,b in pairs),
                          losses=sum(a["hcl"] and not b["hcl"] for a,b in pairs),
                          **{k:sum(b[k] for a,b in pairs) for k in
                             ("win","hid","hcl","r14","nextSeat","sold","field","coreSales")})
    return data


def run(prior,root,batch,save):
    rows = read(batch/"labels.json")["data"]
    base = fit.load_model(batch)
    extras,logits = {},{}
    for r in rows:
        q = r["q"]
        s = q["seed"]
        src = prior/"train"/str(s)
        if not src.is_dir():
            src = root/"extra/refresh"/str(s)
        extras[s] = roster.extra(src,q)
        logits[s] = point._inputs(src,q["step"])[5]
    extended = read(batch/"roster.json")
    audit.match(extended,dict(fit.fit(rows,extras=extras,additional=roster.ADDITIONAL),
                base=digest(batch/"model.json"),catalog=digest(roster.labels.board.CHESS),
                script=digest(Path(roster.__file__))),"Changed roster coefficients")
    models = dict(base=base,roster=extended)
    results = []
    for row in rows:
        q = row["q"]
        if not any(c["kind"]=="buy" for c in q["choices"]):
            continue
        s = q["seed"]
        results.append(compare(row,rank(q,models,extras[s],logits[s])))
    overall = summary(results)
    report = dict(trainingOnly=True,independent=False,verifiedLive=False,deviceInputs=0,
                  model=digest(batch/"model.json"),roster=digest(batch/"roster.json"),
                  groups={team:summary([r for r in results if r["group"]==team]) for team in base["folds"]},
                  overall=overall,rows=results)
    expansion.seal(batch/"rank.json",report,"launch" if save else "verify")
    print(overall)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("prior","root","batch"):
        cli.add_argument(name,type=Path)
    cli.add_argument("--save",action="store_true")
    a = cli.parse_args()
    run(a.prior.resolve(),a.root.resolve(),a.batch.resolve(),a.save)
