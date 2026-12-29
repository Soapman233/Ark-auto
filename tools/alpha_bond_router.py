"""One decision per match, before the first joint bond proposal. Offline only.

Fit paired outcome differences on the 44 reused openings. Freeze the route
from the baseline prefix before reading the other branch on the 64 new ones.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import numpy as np

BASE = Path(__file__).resolve().parents[1]/"runs/desktop/assessment084"
PAIRS, OUT = BASE/"paired", BASE/"router"
DEV, TOTAL = 44, 108
TARGETS = ("win","hidden","alive","formed")
FEATURES = ("buy","kjerag","held","on","otherOn","angleOn","free","level","funds","hp",
            "round","clock","price","replaceSale","replaceRefresh")
PENALTY = 8.0


def require(ok, text):
    if not ok:
        raise ValueError(text)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def seal(path, value):
    data=(json.dumps(value,sort_keys=True,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()
    if path.exists():
        require(path.read_bytes()==data, f"Frozen output mismatch: {path.name}")
    else:
        path.write_bytes(data)


def features(step):
    """No outcome, seat IDs, absolute seed, game index, future cards or next action."""
    r,p = step["roster"],step["proposal"]
    a = step["options"][step["field"]]
    k = p["bond"]=="kjeragShip"
    require(r["style"]=="xiexu" and p["kind"] in ("buy","field") and
            p["bond"] in ("kjeragShip","siracusaShip") and step["phase"]=="econ",
            "Not a supported proposal")
    other = r["counts"]["siracusaShip" if k else "kjeragShip"]
    values = (p["kind"]=="buy",k,p["held"]/3,p["on"]/2,other/3,
              any(q["name"]=="角峰" for q in r["board"]),(r["cap"]-r["deploy"])/8,
              r["level"]/4,min(12,r["funds"])/12,r["lp"]/24,step["round"]/10,
              (step["left"]-step["reserve"])/75,p["price"]/5,a["kind"]=="sell",a["kind"]=="refresh")
    x = np.asarray(values,dtype=np.float64)
    require(x.shape==(len(FEATURES),) and np.isfinite(x).all(),"Invalid observation")
    return x


def first(baseline):
    for i,step in enumerate(baseline["trace"]):
        if step["proposal"]:
            return i,features(step)
    return None,None


def target(row):
    r=row["result"]
    require(all(type(r[k]) is bool for k in TARGETS),"Inconsistent results")
    return np.array([int(r[k]) for k in TARGETS])


def fit(x,y):
    """Centered ridge on per-game changes. No per-frame weighting."""
    x,y=np.asarray(x,dtype=float),np.asarray(y,dtype=float)
    require(len(x)>=2 and x.shape==(len(y),len(FEATURES)) and y.shape[1:]==(len(TARGETS),)
            and np.isfinite(x).all() and np.isfinite(y).all(),"Invalid training data")
    scale=x.std(axis=0).clip(min=.25)
    z=(x-x.mean(axis=0))/scale
    w=np.linalg.solve(z.T@z+PENALTY*np.eye(z.shape[1]),z.T@(y-y.mean(axis=0)))/scale[:,None]
    return dict(coef=w.round(12).tolist(),bias=(y.mean(axis=0)-x.mean(axis=0)@w).round(12).tolist(),
                penalty=PENALTY,targets=list(TARGETS),features=list(FEATURES),deployable=False,
                verifiedLive=False,offline=True,canClick=False)


def route(model,x):
    if x is None:
        return False,None
    require(model["features"]==list(FEATURES) and model["targets"]==list(TARGETS),"Wrong schema")
    scores=np.asarray(x)@np.array(model["coef"])+np.array(model["bias"])
    require(scores.shape==(4,) and np.isfinite(scores).all(),"Invalid prediction")
    main,hidden,alive,formed=scores
    # Survival and main clear regressions veto an apparent secondary gain.
    enabled=main>0 and alive>=0 and main+.25*hidden+.5*alive+.25*formed>0
    return bool(enabled),scores.round(8).tolist()


def validate_plan():
    plan=load(PAIRS/"plan.json")
    require(plan["mode"]=="mode_multi_abyss" and plan["replayed"]==DEV and plan["unseen"]==TOTAL-DEV
            and plan["span"]==500 and plan["code"]==digest(PAIRS/"paired.mjs"),"Wrong plan")
    jobs=plan["jobs"]
    require(len(jobs)==TOTAL and all(j["index"]==i and j["style"]=="xiexu" for i,j in enumerate(jobs))
            and all(abs(j["start"]-k["start"])>=500 for i,j in enumerate(jobs) for k in jobs[:i]),
            "Overlapping jobs")
    plan["hash"]=digest(PAIRS/"plan.json")
    return plan


def game(plan,arm,index):
    f=PAIRS/arm/f"{index:02}.json"
    row=load(f)
    start=plan["jobs"][index]["start"]
    require(row["index"]==index and row["start"]==start and start<=row["seed"]<start+500
            and row["plan"]==plan["hash"] and row["code"]==plan["code"] and row["loaded"]==plan["baseHash"]
            and row["result"]["verified"] is True and row["result"]["overBudget"]==0
            and row["result"]["unsupportedLinks"]==0,"Invalid game")
    return row, digest(f)


def pair(a,b):
    require(a["seed"]==b["seed"] and a["opening"]==b["opening"],"Different opening")
    i,x=first(a)
    if i is None:
        require(first(b)[0] is None and a["trace"]==b["trace"] and a["result"]==b["result"],
                "Changed without proposal")
    else:
        require(first(b)[0]==i and a["trace"][:i]==b["trace"][:i] and
                all(a["trace"][i][k]==b["trace"][i][k] for k in
                    ("proposal","field","roster","scores","options","phase","round","reserve","left")),
                "Diverged before observation")
    return x


def train(plan):
    xs,ys,hashes=[],[],[]
    for i in range(DEV):
        a,ha=game(plan,"baseline",i)
        b,hb=game(plan,"candidate",i)
        hashes.append([ha,hb])
        x=pair(a,b)
        if x is not None:
            xs.append(x)
            ys.append(target(b)-target(a))
    model=dict(fit(xs,ys),train=hashes,rows=len(xs),plan=plan["hash"],source=digest(Path(__file__)))
    seal(OUT/"weights.json",model)
    return model


def freeze(plan,model):
    routes=[]
    for i in range(DEV,TOTAL):
        a,h=game(plan,"baseline",i)
        index,x=first(a)
        choose,scores=route(model,x)
        routes.append(dict(index=i,step=index,choose=choose,delta=scores,baseline=h))
    seal(OUT/"routes.json",dict(weights=digest(OUT/"weights.json"),routes=routes))
    print("training pairs",model["rows"],"new routes",sum(r["choose"] for r in routes),"/",len(routes))
    return routes


def evaluate(plan,routes):
    stamps={arm:load(PAIRS/arm/"completed.json")["files"] for arm in ("baseline","candidate")}
    require(all(len(s)==TOTAL for s in stamps.values()),"Incomplete cohort")
    cases=[]
    for r in routes:
        i=r["index"]
        a,ha=game(plan,"baseline",i)
        b,hb=game(plan,"candidate",i)
        require(ha==r["baseline"]==stamps["baseline"][i] and hb==stamps["candidate"][i],"Changed data")
        pair(a,b)
        def result(q):
            return dict(zip(TARGETS,target(q).tolist()),overBudget=q["result"]["overBudget"],
                        decisions=q["result"]["decisions"],enteredHidden=int(any(s["round"]==15 for s in q["rounds"])))
        cases.append(dict(index=i,seed=a["seed"],baseline=result(a),candidate=result(b),
                          router=result(b if r["choose"] else a)))
    totals={arm:{k:sum(r[arm][k] for r in cases) for k in cases[0][arm]}
            for arm in ("baseline","candidate","router")}
    changes={key:{kind:[r["index"] for r in cases if r["router"][key]-r["baseline"][key]==sign]
                  for kind,sign in (("up",1),("down",-1))} for key in TARGETS}
    seal(OUT/"evaluation.json",dict(offline=True,verifiedLive=False,canClick=False,deployable=False,
         deviceInputs=0,totals=totals,paired=changes,cases=cases,routes=digest(OUT/"routes.json")))
    print(totals,changes)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluate",action="store_true")
    args=parser.parse_args()
    OUT.mkdir(exist_ok=True,parents=True)
    plan=validate_plan()
    if args.evaluate:
        require(all((OUT/f).is_file() for f in ("weights.json","routes.json")),"Freeze choices first")
    model=train(plan)
    routes=freeze(plan,model)
    if args.evaluate:
        evaluate(plan,routes)
