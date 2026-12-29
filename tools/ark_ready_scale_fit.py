"""Choose five HUD glyph scales per class from other authors only. Offline experiment."""
from collections import Counter
from pathlib import Path
import argparse
import json
import os
import sys

if __name__ == "__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    for env in ("OMP_NUM_THREADS","NUMEXPR_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
        os.environ[env]="1"

import cv2
import numpy as np
import ark_ready_video_refit as fit

SCALES=fit.DENSE_SCALES
CLASSES=("ready","waiting","bar")


def learn(similarities,videos):
    """Equal weight per recording. Greedily improve the best positive response."""
    m=np.asarray(similarities,dtype=np.float64)
    fit.need(m.shape==(len(videos),len(SCALES)) and videos and np.isfinite(m).all()
             and m.min()>=0 and m.max()<=1, "No usable training similarities")
    counts=Counter(videos)
    weights=np.array([1/counts[k] for k in videos])
    selected=[SCALES.index(1.)]
    defaults=[SCALES.index(v) for v in fit.SCALES]
    best=m[:,selected[0]]
    while len(selected)<5:
        gain=weights @ np.maximum(0,m-best[:,None])
        options=(j for j in range(len(SCALES)) if j not in selected)
        idx=max(options,key=lambda j:(round(float(gain[j]),10),j in defaults,
                                      min(abs(j-k) for k in selected),-j))
        selected.append(idx)
        best=np.maximum(best,m[:,idx])
    return sorted(selected)


def select(bank,indices):
    return {k:[t for j,t in enumerate(group) if j%len(SCALES) in indices[k]]
            for k,group in bank.items()}


def train(model,rows,images,used,author):
    fit.need(len(used)==len(set(used)) and all(type(i) is int and 0<=i<len(rows)
             and rows[i]["author"]!=author and rows[i]["split"] in ("legacy","train")
             and rows[i]["actual"]!="unknown" for i in used),"Author or label leakage")
    fit.need(fit.templates(rows,images,used)==model["templates"], "Inconsistent training rows")
    full=fit.expand(model["templates"],dense=True)
    picked={}
    # A training image trivially matches its own recording's mean at
    # scale 1. Calibrate against templates from different authors only.
    foreign={}
    for author_id in {rows[i]["author"] for i in used}:
        other=[i for i in used if rows[i]["author"]!=author_id]
        fit.need(other,"No independent calibration sources")
        foreign[author_id]=fit.expand(fit.templates(rows,images,other),dense=True)
    for name in CLASSES:
        examples=[i for i in used if rows[i]["actual"]==("waiting" if name=="bar" else name)]
        scores=[]
        for i in examples:
            items=foreign[rows[i]["author"]][name]
            scores.append([fit.evidence(images[i],{name:items[j::len(SCALES)]})[name]
                           for j in range(len(SCALES))])
        picked[name]=learn(scores,[rows[i]["video"] for i in examples])
    return picked,select(full,picked)


def run(args):
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    rows,features,images,_,_=fit.gather(args)
    folder=args.refit
    weights=fit.read(folder/"weights.json")
    meta=fit.read(folder/"metrics.json")
    fit.need(weights["pins"]==meta["pins"] and not weights["deployed"] and weights["offline"]
             and all(weights["pins"][k]==fit.sha(getattr(args,k)) for k in
                     ("baseline","recipe","labels","report")), "Changed refit inputs")
    predicted=[]
    grids={}
    for author,model in weights["models"].items():
        used=meta["folds"][author]["trainingRows"]
        fit.need(fit.base.fit(rows,features,used)=={k:v for k,v in model.items() if k!="templates"},
                 "Model does not match its training fold")
        chosen,bank=train(model,rows,images,used,author)
        grids[author]={k:[SCALES[j] for j in v] for k,v in chosen.items()}
        for i,r in enumerate(rows):
            if r["author"]!=author or r["split"]=="train":
                continue
            fit.need(r["video"] not in model["trainVideos"],"Training video in test")
            sim=fit.evidence(images[i],bank)
            p,reason=fit.confirm(sim,features[i],fit.base.classify(model,features[i]))
            predicted.append(dict(i=i,video=r["video"],second=r["second"],author=author,split=r["split"],
                                actual=r["actual"],code=r["code"],predicted=p,reason=reason,similarity=sim))
    fit.need(sorted(r["i"] for r in predicted)==[i for i,r in enumerate(rows) if r["split"]!="train"],
             "Missing held decisions")
    results={s:fit.summary([r for r in predicted if r["split"]==s]) for s in ("legacy","hold")}
    result=dict(offline=True,deviceInputs=0,deployed=False,verifiedLive=False,
                weights=fit.sha(folder/"weights.json"),split=fit.sha(folder/"metrics.json"),
                scales=grids,results=results,predictions=predicted)
    output=args.out
    data=(json.dumps(result,sort_keys=True,indent=2,ensure_ascii=False,allow_nan=False)+"\n").encode()
    if args.verify or output.exists():
        fit.need(output.read_bytes()==data,"Scale fit changed")
    else:
        output.parent.mkdir(parents=True,exist_ok=True)
        with output.open("xb") as f:
            f.write(data)
    print(fit.sha(output))
    for s,r in results.items():
        print(s,*(r[k] for k in ("known","correctKnown","acceptedKnown","unknownAccepted",
              "falseReady","falseWaiting")),sum(c["complete"] for c in r["waitingThenReady"]))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("report","labels","baseline","recipe","cache","refit","out"):
        parser.add_argument("--"+key,type=Path,required=True)
    parser.add_argument("--verify",action="store_true")
    run(parser.parse_args())
