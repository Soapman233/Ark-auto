"""Offline HUD refit with author exclusion and a separately labeled diagnostic set.

No timestamps, prior predictions, author IDs or neighboring frames are model inputs.
No recognized state authorizes an input, proves a click or identifies a player.
"""
import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[key]="1"
    os.environ["OPENCV_OPENCL_RUNTIME"]="disabled"
    if os.name=="nt":
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1),0x4000)

import cv2
import numpy as np
import ark_joint_video
import ark_ready_video_fit as base

ARMS = ("frozen", "more", "text")
SCALES = (.80, .90, 1., 1.08, 1.18)
DENSE_SCALES = tuple(i / 100 for i in range(80, 119))
LABELS = {**base.LABEL, "J":"other", "O":"other"}
VERSION = "ready-visible-refit-1"
need = base.require


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    return base.digest(p.read_bytes())


def patches(image):
    """Keep only high-frequency strokes in the control and waiting bar regions."""
    def strokes(crop):
        v = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
        return v-cv2.GaussianBlur(v, (7,7), 1.6)
    return strokes(image[62:144,1060:1280]), strokes(image[628:712,403:875])


def gather(args):
    marks, recipe = read(args.labels), read(args.recipe)
    need(marks["schema"]=="joint-visible-v2", "Unexpected label protocol")
    weights = read(args.baseline)
    need(weights["pins"] == dict(labels=sha(args.report), recipe=sha(args.recipe),
                                  phaseExtractor=sha(Path(ark_joint_video.__file__)))
         and weights["config"]==base.CONFIG and weights["offline"] and not weights["deployed"],
         "The reference protocol or recording manifest changed")
    old, features, sig = base.load(args.report, args.recipe, args.cache, ark_joint_video.describe)
    rows = [dict(r,split="legacy") for r in old]+marks["samples"]
    known = {}
    for cid,spec in recipe["sources"].items():
        directory = args.cache/("wide" if "view" in spec else "")/cid
        index = (directory/"index.jsonl").read_bytes()
        need(base.digest(index)==spec["indexSha"], "Recording frame index changed")
        known[cid]=(directory,index.splitlines(),spec["creator"])
    images, seen = [],set()
    for i,r in enumerate(rows):
        v,t = r["video"],r["second"]
        directory,lines,author = known[v]
        need(type(t) is int and 0<=t<len(lines) and r["author"]==author and (v,t) not in seen,
             "Wrong author, duplicate or invalid frame")
        seen.add((v,t))
        item = json.loads(lines[t])
        data = (directory/f"{t:05d}.jpg").read_bytes()
        need(item["seconds"]==t and base.digest(data)==item["sha256"]==r["sha256"]
             and LABELS[r["code"]]==r["actual"], "Invalid annotation or mismatched digest")
        bgr = cv2.imdecode(np.frombuffer(data, dtype=np.uint8),cv2.IMREAD_COLOR)
        need(bgr is not None and bgr.shape==(720,1280,3), "Invalid BGR frame")
        images.append(patches(bgr))
        if i>=len(old):
            need(r["split"] in ("train","hold") and type(r["old081"]) is bool
                 and item["ms"]==r["ms"] and item["index"]==r["frame"], "Unbound sample")
            features.append(base.describe(bgr, ark_joint_video.describe))
            sig.append(base.fingerprints(bgr))
    need(len(rows)==len(features)==len(sig) and isinstance(features,list), "Missing features")
    return rows,features,images,base.duplicate_pairs(rows,sig),weights["author"]


def templates(rows, patches_by_id, train):
    """Each prototype is the mean of strong text strokes from one training video."""
    parts=defaultdict(list)
    for i in train:
        r=rows[i]
        button,bar=patches_by_id[i]
        label=r["actual"]
        if label in ("ready","waiting"):
            parts[label,r["video"]].append(button[32:52,118:186])
        if label=="waiting":
            parts["bar",r["video"]].append(bar[37:56,155:335])
    out=defaultdict(list)
    for (label,_),items in sorted(parts.items()):
        # Normalise per sample so brighter skins cannot dominate the average.
        ordered=sorted(items,key=lambda a:float(a.std()),reverse=True)
        selected=ordered[:max(1,round(len(items)*.6))]
        mean=np.mean([a/max(1.,float(a.std())) for a in selected],axis=0)
        out[label].append(np.rint(mean*100).astype(np.int16).tolist())
    need(set(out)=={"bar","ready","waiting"}, "Missing training HUD templates")
    return dict(out)


