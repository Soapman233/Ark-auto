"""Recompute the 0.3.0/0.3.2 Court funnel without rerunning the policies."""
from pathlib import Path
from hashlib import sha256
from collections import Counter
import json

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"runs/desktop/assessment056/court"
LEGACY=ROOT/"runs/desktop-lab/alliance-13/mode_multi_abyss-band_bonus"
RECENT=ROOT/"runs/desktop/assessment054/alpha032/styles"
CORE=next(x["core"] for x in json.loads((ROOT/"client/data/styles.json").read_bytes()) if x["id"]=="court")


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def path(variant,net):
    agent=ROOT/"tools"/("probe-court56-"+variant+".mjs")
    src=("" if variant=="scan" else sha(agent))
    if variant=="window":
        src=sha(ROOT/"tools/probe-court56-assemble.mjs")+src
    version=sha256((sha(ROOT/"tools/probe-court56.mjs")+src).encode()).hexdigest()
    return OUT/(variant+"-"+version[:10])/net


def match(turns):
    # At most one pick per decision and one copy per operator. This is
    # an opportunity count, not proof of an attainable alternative timeline.
    masks={0:[]}
    for t in turns:
        for mask,trace in list(masks.items()):
            for name in t["candidates"]:
                bit=1<<CORE.index(name)
                if not mask&bit:
                    masks.setdefault(mask|bit,trace+[dict(name=name,step=t["step"],round=t["round"],
                        left=t["left"],reserve=t["reserve"],phase=t["phase"],chosen=t["chosen"])])
    return max(masks.values(),key=len)


def metrics(p):
    row=json.loads(p.read_bytes())
    assert row["offline"] and not row["verifiedLive"] and not row["deviceInputs"]
    assert row["version"].startswith(p.parent.parent.name.split("-")[1])
    turns,snaps,result=row["turns"],row["snapshots"],row["result"]
    assert len(turns)==result["decisions"] and len(snaps)==len(row["rounds"])
    assert all(t["step"]==i for i,t in enumerate(turns,1))
    for t in turns:
        assert set(t["candidates"])<=set(t["seen"])<=set(CORE)
        if "reason" in t:
            assert t["lp"]>=8 and not t["cutoff"] and t["left"]-t["reserve"]>=7
            if t["reason"]=="reward":
                assert t["phase"]=="offer" and t["left"]-t["reserve"]>=27
                assert t["chosen"][1] in t["candidates"] and t["chosen"][1] not in t["on"]+t["hand"]
    for t,r in zip(snaps,row["rounds"]):
        assert t["r"]==r["round"] and len(set(t["board"])&set(CORE))==r["cores"]
        assert (r["cores"]==4 and t["active"] and t["layout"]["full"] and t["layout"]["behind"]=="凛御银灰")==r["formed"]
        if t["moves"]:assert len(t["moves"])*3.5<=t["left"]-t["reserve"]
    offers=[t for t in turns if t["phase"]=="offer" and t["round"]<=14]
    withtime=[t for t in offers if t["lp"]>=8 and t["left"]-t["reserve"]>=27 and not t["cutoff"]]
    acquired=sorted({t["chosen"][1] for t in turns if t["chosen"][0] in ("buy","offer") and t["chosen"][1] in CORE})
    have=[len(set(t["hand"]+t["on"])) for t in turns]+[len(set(t["board"]+t["hand"])&set(CORE)) for t in snaps]
    return dict(file=str(p.relative_to(OUT).as_posix()),sha256=sha(p),seed=row["seed"],
                seen=sorted({x for t in turns for x in t["seen"]}),available=match(turns),
                offers=match(offers),timed=match(withtime),acquired=acquired,maxHeld=max(have),
                maxBoard=max(r["cores"] for r in row["rounds"]),moves=sum(len(t["moves"]) for t in snaps),
                maxMain=max(r["layers"] for r in row["rounds"]),
                late=sum(t["left"]<t["reserve"] for t in snaps),
                changed=Counter(t["reason"] for t in turns if "reason" in t),
                lastBoard=result["cores"],main=result["win"],hidden=result["hidden"],alive=result["alive"],
                formed=result["formed"],ever=result["ever"],formedWin=result["formed"] and result["win"])

def compare_window(net):
    rows=[]
    for p in sorted(path("window",net).glob("*.json")):
        baseline=path("assemble",net)/p.name
        before=json.loads(baseline.read_bytes())
        after=json.loads(p.read_bytes())
        for k in ("seed","opening","model","probe"):
            assert before[k]==after[k]
        triggered=next((t for t in after["snapshots"] if t["moves"]),None)
        assert triggered
        first=triggered["r"]
        assert [t for t in before["turns"] if t["round"]<=first]==[t for t in after["turns"] if t["round"]<=first]
        original=next(t for t in before["snapshots"] if t["r"]==first)
        assert original["layout"]==triggered["window"]["pre"] and original["plan"]==triggered["window"]["plan"]
        for t in after["snapshots"]:
            w=t["window"]
            assert w["preReady"] is False and w["postReady"] is True and w["afterMoves"]==t["layout"]
            if t["moves"]:
                assert w["plan"]["moves"]==t["moves"] and t["layout"]["behind"]=="凛御银灰"
        rows.append(dict(before=metrics(baseline),after=metrics(p),first=first,
                         movedRounds=[t["r"] for t in after["snapshots"] if t["moves"]],
                         formedRounds=[t["round"] for t in after["rounds"] if t["formed"]]))
    return rows


def counts(rows):
    return dict(n=len(rows),**{k:sum(len(r[k])==4 for r in rows) for k in ("seen","available","offers","timed","acquired")},
                **{k:sum(r[k]==4 for r in rows) for k in ("maxHeld","maxBoard","lastBoard")},
                **{k:sum(r[k] for r in rows) for k in ("main","hidden","alive","formed","ever","formedWin","late","moves")},
                totalFinalCores=sum(r["lastBoard"] for r in rows),
                changed=sum((r["changed"] for r in rows),Counter()))


def main():
    if not __debug__:raise RuntimeError("Assertions required")
    evidence=dict(offline=True,verifiedLive=False,deviceInputs=0)
    for net in ["030","032"]:
        gathered={}
        for variant in ["scan","assemble"]:
            rows=[]
            for i in range(8):
                name=str(449000000+i*6500)+".json"
                p=path(variant,net)/name
                if not p.exists():continue
                row=json.loads(p.read_bytes())
                prior=json.loads((LEGACY/name).read_bytes())
                assert row["opening"]==prior["opening"] and row["seed"]==prior["seed"]
                if variant=="scan":
                    previous=prior["base"] if net=="030" else json.loads((RECENT/name).read_bytes())["result"]
                    assert row["result"]==previous
                rows.append(metrics(p))
            if not rows:continue
            summary=counts(rows)
            print(net,variant,summary)
            gathered[variant]=dict(summary=summary,rows=rows)
        gathered["window"]=compare_window(net)
        if gathered["window"]:
            print("Confirmed before-ready trial",net,[(r["before"]["seed"],r["movedRounds"],r["formedRounds"]) for r in gathered["window"]])
        evidence[net]=gathered
    if all(len(evidence[net].get(v,{}).get("rows",()))==8 for net in ("030","032") for v in ("scan","assemble")):
        (OUT/"evidence.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
