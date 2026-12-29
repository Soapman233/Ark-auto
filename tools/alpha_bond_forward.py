"""Train from 085 paired differences. Then play on disjoint, pre-registered windows."""
import subprocess
from pathlib import Path
from alpha_bond_keep_fit import learn, cases, route, ARMS, OLD, NEW, features
from alpha_bond_keep import OUT as KEEP, driver, FIRST
from alpha_bond_router import seal, digest, load, require

OUT = KEEP.parents[1]/"assessment086/forward"
START = 1808100000


def render():
    src = driver()
    before = "if(retention&&arm==='candidate'){"
    edits = [
        ("assessment085/keep","assessment086/forward"),
        (f"const replay={list(OLD)};", "const replay=[];"),
        (f":{FIRST}+(index-replay.length)", f":{START}+(index-replay.length)"),
        ("const sources=[", """const weightsPath='runs/desktop/assessment086/forward/weights.json';
const weights=read(join(root,weightsPath));
const sources=[weightsPath,'tools/joint_bond_forward.mjs','tools/joint_bond_alternative.mjs',"""),
        ("let panel,blocked;", "let panel,blocked,choice;"),
        (before, """if(retention&&arm==='candidate'){
        choice??=decideRetention(weights,roster,retention,+left.toFixed(3),reserve);"""),
        ("i=retention.index;", """if(choice===1)i=retention.index;
        if(choice===2){
          const next=alternative(cands,logits,retention.index,+left.toFixed(3),reserve,policy.costs,index=>{
            const test=applyQuote(ps,cands,index,!!cfg.isBoss,+left.toFixed(3),disabled);
            const checked=applyPending(capturePending(ps),cands,test.index,test.quote,+left.toFixed(3),reserve,ps.deployCount);
            return {index:checked.index,quote:test.quote,pending:checked.pending};
          });
          i=next.index;actualQuote=next.quote;actualPending=next.pending;
        }"""),
        ("trace.push({retention,", "trace.push({choice,retention,"),
        ("[[0,replay.length],[replay.length,jobs.length]]", "[[0,jobs.length]]"),
    ]
    for old,new in edits:
        require(src.count(old)==1, "Comparison script changed: "+old)
        src=src.replace(old,new)
    return """import {alternative} from '../../../../tools/joint_bond_alternative.mjs';
import {decideRetention} from '../../../../tools/joint_bond_forward.mjs';
"""+src


def train():
    # A game without a proposed sale provides no supervised example.
    games=list(cases())
    rows=[r for r in games if r["features"] is not None]
    require(len(games)==85 and len(rows)==28 and max(r["seed"] for r in games)<START,"Unexpected history")
    weights=learn(rows)
    seal(OUT/"weights.json",dict(weights,source=digest(Path(__file__))))
    print("frozen",len(rows),digest(OUT/"weights.json"),flush=True)


def validate():
    plan=load(OUT/"plan.json")
    summary=load(OUT/"summary.json")
    model=load(OUT/"weights.json")
    require(plan["locks"]["runs/desktop/assessment086/forward/weights.json"]==digest(OUT/"weights.json")
            and plan["code"]==summary["code"]==digest(OUT/"forward.mjs") and plan["replayed"]==0
            and plan["unseen"]==len(plan["jobs"])==NEW and summary["plan"]==digest(OUT/"plan.json"),
            "Mismatched run")
    folders=[OUT/"baseline",OUT/"candidate"]
    hashes=[load(f/"completed.json")["files"] for f in folders]
    counts=dict.fromkeys(ARMS,0)
    triggers=[]
    for i,job in enumerate(plan["jobs"]):
        paths=[f/f"{i:02}.json" for f in folders]
        require(all(digest(p)==h[i] for p,h in zip(paths,hashes)), "Changed match")
        base,trial=[load(p) for p in paths]
        require(job["index"]==i and job["start"]==START+i*500 and job["start"]<=base["seed"]<job["start"]+500 and
                trial["opening"]==base["opening"] and trial["seed"]==base["seed"] and
                all(g["index"]==i and g["code"]==plan["code"] and g["loaded"]==plan["baseHash"] and
                    g["style"]=="xiexu" and g["result"]["verified"] and not g["result"]["overBudget"] and
                    not g["result"]["unsupportedLinks"] for g in (base,trial)), "Unpaired or blocked game")
        n=next((j for j,s in enumerate(base["trace"]) if s["retention"]),None)
        require(trial["trace"][:n]==base["trace"][:n],"Changed prefix")
        choice=0
        if n is not None:
            before,after=base["trace"][n],trial["trace"][n]
            choice,_=route(model,features(before))
            require(all(before[k]==after[k] for k in ("roster","options","round","left","reserve","retention"))
                    and all(step.get("choice")==choice for step in trial["trace"][n:]), "Router mismatch")
            triggers.append(dict(index=i,step=n,choice=ARMS[choice]))
        if not choice:
            require(base["result"]==trial["result"] and base["rounds"]==trial["rounds"] and
                    base["trace"]==[{k:v for k,v in s.items() if k!="choice"} for s in trial["trace"]],
                    "Unrelated change")
        counts[ARMS[choice]]+=1
    seal(OUT/"evaluation.json",dict(offline=True,deployable=False,deviceInputs=0,
         training=len(model["trainHashes"]),new=NEW,counts=counts,triggers=triggers,
         totals=summary["totals"],summary=digest(OUT/"summary.json"),weights=digest(OUT/"weights.json")))
    print(counts,len(triggers))


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    train()
    script=OUT/"forward.mjs"
    code=render().encode()
    if not script.exists():
        with script.open('xb') as f:
            f.write(code)
    require(script.read_bytes()==code,"Changed script")
    for cmd in ('--register','--baseline','--candidate','--report'):
        subprocess.run(['node',str(script),cmd],check=True)
    validate()


if __name__=="__main__":
    main()
