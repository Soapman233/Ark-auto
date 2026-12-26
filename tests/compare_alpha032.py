"""Offline A/B. Two separate native sidecars, no controller, no deployed model changes."""
import hashlib,json,math,os,sys
from pathlib import Path
from statistics import median

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
from test_desktop_alliance import (KIT,DesktopSidecar,make_worker,recaptured,run_one,MODE,IDS,SAMPLES)
from test_desktop_squad import sample,squad

OUT=ROOT/"runs/desktop/assessment054/alpha032"
UP=ROOT/".runtime/upstream/alpha-ark-v0.3.2"
OLD=KIT/"models/alpha-ark/econ-v0.3.0"
NEW=UP/"econ-v0.3.2"
OLD_SHA="ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131"
NEW_SHA="2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c"
META_SHA="b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6"
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def timings(ms):
    return dict(n=len(ms),medianMs=round(median(ms),2),p95Ms=sorted(ms)[math.ceil(.95*len(ms))-1],maxMs=max(ms))

def compare(path,cat):
    from harness.catalog import NEWSIM_VERSION
    from harness.decision import checkpoint_backend
    from harness.adapters.alpha import AlphaPolicy,AlphaBackend
    class Offline032(AlphaPolicy):
        # Reuse the original request, encoding, candidate, and action paths.
        # Only the versioned model asset differs. No deployment configuration.
        def __init__(self,p):
            if p!=NEW or sha(p)!=NEW_SHA or sha(Path(str(p)+".json"))!=META_SHA:
                raise ValueError("Invalid v0.3.2 experiment weights")
            self.checkpoint=p
    def factory(p):
        if p!=path:raise ValueError("Mixed policy versions")
        return checkpoint_backend(p) if p==OLD else AlphaBackend(Offline032(p))
    sc=DesktopSidecar(str(KIT/"engines/newsim-lifted"),version=NEWSIM_VERSION,**factory(path).engine_options)
    items,team,skipped=[],[],[]
    try:
        worker=make_worker(path,cat,sc,backend_factory=factory)
        for n in range(8):
            for idx,sid in enumerate(IDS):
                start=449000000+(n*13+idx)*500
                if not json.loads((SAMPLES/f"{start}.json").read_bytes())["first"]:
                    skipped.append(start)
                    continue
                row,_=recaptured(sid,cat.for_mode(MODE),n,"valid")
                for device in ("adb","pc"):
                    off,pre=run_one(worker,sc,row,device,False)
                    on,post=run_one(worker,sc,row,device,True)
                    assert off==on
                    dec=post["decision"]
                    items.append(dict(style=sid,seed=row["seed"],device=device,action=on["prediction"]["action"],
                        count=on["prediction"]["count"],command=on["command"],score=dec and dec["score"],
                        proposal=dec and dec["alternative"],wouldChange=bool(dec and dec["wouldChange"]),
                        inferMs=post["inferMs"],offMs=pre["inferMs"]))
        for name in ("court-buy-yes","leithanien-buy-no","adapted-leithanien-buy-yes","adapted-court-protect-yes",
                     "court-protect-yes","adapted-court-offer-yes","adapted-court-offer-no"):
            for dev in ("adb","pc"):
                for enabled in (False,True):
                    data,style,req=sample(name)
                    live=worker(data,style,dict(req,squad10=enabled,device=dev),seconds=100)
                    if data["kw"]["phase"]=="offer":live.io_reward_decide()
                    else:live.io_decide()
                    pred=live.row["alphaArk"]
                    q=pred.get("squad10")
                    assert enabled or q is None
                    team.append(dict(case=name,device=dev,enabled=enabled,action=pred["action"],
                       command=live.command,scored=q is not None,adopted=bool(q and q["accepted"])))
        assert not squad._current.get()
    finally:
        sc.close()
        sc.p.wait(timeout=6)
        sc.p.stdin.close()
        sc.p.stdout.close()
    assert len(skipped)==4 and len(items)==200 and len(team)==28
    assert all(a["seed"]==b["seed"] and a["action"]==b["action"] for a,b in zip(items[::2],items[1::2]))
    result=dict(version=path.name,sha256=sha(path),skipped=skipped,scored=sum(r["score"] is not None for r in items),
        suggested=sum(r["wouldChange"] for r in items),timing=timings([r["inferMs"] for r in items]),
        byDevice={d:timings([r["inferMs"] for r in items if r["device"]==d]) for d in ("adb","pc")},
        squadScored=sum(r["scored"] for r in team),squadAccepted=sum(r["adopted"] for r in team))
    print(result,flush=True)
    return dict(result,records=items,squad=team)

def main():
    if not __debug__:raise RuntimeError("Assertions required")
    os.environ.update(PATH=str(KIT/"runtime")+os.pathsep+os.environ["PATH"],OMP_NUM_THREADS="2",
                      OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="2")
    os.chdir(KIT)
    from harness.catalog import load
    assert sha(OLD)==OLD_SHA and sha(NEW)==NEW_SHA
    assert sha(Path(str(OLD)+".json"))==sha(Path(str(NEW)+".json"))==META_SHA
    OUT.mkdir(parents=True,exist_ok=True)
    cat=load()
    old,new=[compare(p,cat) for p in (OLD,NEW)]
    delta=[]
    for a,b in zip(old["records"],new["records"]):
        for k in ("seed","style","device","count"):assert a[k]==b[k]
        if a["device"]=="adb":
            delta.append(dict(seed=a["seed"],style=a["style"],change=a["action"]!=b["action"],
                     commandChanged=a["command"]!=b["command"],recommendationChanged=a["wouldChange"]!=b["wouldChange"]))
    teamDelta=[a["case"] for a,b in zip(old["squad"],new["squad"])
        if a["device"]=="adb" and a["enabled"] and a["command"]!=b["command"]]
    report=dict(offline=True,deviceInputs=0,verifiedLive=False,old=old,new=new,openings=104,distinctCompared=len(delta),
       inferenceCount=(len(new["records"])*2+len(new["squad"]))*2,changes=sum(r["change"] for r in delta),
       commandChanges=sum(r["commandChanged"] for r in delta),squadCommandChanges=teamDelta,
       byStyle={s:dict(pairs=sum(r["style"]==s for r in delta),
         changed=sum(r["change"] for r in delta if r["style"]==s)) for s in IDS},delta=delta)
    assert len(delta)==len({r["seed"] for r in delta})==100
    (OUT/"desktop.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")
    print("Changed actions",report["changes"],"commands",report["commandChanges"],"squad changes",teamDelta)
if __name__=="__main__":main()
