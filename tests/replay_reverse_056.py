"""Replay a simulator trace through the shipped solo model and command path, with no controller."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json, os, sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_desktop_squad import make_worker, styles, DesktopSidecar, KIT, ROOT, APP
from desktop_reverse import Reverse

BASE=ROOT/"runs/desktop/assessment056/reverse-opening"
def replay(Worker, path, device, style):
    raw=path.read_bytes()
    src=json.loads(raw)
    assert src["offline"] and src["deviceInputs"]==0 and not src["errors"] and src["matchedPrior"]
    mode=src["modeId"]
    assert 10<=int(mode.split("_")[-1])<=20
    assert style["status"]=="rules"
    plugin=Reverse()
    log=[]
    stats=dict(steps=0,buys=0,refreshes=0,sells=0)
    for i,step in enumerate(src["steps"]):
        st=deepcopy(step["state"])
        assert step["before"]["funds"]==st["self"]["funds"]
        assert st["config"]["modeId"]==mode
        own=st["self"]
        rnd=st["match"]["round"]
        data=dict(state=st,kw=dict(phase="econ",stats=stats,fielded=[],benched=[],frozen=False))
        req=dict(style=style["id"],mode="solo",device=device,modeId=mode,stageId=st["match"]["stageId"],
                 round=rnd,commander=own["bandId"],reverse=True)
        live=Worker(data,style,req,prior=False)
        live.a.multi=False
        live.clock=live.state._deadline=None
        live.facts["multi"]=False
        live.state.shop_level=own["shop"]["level"]
        live.reverse=plugin
        price=own["shop"]["refreshPrice"]
        if price==0 and own["shop"]["freeRefreshes"]>0:
            plugin.free_view=live.observed
        elif price==1:
            plugin.paid_view=live.observed
        live.io_decide()
        a=step["action"]
        args=step["args"]
        assert step["receipt"]["ok"]
        cmd=dict(name=a)
        if a=="buy":
            cmd.update(slot=args[0])
            slot=own["shop"]["slots"][args[0]]
            receipt=dict(submitted=True,slot=args[0],id=slot["id"],price=slot["price"],fundsBefore=own["funds"],round=rnd)
        elif a=="equip":
            cmd.update(itemUid=args[0],targetUid=args[1])
            receipt=dict(consumed=True,item=args[0],target=args[1])
        elif a=="sell":
            cmd.update(uid=args[0])
            pos=next(j for j,v in enumerate(own["hand"]) if v and v["uid"]==args[0])
            receipt=dict(name=step["name"],price=1,handSlot=pos)
        else:
            assert a=="refresh"
            receipt=dict(clicked=True,action=a,before=dict(round=rnd,funds=own["funds"]))
        assert live.row.get("decisionSource")=="reverse" and live.command==cmd,(i,cmd,live.command,plugin.note,live.report.doc)
        plugin.receipt(live,dict(live.row,result=receipt))
        log.append(dict(command=live.command,original=live.row["proposedCommand"],funds=own["funds"],inferMs=live.row["inferMs"]))
        stats.update(live.backend.counts)
        stats["steps"]+=1
    plugin._verify(src["post"]["self"])
    assert not plugin.pending and not plugin.trade and plugin.trades==3 and plugin.profit==3
    return dict(device=device,style=style["id"],source=path.name,sha256=sha256(raw).hexdigest(),sourceMode=src["modeId"],
        adapterMode=mode,modeRemapped=mode!=src["modeId"],seed=src["seed"],trades=plugin.trades,
        profit=plugin.profit,freeRefreshes=plugin.rolls,actions=len(log),steps=log)

def main():
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                      OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2")
    os.chdir(KIT)
    from harness.catalog import load, NEWSIM_VERSION, NEWSIM_CATALOG
    from harness.decision import checkpoint_backend
    model=KIT/"models/alpha-ark/econ-v0.3.0"
    catalog=load(NEWSIM_CATALOG)
    sc=DesktopSidecar(str(KIT/"engines/newsim-lifted"),version=NEWSIM_VERSION,**checkpoint_backend(model).engine_options)
    try:
        Worker=make_worker(model,catalog,sc)
        paths=[BASE/"trace-stash10vhm-mode_single_10-64113844.json"]
        rows=[replay(Worker,path,d,style) for path in paths for d in ("adb","pc") for style in styles if style["status"]=="rules"]
        assert len(rows)==26 and all(r["actions"]==27 and r["freeRefreshes"]==15 for r in rows)
        out=dict(offline=True,deviceInputs=0,verifiedLive=False,rows=rows,
                 qualification="Engine states after setup. Synthetic FREE evidence and receipts. "
                               "Original N10 fixture with no mode remapping.")
        directory=Path(os.environ.get("ARK_EVIDENCE_OUTPUT", BASE.parent))/"reverse-opening"
        directory.mkdir(exist_ok=True, parents=True)
        (directory/("bridge-source.json" if APP==ROOT else "bridge-bundle.json")).write_text(
            json.dumps(out,ensure_ascii=False,indent=2),encoding="utf8")
        print("PASS",len(rows),"replays",sum(r["actions"] for r in rows),"actions")
    finally:
        sc.close()
        sc.p.wait(timeout=6)
        sc.p.stdin.close()
        sc.p.stdout.close()

if __name__=="__main__": main()