def expand(bank, *, dense=False):
    scales = DENSE_SCALES if dense else SCALES
    return {name:[cv2.resize(np.asarray(template,dtype=np.float32),None,fx=factor,fy=factor,
                             interpolation=cv2.INTER_LINEAR)
                  for template in entries for factor in scales] for name,entries in bank.items()}


def evidence(patches_by_id, bank):
    scores={}
    for name,items in bank.items():
        image=patches_by_id[int(name=="bar")]
        best=0.
        for template in items:
            lo,hi,*_=cv2.minMaxLoc(cv2.matchTemplate(image,template,cv2.TM_CCOEFF_NORMED))
            # Contrast reverses between bright and dark button text. The
            # waiting footer always has light lettering on a darker plate.
            best=max(best,hi, -lo if name!="bar" else 0.)
        scores[name]=round(best,5)
    return scores


def confirm(sc, features, pred):
    """Check for conflicting signals on the same frame, never infer an action."""
    ready, waiting, bar = sc["ready"],sc["waiting"],sc["bar"]
    transition,title,coloured,_ = features[0][-11:-7]
    if title and not transition:
        if ready>=.52 and ready-waiting>=.08:
            return ("ready","glyph") if bar<.38 and coloured else ("unknown","readyConflict")
        if waiting>=.52 and waiting-ready>=.08:
            return ("waiting","glyph") if bar>=.55 else ("unknown","cancelConflict")
    guess=pred["predicted"]
    if guess=="other" and bar<.38:
        return guess,"other"
    if title and not transition and guess=="ready" and coloured and bar<.38:
        return guess,"corroborated"
    if title and not transition and guess=="waiting" and bar>=.55:
        return guess,"corroborated"
    return "unknown","unconfirmed"


def summary(items):
    lookup={(a["video"],a["second"]):a for a in items}
    wr=[]
    for (v,t),a in lookup.items():
        b=lookup.get((v,t+1))
        if b and (a["code"],b["code"])==("W","R"):
            wr.append(dict(video=v,second=t, pair=[a["predicted"],b["predicted"]],
                           complete=(a["predicted"],b["predicted"])==("waiting","ready")))
    return dict(**base.metrics(items), waitingThenReady=wr,
                unknownAccepted=sum(r["actual"]=="unknown" and r["predicted"]!="unknown" for r in items),
                hardNegativeAsButton=sum(r["actual"]=="other" and r["predicted"] in ("ready","waiting")
                                         for r in items))


