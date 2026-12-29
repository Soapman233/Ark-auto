"""Pair audits and a disabled, retrospective route for the two-action Xiexu drill.

One observation per triggered game. The 32 additional outcomes were already
inspected before this analysis, so they are not a blind test of the router.
"""
from pathlib import Path
import numpy as np
from alpha_bond_exchange import OUT, REPLAY, FIRST_NEW, N, render
from alpha_bond_router import seal, digest, load, require, TARGETS, target, PENALTY

ROOT = Path(__file__).resolve().parents[1]
FIT = OUT.parent / "exchange-fit"
SPLIT = len(REPLAY)
FEATURES = ("round", "leftAboveReserve", "lp", "funds", "level", "deploy", "before",
            "incomingCore", "incomingGold", "incomingKjerag", "outTier", "sale", "refresh")
BONDS = ("kjeragShip", "siracusaShip")


def progress(board, core):
    points = 0
    for group in BONDS:
        names = {p["name"] for p in board if group in p["bonds"]}
        anchors = {"角峰"} if group == BONDS[0] else core - {"角峰"}
        points += min(len(names), 3 if names & anchors else 2)
    return points


def identity(card):
    return (card["uid"], card["id"], card["name"]) if card else None


def features(step, proposal, core):
    """Only the current board, proposed pair and pre-action choice."""
    r, incoming = step["roster"], proposal["incoming"]
    require(step["phase"] == "econ" and r["style"] == "xiexu"
            and r["deploy"] == r["cap"] and r["level"] <= 4, "Invalid opportunity")
    action = step["selected"]["kind"]
    require(action in ("sell", "bench", "refresh"), "Base mismatch")
    x = np.asarray([step["round"]/10, (step["left"]-step["reserve"])/75, r["lp"]/24,
                    min(12,r["funds"])/12, r["level"]/4, r["deploy"]/8, proposal["before"]/6,
                    incoming["name"] in core, incoming["golden"], BONDS[0] in incoming["bonds"],
                    proposal["out"]["tier"]/5, action=="sell", action=="refresh"], dtype=float)
    require(x.shape == (len(FEATURES),) and np.isfinite(x).all(), "Unusable observation")
    return x


def verify_swap(g, k, core):
    t, nxt, after = g["trace"][k:k+3]
    x, y = t["exchange"], nxt["exchange"]
    out, inc = x["out"], x["incoming"]
    r, slot = t["round"], x["slot"]
    before, mid, end = (z["roster"] for z in (t,nxt,after))
    require(r == nxt["round"] == after["round"] and x["kind"] == "bench"
            and y == dict(x,kind="field",index=nxt["selectedIndex"])
            and x["index"] == t["selectedIndex"] and t["options"][x["index"]] == t["selected"]
            and t["selected"] == dict(kind="bench", uid=out["uid"], to=dict(area="hand",idx=slot))
            and nxt["options"][y["index"]] == nxt["selected"]
            and nxt["selected"]["kind"] == "field" and nxt["selected"]["uid"] == inc["uid"]
            and nxt["selected"]["to"]["area"] == "board", "Bad candidate chain")
    board = lambda z: {identity(p) for p in z["board"]}
    hand = lambda z: {identity(p) for p in z["hand"] if p}
    require(out in before["board"] and not out["golden"] and out["name"] not in core
            and not set(out["bonds"]).intersection(BONDS) and inc in before["hand"]
            and before["hand"][slot] is None and identity(mid["hand"][slot]) == identity(out)
            and identity(inc) in hand(mid) and board(mid) == board(before)-{identity(out)}
            and identity(out) in hand(end) and identity(inc) not in hand(end)
            and board(end) == board(mid)|{identity(inc)} and end["deploy"] == before["cap"]
            and progress(before["board"],core) == progress(mid["board"],core) == x["before"]
            and progress(end["board"],core) > x["before"], "Unconfirmed simulated substitution")
    summary, = (q for q in g["rounds"] if q["round"] == r)
    last = summary["roster"]
    return dict(round=r, out=out["uid"], incoming=inc["uid"], before=x["before"],
                immediate=progress(end["board"],core), atEnd=progress(last["board"],core),
                stillOnBoard=identity(inc) in board(last))


