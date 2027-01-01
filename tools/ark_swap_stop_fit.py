"""Learn marginal outcomes for accepting a proposed second substitution, offline only."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_swap_chain as chain
from ark_swap_chain import audit,branch,digest,fit,read,require
from ark_hidden_features import LAYOUT,SWAP,_rows

VERSION="ark-swap-second-1"


def features(folder,mark):
    """Only read the pre-choice prefix, never the stored action or the next board."""
    j,n,idx=mark["step"],mark["count"],mark["expected"]
    require(mark["round"]==13 and mark["alternative"]==0 and 0<idx<n<=8 and j>0,
            "Expected a nonzero second proposal")
    sizes=[v for v, in _rows(folder,"kc.i32","i",0,j+1)]
    require(sizes[-1]==n and all(0<v<=65535 for v in sizes)
            and _rows(folder,"round.i16","h",j-1,2)==[(13,),(13,)],"Wrong second point")
    k=sum(sizes[:-1])
    with (folder/"ct.u8").open("rb") as f:
        types=f.read(k)
        require(len(types)==k and types[-sizes[-2]:]==bytes([SWAP])*sizes[-2]
                and f.read(n)==bytes([SWAP])*n,"Missing consecutive swap")
    offset=types.count(LAYOUT)+types.count(SWAP)
    rows=_rows(folder,"ly.f16","144e",offset,n)
    scores=[v for v, in _rows(folder,"lg.f32","f",k,n)]
    require(all(map(fit.policy.number,scores)) and max(range(n),key=scores.__getitem__)==idx
            and all(all(map(fit.policy.number,row)) and row[142]==1 and row[143]==(i==0)
                    for i,row in enumerate(rows)),"Invalid second observation")
    return fit.policy.value.vector(dict(rows=rows,scores=scores,expected=0),idx)


def delta(once,twice):
    require(once["exchanges"]==1 and twice["exchanges"]==2,"Confounded intervention")
    damage=None if None in (once["damage"],twice["damage"]) else twice["damage"]-once["damage"]
    return fit.old.labels(once,twice)+[damage,1]


def dataset(out,root):
    locked=read(out/"frozen.json")
    prev=root/"second-train"
    report=read(out/"report.json")
    require(locked["trainingOnly"] is True and locked["pin"]==chain.PIN
            and report["plan"]==digest(out/"frozen.json")
            and report["prior"]==digest(prev/"report.json"),"Wrong training inputs")
    points={}
    for t in locked["tasks"]:
        q=t["case"]
        key=q["seed"],q["first"]["alternative"]
        points[key]=(q["cohort"],out/f"{key[0]}-{key[1]}",q["second"])
    for q in read(prev/"plan.json")["tasks"]:
        points[q["seed"],q["first"]]=(q["cohort"],prev/str(q["seed"]),q["second"])
    cases={}
    for r in report["rows"]:
        s=r["seed"]
        team,folder,mark=points.pop((s,r["first"]))
        g=cases.setdefault(s,dict(seed=s,cohort=team,rows=[]))
        require(g["cohort"]==team==r["cohort"],"Team drift")
        g["rows"].append(dict(x=features(folder,mark),y=delta(r["once"],r["twice"])))
    require(not points and len(cases)==84 and len(report["rows"])==99,"Coverage drift")
    return list(cases.values())


def effects(cases):
    result={}
    for j,target in enumerate(fit.policy.TARGETS):
        rows=[[r["y"][j] for r in g["rows"] if r["y"][j] is not None] for g in cases]
        observed=[v for row in rows for v in row]
        means=[sum(row)/len(row) for row in rows if row]
        result[target]=dict(higher=sum(v>0 for v in observed),lower=sum(v<0 for v in observed),
                            tied=observed.count(0),observedOpenings=len(means),
                            openingMean=sum(means)/len(means) if means else None,
                            openingMedian=median(means) if means else None)
    return result


def train(source,prior,latest,root,out,jobs,save):
    # Reconstruct the split and verify the two branch receipts plus all prefix hashes.
    chain.second.run(source,prior,latest,root,"train",jobs,False)
    chain.run(source,prior,latest,root,out,jobs,False)
    cases=dataset(out,root)
    model,stats=fit.fit(cases)
    stats["secondMinusFirst"]=effects(cases)
    model.update(version=VERSION,scope="simulation-only, second nonzero proposal vs stop",
                 suggestionEnabled=False,provenance=dict(report=digest(out/"report.json"),
                 code={p.name:digest(p) for p in (Path(__file__),Path(chain.__file__),Path(fit.__file__),
                        Path(fit.policy.value.__file__),Path(fit.policy.__file__),Path(fit.old.__file__))}))
    for name,record in (("stop-model.json",model),("stop-training.json",stats)):
        p=out/name
        if save:
            require(not p.exists(),"Training output exists")
            branch.save(p,record)
        audit.match(read(p),record,"Training result changed")
    print(stats,digest(out/"stop-model.json"))


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","prior","latest","root","out"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,5),default=4)
    cli.add_argument("--save",action="store_true")
    a=cli.parse_args()
    train(a.source.resolve(),a.prior.resolve(),a.latest.resolve(),a.root.resolve(),a.out.resolve(),a.jobs,a.save)