def run(args):
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    rows,x,images,pairs,frozen=gather(args)
    pins={k:sha(getattr(args,k)) for k in ("labels","report","recipe","baseline")}
    pins["features"]=sha(Path(ark_joint_video.__file__))
    pins["base"]=sha(Path(base.__file__))
    out=args.out
    out.mkdir(parents=True,exist_ok=True)
    saved=read(out/"weights.json") if args.verify else None
    dense = getattr(args, "dense", False)
    if saved is not None:
        need(saved.get("scales") == (list(DENSE_SCALES) if dense else None),
             "Verification scale grid does not match saved weights")
    kept={i for i,r in enumerate(rows) if r["actual"]!="unknown" and r["split"]!="hold"}
    potential={i for i,r in enumerate(rows) if r["split"]=="hold" and not r["old081"]}
    neighbors=defaultdict(set)
    for edge in pairs:
        a,b=edge["left"],edge["right"]
        neighbors[a].add(b)
        neighbors[b].add(a)
    novel={i for i in potential if not any(rows[j]["split"]!="hold" for j in neighbors[i])}
    # Greedy thinning maintains fixed ordering and never uses the labels.
    sparse=set()
    for i in sorted(novel):
        if not (neighbors[i]&sparse):
            sparse.add(i)
    pool={"legacy":lambda i:rows[i]["split"]=="legacy","hold":lambda i:rows[i]["split"]=="hold",
          "notPreviouslyMarked":lambda i:i in potential,"novel":lambda i:i in novel,
          "sparse":lambda i:i in sparse}
    models,folds={},{}
    predictions={arm:[] for arm in ARMS}
    for author in sorted(set(a["author"] for a in rows)):
        test={i for i,r in enumerate(rows) if r["author"]==author and r["split"]!="train"}
        train={i for i in kept if rows[i]["author"]!=author}
        overlap={j for i in test for j in neighbors[i]} & train
        dropped=set(overlap)
        # Thin adjacent near copies only within the same visible state. The
        # original fit remains immutable for the frozen branch.
        reps=set()
        for i in sorted(train-overlap):
            if any(rows[j]["actual"]==rows[i]["actual"] for j in neighbors[i]&reps):
                dropped.add(i)
            else:
                reps.add(i)
        used=sorted(reps)
        expect=sorted({rows[i]["video"] for i in used})
        held=set(rows[i]["video"] for i in test)
        need(not held.intersection(expect) and not held.intersection(frozen[author]["trainVideos"]),
             "Same author in train and test")
        if saved is None:
            model=base.fit(rows,x,used)
            model["templates"]=templates(rows,images,used)
        else:
            model=saved["models"][author]
        need(model["trainVideos"]==expect, "Wrong training videos")
        models[author]=model
        expanded=expand(model["templates"], dense=dense)
        folds[author]=dict(trainingSupport=model["support"],trainingRows=used,
                           droppedCopies=sorted(dropped-overlap),heldOverlap=sorted(overlap),
                           testVideos=sorted(held))
        for i in sorted(test):
            r=rows[i]
            before=base.classify(frozen[author],x[i])
            more=base.classify(model,x[i])
            sim=evidence(images[i],expanded)
            result,reason=confirm(sim,x[i],more)
            for method,detail in (("frozen",before),("more",more),
                                  ("text",dict(similarity=sim,predicted=result,reason=reason))):
                predictions[method].append(dict(i=i,video=r["video"],second=r["second"],author=author,
                                               split=r["split"],code=r["code"],actual=r["actual"],**detail))
    metrics={arm:{} for arm in ARMS}
    for name,select in pool.items():
        for arm,records in predictions.items():
            compare=[r for r in records if select(r["i"])]
            metrics[arm][name]=dict(**summary(compare),
                byAuthor={author:summary([r for r in compare if r["author"]==author]) for author in folds})
    reference=read(args.baseline.with_name("predictions.json"))["author"]
    first={(r["video"],r["second"]):r["predicted"] for r in reference}
    old=[r for r in predictions["frozen"] if r["split"]=="legacy"]
    need(len(first)==len(old) and all(first[r["video"],r["second"]]==r["predicted"] for r in old),
         "Could not reproduce old predictions")
    model_blob=dict(version=VERSION,pins=pins,**base.SCOPE,models=models)
    stats=dict(version=VERSION,pins=pins,**base.SCOPE,folds=folds,metrics=metrics,
               overlaps={k:sum(pair[k] for pair in pairs) for k in ("jpeg","pixel","hud","near","crossVideo")})
    if dense:
        model_blob["scales"] = stats["scales"] = list(DENSE_SCALES)
    errors={arm:[r for r in group if r["actual"]!=r["predicted"]] for arm,group in predictions.items()}
    for file,artifact in (("weights",model_blob),("predictions",predictions),("metrics",stats),
                          ("errors",errors),("overlaps",pairs)):
        target=out/(file+".json")
        if args.verify:
            need(read(target)==artifact, "Not reproducible: "+file)
        else:
            base.write(target,artifact)
    print("Verified" if args.verify else "Fitted",VERSION)
    for name in pool:
        for arm in ARMS:
            r=metrics[arm][name]
            print(name,arm,*(r[k] for k in ("n","known","acceptedKnown","correctKnown","falseReady",
                                             "falseWaiting","unknownAccepted","hardNegativeAsButton")),
                  sum(a["complete"] for a in r["waitingThenReady"]),len(r["waitingThenReady"]))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("report","labels","baseline","recipe","cache","out"):
        parser.add_argument("--"+key,type=Path,required=True)
    parser.add_argument("--verify",action="store_true")
    parser.add_argument("--dense", action="store_true",
                        help="Use 39 template scales from 0.80 through 1.18 instead of five")
    run(parser.parse_args())