def games():
    plan = load(OUT/"plan.json")
    model = "2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c"
    require(plan["mode"]=="mode_multi_abyss" and plan["replay"]==list(REPLAY)
            and plan["team"]==["legacy"]*3 and plan["workers"]==4 and plan["span"]==500
            and plan["unseen"]==N and len(plan["jobs"])==SPLIT+N and plan["baseHash"]==model
            and (OUT/"exchange.mjs").read_bytes()==render().encode()
            and plan["code"]==digest(OUT/"exchange.mjs"), "Experiment mismatch")
    for key, expected in plan["locks"].items():
        require(digest(ROOT/key)==expected, "Changed dependency "+key)
    core, = (set(s["core"]) for s in load(ROOT/"client/data/styles.json") if s["id"]=="xiexu")
    arms = ("baseline","candidate")
    manifests = [load(OUT/k/"completed.json") for k in arms]
    require(all(m["rows"]==len(m["files"])==SPLIT+N for m in manifests), "Incomplete runs")
    for i,j in enumerate(plan["jobs"]):
        start = 1808100000+500*REPLAY[i] if i<SPLIT else FIRST_NEW+500*(i-SPLIT)
        require(j==dict(index=i, start=start, style="xiexu"),"Ordering mismatch")
        pair = []
        for arm, manifest in zip(arms, manifests):
            f = OUT/arm/f"{i:02}.json"
            require(digest(f)==manifest["files"][i], "Changed trajectory")
            g = load(f)
            require(all(g[k]==v for k,v in j.items()) and g["code"]==plan["code"]
                    and g["plan"]==digest(OUT/"plan.json") and g["loaded"]==model
                    and start<=g["seed"]<start+500 and g["opening"]["modeId"]==plan["mode"]
                    and g["result"]["verified"] is True and g["result"]["overBudget"]==0,
                    "Bad game identity or clock")
            pair.append(g)
        a,b = pair
        require(a["seed"]==b["seed"] and a["opening"]==b["opening"]
                and not any(t["exchange"] for t in a["trace"]), "Unpaired openings")
        indices = [k for k,t in enumerate(b["trace"]) if t["exchange"]]
        first = indices[0] if indices else None
        require(a["trace"][:first]==b["trace"][:first]
                and indices[1::2]==[k+1 for k in indices[::2]], "Divergent prefix or incomplete pair")
        moves = [verify_swap(b,k,core) for k in indices[::2]]
        require(len({m["round"] for m in moves})==len(moves), "Repeated swap")
        x = None
        if moves:
            ta,tb = (g["trace"][first] for g in pair)
            require(all(ta[k]==tb[k] for k in ("roster","round","options","scores","left","reserve","phase")),
                    "The pre-action observations disagree")
            x = features(ta,tb["exchange"],core)
        else:
            require((target(a)==target(b)).all(),"Silent divergence")
        yield dict(i=i,x=x,baseline=target(a),candidate=target(b),swaps=moves)


def fit(rows):
    x = np.array([r["x"] for r in rows])
    y = np.array([r["candidate"]-r["baseline"] for r in rows])
    require(len(x)>=2 and all(r["i"]<SPLIT for r in rows),"Invalid training split")
    mean,scale = x.mean(axis=0),x.std(axis=0).clip(min=.25)
    z = (x-mean)/scale
    w = np.linalg.solve(z.T@z+PENALTY*np.eye(len(FEATURES)), z.T@(y-y.mean(axis=0)))/scale[:,None]
    return dict(coef=w.round(12).tolist(),bias=(y.mean(axis=0)-mean@w).round(12).tolist(),
                penalty=PENALTY,features=list(FEATURES),targets=list(TARGETS),training=[r["i"] for r in rows],
                deployable=False,deviceInputs=0,canClick=False,offline=True,verifiedLive=False)


def score(rows, train, model=None):
    decisions = []
    totals = {k:np.zeros(len(TARGETS),dtype=int) for k in ("baseline","candidate","routed")}
    for r in rows:
        take = False
        if r["x"] is not None:
            w = model or fit([s for s in train if s["i"]!=r["i"]])
            require(r["i"] not in w["training"], "In-sample prediction")
            scores = r["x"]@np.asarray(w["coef"])+np.asarray(w["bias"])
            take = bool(scores[0]>0 and scores[2]>=0)
            decisions.append(dict(index=r["i"],delta=scores.round(8).tolist(),take=take,swaps=r["swaps"]))
        totals["baseline"] += r["baseline"]
        totals["candidate"] += r["candidate"]
        totals["routed"] += r["candidate" if take else "baseline"]
    moves = [x for d in decisions for x in d["swaps"]]
    return dict(games=len(rows),totals={k:v.tolist() for k,v in totals.items()},triggered=len(decisions),
                selected=sum(d["take"] for d in decisions),swaps=len(moves),
                held=sum(m["stillOnBoard"] for m in moves),improved=sum(m["atEnd"]>m["before"] for m in moves),
                decisions=decisions)


def run():
    rows = list(games())
    train = [r for r in rows[:SPLIT] if r["x"] is not None]
    w = fit(train)
    FIT.mkdir(exist_ok=True)
    seal(FIT/"weights.json",w)
    result = dict(plan=digest(OUT/"plan.json"),weights=digest(FIT/"weights.json"),targets=list(TARGETS),
                  training=len(train),leaveOneOut=score(rows[:SPLIT],train),
                  retrospective=score(rows[SPLIT:],train,w),independent=False,deployable=False,
                  offline=True,verifiedLive=False,deviceInputs=0,canClick=False)
    seal(FIT/"evaluation.json",result)
    for key in ("leaveOneOut","retrospective"):
        print(key, {k:v for k,v in result[key].items() if k!="decisions"})
    print(digest(FIT/"evaluation.json"))


if __name__=="__main__":
    run()
