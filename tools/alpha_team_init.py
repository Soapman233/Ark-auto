"""Create a local, neutral team/pool initialization and test it on a four-seat trace.

No device, desktop settings, optimizer or old checkpoint is modified. This file
is for experiments only. The JS runtime does not consume teammate tensors.
"""
import argparse
from contextlib import ExitStack
import json
import sys
from pathlib import Path
from alpha_coop_eval import HOME,OUT,SOURCE,ENGINE,BASE,TEST,config,run,verify,HASHES,META,digest

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--debug-build",action="store_true")
    args=ap.parse_args()
    net=HOME/"econ-v0.3.2.pt"
    gen=HOME/"placement-v0.2.0.genrs"
    for p in (TEST,gen,BASE):verify(p,HASHES[p])
    verify(net,"2fa480abd517b53e0f01b73ceb3ebe4f52fd7a4e514e204d55493cb09e7a143a")
    spec=Path(str(TEST)+".json")
    verify(spec,META)
    verify(Path(str(BASE)+".json"),META)
    meta=json.loads(spec.read_bytes())
    if meta.get("team") or meta.get("pool"): raise ValueError("Expected a non-team checkpoint")
    engine=HOME/"target/debug/sh_env.exe" if args.debug_build else ENGINE
    if not engine.exists():raise FileNotFoundError(engine)
    sys.path.insert(0,str(SOURCE/"training/econ/full/attn"))
    import torch
    import numpy as np
    from model import AttnNet,pad_team,pad_emb
    from tokens import Run
    torch.manual_seed(5426)
    torch.set_num_threads(1)
    checkpoint=torch.load(net,map_location="cpu",weights_only=True)["net"]
    params={k:meta[k] for k in ("d","heads","layers","ffn","dyn")}
    seat=AttnNet(**params).eval()
    seat.load_state_dict(pad_emb(dict(checkpoint),seat),strict=True)
    buf=bytearray()
    for k,shape in meta["tensors"]:
        p=seat.state_dict()[k]
        if list(p.shape)!=shape:raise ValueError("Unexpected parameter shape "+k)
        buf.extend(p.detach().cpu().numpy().astype("<f4").tobytes())
    if bytes(buf)!=TEST.read_bytes():raise ValueError("PyTorch parameters differ from CPU release")
    team=AttnNet(**params,team=True,pool=True).eval()
    team.load_state_dict(pad_team(dict(seat.state_dict()),team),strict=True)
    root=OUT/"team-init"/engine.parent.name
    root.mkdir(parents=True,exist_ok=True)
    flags=dict(config(gen),SH_TOK="1",SH_LITE="0",SH_NO_OBS="1",SH_POOL_FEAT="1")
    import tempfile
    with tempfile.TemporaryDirectory(dir=root) as tmp, ExitStack() as mappings:
        rd=Path(tmp)/"sample"
        sample,_=run(rd,flags,TEST,1,542601234,1,engine)
        trace=Run(str(rd),obs=False)
        # Windows prevents unlinking trajectory files while their mappings
        # are live, including views held by the last decision in the loop.
        for data in vars(trace).values():
            if isinstance(data,np.memmap):
                mappings.callback(data._mmap.close)
        if trace.tmu is None or trace.tmf is None or trace.tp is None:raise ValueError("Missing team state")
        cd=np.fromfile(rd/"cd.f16",dtype=np.float16).reshape(trace.K,meta["dyn"])
        cy=np.fromfile(rd/"cY.u8",dtype=np.uint8)
        if len(cy)!=trace.K:raise ValueError("Candidate indexing changed")
        checked=active=0
        maxdiff=0.
        def batch(arr,dtype):
            return torch.tensor(np.array(arr),dtype=dtype).unsqueeze(0)
        for s in range(trace.N):
            if trace.kc[s]<2:continue
            lo,hi=trace.koff[s:s+2]
            start,end=trace.toff[s:s+2]
            ti,tf,cp,_=trace.step(s)
            b={k:batch(v[lo:hi],torch.long) for k,v in dict(ct=trace.ct,cA=trace.cA,cB=trace.cB,cI=trace.cI,cY=cy).items()}
            b.update(ti=batch(ti,torch.long),tf=batch(tf,torch.float32),cp=batch(cp,torch.long),
                     cd=batch(cd[lo:hi],torch.float32),tmask=torch.ones(1,len(ti),dtype=torch.bool),
                     cmask=torch.ones(1,hi-lo,dtype=torch.bool))
            with torch.no_grad():
                expected=seat(b)
                b.update(tmu=batch(trace.tmu[s],torch.long),tmf=batch(trace.tmf[s],torch.float32),
                         tp=batch(trace.tp[start:end],torch.float32))
                actual=team(b)
                for a,e in zip(actual,expected):
                    if not torch.isfinite(a).all() or not torch.equal(a,e):raise ValueError("Non-neutral output at "+str(s))
                    maxdiff=max(maxdiff,(a-e).abs().max().item())
                checked+=1
                active+=int(bool(torch.count_nonzero(b["tmu"])) and bool(torch.count_nonzero(b["tp"])))
        if not checked or not active:raise ValueError("No informative decisions")
        weights=root/"alpha032-team-pool-init.pt"
        torch.save({"net":team.state_dict()},weights)
        info=dict(offline=True,deviceInputs=0,verifiedLive=False,trained=False,source=digest(net),
                  cpuParametersMatch=True,seed=542601234,build=engine.parent.name,steps=trace.N,candidates=trace.K,
                  sample=sample,checkedDecisions=checked,nonemptyTeamAndPool=active,maxAbsError=maxdiff,
                  initialization=digest(weights),newParameters=[k for k in team.state_dict() if k not in seat.state_dict()])
        (root/"summary.json").write_text(json.dumps(info,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
        print("Matched",checked,"multi-candidate decisions, including",active,"with team and pool input")
if __name__=="__main__":main()
