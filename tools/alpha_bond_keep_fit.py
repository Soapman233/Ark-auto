"""Offline three-way comparison for a same-round sale on the Xiexu route.

These openings have already been inspected. The outputs are diagnostic only.
One row per first intervention. No later board, seed, selection or outcome
appears in features. A policy stays fixed after the first intervention.
"""
from pathlib import Path
import numpy as np

from alpha_bond_alternative import OUT as ALT
from alpha_bond_keep import OUT as KEEP, OLD, NEW
from alpha_bond_router import TARGETS, digest, load, require, seal, target

OUT = KEEP.parent/"retention-model"
ARMS = ("original", "end", "alternative")
FOLDERS = (KEEP/"baseline", KEEP/"candidate", ALT/"baseline")
FEATURES = ("round", "funds", "vacancies", "spareSeconds", "life", "sellingNewMember", "kjerag")
RIDGE = 8.


def features(step):
    board, g = step["roster"], step["retention"]
    require(board["style"]=="xiexu" and step["phase"]=="econ" and
            g["bond"] in ("kjeragShip","siracusaShip") and g["bond"] in board["active"]
            and step["options"][g["original"]]=={"kind":"sell","uid":g["target"]}
            and step["options"][g["index"]]=={"kind":"end"} and
            len(board["board"])==board["deploy"]<=board["cap"] and
            sum(p["uid"]==g["target"] for p in board["board"])==1 and
            g["round"]==step["round"] and 0<step["round"]<=10 and
            step["left"]>step["reserve"]>0, "Unverified intervention")
    x = np.asarray([step["round"]/10, min(board["funds"],12)/12,
                    (board["cap"]-board["deploy"])/4, (step["left"]-step["reserve"])/75,
                    board["lp"]/24, g["origin"]==g["target"], g["bond"]=="kjeragShip"],float)
    require(np.isfinite(x).all(), "Non-finite features")
    return x


def learn(rows):
    # Two predicted outcome differences against selling, for the same opening.
    require(len(rows)>1 and len(set(r["seed"] for r in rows))==len(rows),"Repeated opening")
    x = np.stack([r["features"] for r in rows])
    y = np.stack([(r["targets"][1:]-r["targets"][0]).reshape(-1) for r in rows])
    require(x.shape==(len(y),len(FEATURES)) and y.shape==(len(x),2*len(TARGETS))
            and np.isfinite(x).all() and np.isfinite(y).all(), "Invalid fit")
    mean, scale = x.mean(axis=0), x.std(axis=0).clip(min=.25)
    z = (x-mean)/scale
    coef = np.linalg.solve(z.T@z+RIDGE*np.eye(z.shape[1]), z.T@(y-y.mean(axis=0)))/scale[:,None]
    return dict(offline=True,deviceInputs=0,canClick=False,deployable=False,verifiedLive=False,
                coefficient=coef.round(12).tolist(),intercept=(y.mean(axis=0)-mean@coef).round(12).tolist(),
                features=list(FEATURES),targets=list(TARGETS),arms=list(ARMS),penalty=RIDGE,
                trainHashes=[r["hashes"] for r in rows])


def route(model, vector):
    if vector is None:
        return 0,None
    require(model["features"]==list(FEATURES) and model["targets"]==list(TARGETS)
            and model["arms"]==list(ARMS) and model["deployable"] is False, "Wrong model")
    delta = (np.asarray(vector)@np.asarray(model["coefficient"])+np.asarray(model["intercept"])).reshape(2,4)
    require(np.isfinite(delta).all(),"Invalid prediction")
    best, score = 0,0.
    for i,(main,hidden,alive,formed) in enumerate(delta,1):
        total=main+.25*hidden+.5*alive+.25*formed
        if main>0 and alive>=0 and total>score:
            best,score=i,total
    return best,delta.round(8).tolist()


def cases():
    plans=[load(p.parent/"plan.json") for p in FOLDERS]
    signatures=[load(p/"completed.json")["files"] for p in FOLDERS]
    require(all(p["replay"]==list(OLD) and p["unseen"]==NEW and p["mode"]=="mode_multi_abyss"
                and p["jobs"]==plans[0]["jobs"] for p in plans) and
            len(plans[0]["jobs"])==len(OLD)+NEW and all(len(a)==len(OLD)+NEW for a in signatures),
            "Incomplete experiment")
    seen=set()
    for i,job in enumerate(plans[0]["jobs"]):
        paths=[p/f"{i:02}.json" for p in FOLDERS]
        hashes=[digest(p) for p in paths]
        require(hashes==[s[i] for s in signatures],"Modified game")
        games=[load(p) for p in paths]
        base=games[0]
        require(job["index"]==i and base["seed"] not in seen and all(
            g["index"]==i and g["style"]=="xiexu" and g["result"]["verified"] and
            g["seed"]==base["seed"] and g["opening"]==base["opening"] and
            g["loaded"]==p["baseHash"] and g["code"]==p["code"] and
            not g["result"]["overBudget"] and not g["result"]["unsupportedLinks"]
            for g,p in zip(games,plans)), "Mismatched or failed trial")
        seen.add(base["seed"])
        n=next((k for k,s in enumerate(base["trace"]) if s["retention"]),None)
        for g in games[1:]:
            require(g["trace"][:n]==base["trace"][:n], "Prefix mismatch")
            if n is None:
                require(g["result"]==base["result"] and g["rounds"]==base["rounds"], "Unrelated change")
            else:
                require(all(g["trace"][n][key]==base["trace"][n][key] for key in
                            ("roster","options","retention","round","phase","left","reserve")), "Different observations")
        yield dict(seed=base["seed"],hashes=hashes,step=n,features=features(base["trace"][n]) if n is not None else None,
                   targets=np.stack([target(g) for g in games]))


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    it=cases()
    training=[next(it) for _ in OLD]
    weights=learn(training)
    seal(OUT/"weights.json",dict(weights,source=digest(Path(__file__))))
    def evaluate(batch,cross):
        trace=[]
        for i,r in enumerate(batch):
            model=learn(batch[:i]+batch[i+1:]) if cross else weights
            choice,deltas=route(model,r["features"])
            trace.append(dict(index=i if cross else i+len(OLD),step=r["step"],choice=ARMS[choice],
                              prediction=deltas,result=r["targets"][choice].tolist()))
        scores=dict(zip(TARGETS,np.sum([s["result"] for s in trace],axis=0).tolist()))
        return dict(scores=scores,triggered=sum(r["step"] is not None for r in trace),
                    distribution={k:sum(s["choice"]==k for s in trace) for k in ARMS},trace=trace)
    out=dict(offline=True,deployable=False,deviceInputs=0,independent=False,
             leaveOneOut=evaluate(training,True),reused=evaluate(list(it),False),weights=digest(OUT/"weights.json"))
    seal(OUT/"evaluation.json",out)
    for group in ("leaveOneOut","reused"):
        print(group,out[group]["scores"],out[group]["distribution"])


if __name__=="__main__":
    main()
