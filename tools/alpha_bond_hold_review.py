"""Recheck the simulated exchange follow-ups. Never pool reused and new starts."""
from collections import Counter

import alpha_bond_close as close
import alpha_bond_hold as hold
from alpha_bond_exchange_fit import ROOT, verify_swap, progress
from alpha_bond_router import digest, load, require, seal, TARGETS, target

ARMS = ("baseline", "candidate")
MODEL = "2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c"
N = len(hold.OLD)


def audit(game, core, closing):
    log = game["trace"]
    swaps = [i for i,t in enumerate(log) if t["exchange"]]
    require(swaps[1::2] == [k+1 for k in swaps[::2]], "Incomplete exchange")
    moves = [verify_swap(game,k,core) for k in swaps[::2]]
    by_round = {m["round"]:m for m in moves}
    require(len(by_round)==len(moves), "Repeated exchange")
    actions = Counter()
    refreshes = Counter()
    hits = []
    for i,t in enumerate(log):
        change = t["protectedMove"]
        if not change:
            continue
        signal,roster,q = t["signal"],t["roster"],t["pending"]
        m = by_round[t["round"]]
        board = roster["board"]
        a = t["options"][change["original"]]
        chosen = t["selected"]
        j = change["index"]
        require(signal and change == dict(signal,index=j)
                and j in (signal["index"],signal["end"]) and t["selectedIndex"]==j
                and t["options"][j]==chosen and t["options"][change["end"]]["kind"]=="end"
                and chosen["kind"] in ("level","refresh","equip","end")
                and a["kind"] in ("bench","sell") and a["uid"]==change["target"]
                and m["incoming"]==change["origin"] and m["before"]==change["before"]
                and any(k+1<i and log[k]["round"]==t["round"] for k in swaps[::2])
                and roster["deploy"]==roster["cap"]==len(board)
                and progress(board,core)==change["current"]>m["before"]
                and progress([p for p in board if p["uid"]!=a["uid"]],core)<=m["before"]
                and (not closing or (roster["formed"] is True and chosen["kind"]=="end"))
                and t["phase"]=="econ" and not (t["cut"] or t["exchange"] or t["bondAction"])
                and not (t["quote"] or {}).get("veto") and not q["veto"] and q["legalEnd"]
                and q["observed"] and not q["waiting"] and q["proposed"]==j
                and q["queued"]==q["items"]==q["chess"]==0
                and t["left"]>t["reserve"] and (chosen["kind"]=="end" or
                       t["left"]>=t["reserve"]+t["cost"]-0.001), "Unverified protection")
        hits.append(i)
        actions[chosen["kind"]]+=1
        if chosen["kind"]=="refresh":
            refreshes[t["round"]]+=1
    stats=Counter(dict(zip(TARGETS,target(game).tolist())))
    stats.update(exchanges=len(moves), improved=sum(m["atEnd"]>m["before"] for m in moves),
                 retained=sum(m["stillOnBoard"] for m in moves),
                 formedAtDecision=int(any(t["roster"]["formed"] for t in log)),
                 formedAtRoundEnd=int(any(r["formed"] for r in game["rounds"])),
                 affected=int(bool(hits)), interventions=len(hits),
                 repeatRefresh=sum(n-1 for n in refreshes.values()))
    stats.update(actions)
    return hits,stats


def check(module):
    directory=module.OUT
    driver=directory/(directory.name+".mjs")
    plan=load(directory/"plan.json")
    stamp=digest(directory/"plan.json")
    total=N+module.COUNT
    require(plan["mode"]=="mode_multi_abyss" and plan["replay"]==hold.OLD
            and plan["team"]==["legacy"]*3 and plan["workers"]==4 and plan["span"]==500
            and plan["unseen"]==module.COUNT and len(plan["jobs"])==total
            and plan["baseHash"]==MODEL and driver.read_bytes()==module.render().encode()
            and plan["code"]==digest(driver) and "tools/joint_bond_hold.mjs" in plan["locks"],
            "Changed plan or driver")
    for path,expected in plan["locks"].items():
        require(digest(ROOT/path)==expected,"Changed dependency "+path)
    core,=(set(s["core"]) for s in load(ROOT/"client/data/styles.json") if s["id"]=="xiexu")
    manifests=[load(directory/arm/"completed.json") for arm in ARMS]
    require(all(m["rows"]==len(m["files"])==total and len(m["startupMs"])==4
                for m in manifests), "Missing results")
    groups={}
    for i,job in enumerate(plan["jobs"]):
        start=hold.OLD[i] if i<N else module.FIRST+500*(i-N)
        require(job==dict(index=i,start=start,style="xiexu"),"Unexpected opening")
        group=groups.setdefault("reused" if i<N else "new",
                                dict(n=0,first=[],baseline=Counter(),candidate=Counter()))
        group["n"]+=1
        pair=[]
        for arm,manifest in zip(ARMS,manifests):
            path=directory/arm/f"{i:02}.json"
            require(digest(path)==manifest["files"][i],"Trajectory changed")
            g=load(path)
            require(all(g[k]==v for k,v in job.items()) and g["code"]==plan["code"]
                    and g["plan"]==stamp and g["loaded"]==MODEL and start<=g["seed"]<start+500
                    and g["opening"]["modeId"]==plan["mode"] and g["result"]["verified"] is True
                    and g["result"]["overBudget"]==0, "Bad game identity or clock")
            hits,stats=audit(g,core,module is close)
            group[arm].update(stats)
            require(arm=="candidate" or not hits, "Control was changed")
            pair.append(g)
        a,b=pair
        k=hits[0] if hits else None
        require(a["seed"]==b["seed"] and a["opening"]==b["opening"]
                and a["trace"][:k]==b["trace"][:k], "Different prefix")
        if k is None:
            require(a["rounds"]==b["rounds"] and a["result"]==b["result"], "Unexplained drift")
        else:
            x,y=(g["trace"][k] for g in pair)
            require(all(x[p]==y[p] for p in ("signal","roster","round","options","scores","left",
                        "reserve","phase")) and x["selectedIndex"]==y["signal"]["original"],
                    "First intervention lacks an equal decision state")
            group["first"].append(dict(seed=b["seed"],decision=k,round=y["round"],
                                       original=x["selected"]["kind"],selected=y["selected"]["kind"]))
    return dict(plan=stamp,groups=groups)


if __name__=="__main__":
    result={m.OUT.name:check(m) for m in (hold,close)}
    for name,info in result.items():
        for cohort,summary in info["groups"].items():
            print(name,cohort,summary["n"],*(dict(summary[k]) for k in ARMS))
    path=hold.OUT.parent/"hold-evaluation.json"
    seal(path,result)
    print(digest(path))
