"""Run the frozen router inside the simulator and compare full decision traces."""
import json
import subprocess
from hashlib import sha256

from alpha_bond_pair import ROOT, OUT as PAIRS, read, require, render

OUT = PAIRS.parent/"router-replay"
ROUTER = PAIRS.parent/"router"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def driver():
    code=render()
    edits=[
        ("assessment084/paired","assessment084/router-replay"),
        ("const sources=[","const sources=['tools/joint_bond_router.mjs','runs/desktop/assessment084/router/weights.json',"),
        ("first+(index-12)*500}));","first+(index-12)*500})).slice(44);"),
        ("replayed:44,unseen:64","replayed:0,unseen:64"),
        ("const begin=performance.now(),rounds=[],trace=[],errors=[];",
         """const begin=performance.now(),rounds=[],trace=[],errors=[];
    const decideRoute=bondRouter(read(join(root,'runs/desktop/assessment084/router/weights.json')));"""),
        ("if(proposal&&arm==='candidate'){","""const routed=decideRoute(proposal,roster,cands[field].act,
        {round,left:+left.toFixed(3),reserve});
      if(proposal&&routed){"""),
        ("trace.push({normal,alternate,field,proposal,", "trace.push({routed,normal,alternate,field,proposal,"),
        ("else if(cmd==='--candidate'&&!arg)await execute('candidate',official);",""),
        ("else if(cmd==='--report'&&!arg)report();",""),
    ]
    for old,new in edits:
        require(code.count(old)==1, "Unexpected harness: "+old)
        code=code.replace(old,new)
    return "import {bondRouter} from '../../../../tools/joint_bond_router.mjs';\n"+code


def replay():
    OUT.mkdir(exist_ok=True,parents=True)
    path=OUT/"run.mjs"
    code=driver().encode()
    if not path.exists():
        with path.open("xb") as f:
            f.write(code)
    require(path.read_bytes()==code,"Changed simulator")
    # No holdout decisions, results or arm traces are passed to the engine.
    for cmd in ("--register","--baseline"):
        subprocess.run(["node",str(path),cmd],check=True,cwd=ROOT)
    routes=read(ROUTER/"routes.json")
    require(routes["weights"]==digest(ROUTER/"weights.json"),"Unfrozen weights")
    complete=read(OUT/"baseline/completed.json")
    require(complete["rows"]==len(routes["routes"])==64,"Missing games")
    steps=chosen=0
    for i,route in enumerate(routes["routes"],44):
        filename=f"{i:02}.json"
        file=OUT/"baseline"/filename
        require(i==route["index"] and digest(file)==complete["files"][i-44],"Identity mismatch")
        actual=read(file)
        expected=read(PAIRS/("candidate" if route["choose"] else "baseline")/filename)
        for key in ("index","style","seed","opening","loaded","result","rounds"):
            require(actual[key]==expected[key],f"Game {i} changed {key}")
        triggered=False
        for n,(current,prior) in enumerate(zip(actual["trace"],expected["trace"],strict=True)):
            triggered |= current["proposal"] is not None
            require(current.pop("routed") is (route["choose"] if triggered else None),f"Route {i}/{n}")
            require(current==prior,f"Decision {i}/{n}")
            steps+=1
        chosen+=route["choose"]
    result=dict(offline=True,deviceInputs=0,verifiedLive=False,deployable=False,matched=64,
                chosen=chosen,steps=steps,weights=routes["weights"],plan=digest(OUT/"plan.json"))
    sealed=OUT/"verified.json"
    if not sealed.exists():
        sealed.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
    require(result==read(sealed),"Changed replay")
    print(result)


if __name__=="__main__":
    replay()
