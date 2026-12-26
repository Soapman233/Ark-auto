"""Single-decision counterfactuals from real solo preparation logs. No controller."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json, os, sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_desktop_squad import make_worker, styles, DesktopSidecar, KIT, ROOT, APP
from desktop_reverse import Reverse
from harness.catalog import load, NEWSIM_VERSION, NEWSIM_CATALOG
from harness.decision import checkpoint_backend

def main():
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                      OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2")
    os.chdir(KIT)
    model=KIT/"models/alpha-ark/econ-v0.3.0"
    sc=DesktopSidecar(str(KIT/"engines/newsim-lifted"),version=NEWSIM_VERSION,**checkpoint_backend(model).engine_options)
    try:
        Worker=make_worker(model,load(NEWSIM_CATALOG),sc)
        style=next(s for s in styles if s["id"]=="vision")
        files={}
        counts=Counter()
        rows=[]
        for name in ("20261222-015924-n17","trial10-n18-r1","trial10-n18-r8","trial10-n18-r15b"):
            path=ROOT/"runs/desktop"/name/"live/alpha-ark/game00/decisions.jsonl"
            raw=path.read_bytes()
            files[name]=sha256(raw).hexdigest()
            for index,line in enumerate(raw.splitlines(),1):
                d=json.loads(line)
                if d.get("decision")!="prep" or "state" not in d: continue
                st=d["state"]
                own=st["self"]
                rnd=st["match"]["round"]
                data=dict(state=st,kw=dict(phase="econ",stats=dict(steps=0,buys=0,refreshes=0,sells=0),
                               fielded=[],benched=[],frozen=bool(own["shop"]["frozen"])))
                req=dict(style=style["id"],mode="solo",device="adb",modeId=st["config"]["modeId"],
                         stageId=st["match"]["stageId"],round=rnd,commander=own["bandId"],reverse=True)
                live=Worker(data,style,req,prior=False)
                live.a.multi=False
                live.clock=live.state._deadline=None
                live.facts["multi"]=False
                live.state.shop_level=own["shop"]["level"]
                live.reverse=Reverse()
                live.io_decide()
                override=live.row.get("decisionSource")=="reverse"
                cmd=live.command
                if override:
                    assert cmd["name"] in ("buy","level","end"),cmd
                    if cmd["name"]=="buy":
                        p=own["shop"]["slots"][cmd["slot"]]
                        assert not p["sold"] and p["kind"]=="chess" and p["price"]<own["funds"]
                    counts[cmd["name"]]+=1
                assert not live.reverse.trades and not live.reverse.trade
                rows.append(dict(archive=name,line=index,round=rnd,mode=req["modeId"],original=live.row["alphaArk"]["action"],
                                 issued=cmd,changedByReverse=override,note=live.reverse.note))
        assert len(rows)==212 and counts["buy"]>0
        doc=dict(offline=True,verifiedLive=False,deviceInputs=0,
                 assumptions="Recorded model inputs used as observed states. No FREE proof, no simulated follow-through. "
                             "Independent decisions with fresh action counters, trace IDs and style vision.",
                 files=files,decisions=len(rows),overrides=counts,rows=rows)
        out=Path(os.environ.get("ARK_EVIDENCE_OUTPUT", ROOT/"runs/desktop/assessment056"))/"reverse-opening"
        out.mkdir(exist_ok=True, parents=True)
        (out/("archive-source.json" if APP==ROOT else "archive-bundle.json")).write_text(
                json.dumps(doc,ensure_ascii=False,indent=2),encoding="utf8")
        print("PASS",len(rows),counts)
    finally:
        sc.close()
        sc.p.wait(timeout=6)
        sc.p.stdin.close()
        sc.p.stdout.close()

if __name__=="__main__": main()
