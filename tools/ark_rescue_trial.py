"""Reproduce a partial-preview action selection on old 134 development games."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_rescue as rescue
import ark_own_experiment as archive
import ark_scout_audit as audit
import ark_scout_collect as collect
import ark_scout_review as review
from ark_scout_score import settlement
from ark_own_experiment import seal,require

WEIGHTS = "2082f2803dfff5dd6c507d4e817f73e1569bc80ac75e6c10a483f8fdf66c156d"
DEV_PLAN = "f0a28263777bac2fa0eccb229519ad4807bebcd563889794727a1b3a872af7fb"


def plan(model,confirm,obs,direct):
    # Do not pass any branch label, cohort, game outcome or other player's identity.
    options = obs["options"]
    candidates = [i for i,a in enumerate(options) if a["kind"]=="single" and a["moved"]==1]
    require(options[0]["kind"]=="keep" and not options[0]["moved"],"No baseline")
    seen = set()
    def read(i,k):
        require((i,k) not in seen,"Duplicate preview")
        seen.add((i,k))
        return options[i]["trials"][k]
    pick = rescue.select(model,confirm,obs["ways"],candidates,read,direct=direct)
    require(pick["cost"]==len(seen),"Invalid preview count")
    return pick


def cv(train):
    """Check only the initial ranking across held-out groups, before confirmation."""
    report = {}
    for group in archive.GROUPS:
        model = rescue.fit([r for r in train if r["cohort"]!=group])
        results = []
        for r in train:
            if r["cohort"]!=group or len(r.get("labels",[]))<2:
                continue
            options = r["observation"]["options"]
            base = options[0]["trials"]
            k = rescue.near_win(base)
            candidates = {i:v["trials"][k] for i,v in enumerate(options) if v["kind"]=="single"}
            q = dict(seed=r["seed"],loss=not r["hcl"])
            for name in ("learned","direct"):
                j = rescue.rank(model,base,candidates,direct=name=="direct")
                q[name] = [j,int(r["labels"][j]["victory"])-int(r["hcl"])]
            results.append(q)
        report[group] = dict(support=[model["saves"],model["losses"]],rank=results)
    return report


def freeze(root,out,save):
    train,_ = archive.samples(root,True)
    model = rescue.fit(train)
    confirmer = archive.read(root/"model.json",WEIGHTS)
    stamp = dict(model=model,train=archive.TRAIN,confirmer=WEIGHTS,offline=True,deployed=False,
                 deviceInputs=0,verifiedLive=False,
                 sources={Path(f).name:sha256(Path(f).read_bytes()).hexdigest()
                          for f in (rescue.__file__,rescue.full.__file__,archive.__file__,__file__)})
    pin = seal(out/"model.json",stamp,save)
    seal(out/"heldout.json",dict(model=pin,rankings=cv(train)),save)
    rows,_ = archive.samples(root,False)
    require(not {r["seed"] for r in train}.intersection(r["seed"] for r in rows),"Overlapping games")
    schedules = []
    for r in rows:
        obs = r.get("observation")
        pick = None
        if obs:
            a,b = [plan(model,confirmer,obs,mode) for mode in (False,True)]
            require(a["cost"]==b["cost"],"Unequal resource allocation")
            pick = dict(learned=a["index"],direct=b["index"],first=a["finalist"],control=b["finalist"],
                        cost=a["cost"],probe=a["probe"])
        schedules.append(dict(seed=r["seed"],pick=pick))
    stamp = seal(out/"forecast.json",dict(model=pin,development=archive.DEV,rows=schedules),save)
    return rows,schedules,stamp


def evaluate(root,out,mode):
    out.mkdir(exist_ok=True,parents=True)
    rows,pred,stamp = freeze(root,out,mode=="launch")
    engine = collect.build(verify=True)
    plan0 = archive.read(root/"development/frozen.json",DEV_PLAN)
    require(collect.digest(engine)==plan0["engine"] and plan0["split"]=="development","Unexpected engine")
    results = {}
    for r,p,g in zip(rows,pred,plan0["groups"],strict=True):
        require(g=={k:r[k] for k in g} and r["seed"]==p["seed"],"Changed cohort")
        if not p["pick"]:
            continue
        for i in sorted({p["pick"]["learned"],p["pick"]["direct"]}-{0}):
            seed = p["seed"]
            folder = out/"replay"/f"{seed}-{i}"
            require(not collect.play(engine,folder,plan0,g,mode,i),"Layout fallback")
            q = audit.case(folder,engine,plan0,g,prior=root/"development"/str(seed),action=i)
            require(not q["fallback"],"Unexpected layout fallback")
            settlement(folder,collect.read(folder/"games.json")["games"])
            results[seed,i] = q
    picks = [p["pick"] for p in pred if p["pick"]]
    report = dict(forecast=stamp,offline=True,deployed=False,verifiedLive=False,
                  independent=False,deviceInputs=0,replays=len(results),
                  probes=sum(t["cost"] for t in picks),expanded=sum(t["cost"]>6 for t in picks),
                  differentFinalist=sum(t["first"]!=t["control"] for t in picks),
                  differentAction=sum(t["learned"]!=t["direct"] for t in picks))
    for key in ("learned","direct"):
        # Replay timing belongs to the full observer. Do not report it as
        # the latency of a future implementation of a smaller search.
        v = review.summarize(rows,pred,results,key)
        for field in ("probesMs","searchMs"):
            v.pop(field)
        report[key] = v
        print(key,v["overall"],len(v["changes"]),flush=True)
    seal(out/"development.json",report,mode!="verify")
    print({k:v for k,v in report.items() if k not in ("learned","direct")})


if __name__=="__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("archive134",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("mode",choices=("launch","resume","verify"))
    args = p.parse_args()
    evaluate(args.archive134.resolve(),args.output.resolve(),args.mode)
