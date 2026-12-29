"""Find review frames in a local HUD recording. Predictions never become labels."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse
import json
import sys

if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from ark_video_decode import use_local_vision
    use_local_vision()

import cv2
import numpy as np
import ark_hud_replay as replay
from ark_joint_video import UNKNOWN, describe, identifier, _manifest, need, read, encoded, VERSION, CLASSES


def shortlist(rows, exclude, limit):
    """Space out review points and exclude previously reviewed neighbours."""
    need(type(limit) is int and 0<limit<=100 and all(type(t) is int and t>=0 for t in exclude))
    closed={s for t in exclude for s in range(t-5,t+6)}
    seen=set()
    kept=[]
    for row in sorted(rows,key=lambda r:(r["priority"],r["margin"],r["second"])):
        t=row["second"]
        if t in closed or row["sha256"] in seen:
            continue
        kept.append(row)
        seen.add(row["sha256"])
        closed.update(range(t-9,t+10))
        if len(kept)>=limit:
            break
    return sorted(kept,key=lambda r:r["second"])


def scan(folder, recipe, cid, prior, selected, reviewed, output, *, limit=24):
    need(not output.exists(),"请保留之前的复核清单")
    cid=identifier(cid)
    spec=json.loads(read(recipe))
    source=spec["sources"][cid]
    frames=_manifest(folder,cid,source)
    old, new=read(prior),read(selected)
    previous, current=map(json.loads,(old,new))
    need(previous["mode"]==current["mode"]==spec["mode"])
    need(previous.get("version")==VERSION and previous.get("canClick") is False and
         previous.get("offline") is True and previous.get("verifiedLive") is False and
         previous.get("classes")==list(CLASSES) and previous.get("margin")==replay.MARGIN)
    baseline=np.asarray(previous["coef"]),np.asarray(previous["bias"])
    chosen=replay.parameters(current)
    extract=replay.extractor(current["version"])
    exclude=[r["second"] for r in json.loads(read(reviewed)) if r["cid"]==cid]
    rows,stats=[],Counter()
    for entry in frames:
        t=entry["seconds"]
        raw=read(folder/cid/f"{t:05}.jpg")
        need(sha256(raw).hexdigest()==entry["sha256"])
        frame=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
        old_x=describe(frame)
        old_scores=old_x@baseline[0]+baseline[1]
        need(np.isfinite(old_scores).all())
        # The original predictor checks its own title and control gate.
        # Pass preconverted arrays to avoid rebuilding its model on every frame.
        before=replay.hud.predict(dict(previous,coef=baseline[0],bias=baseline[1]),old_x)
        x=extract(frame)
        after=replay.classify(chosen,x)
        scores=np.sort(x@chosen[0]+chosen[1])
        margin=float(scores[-1]-scores[-2])
        stats["frames"]+=1
        stats["changed"]+=int(before!=after)
        stats["abstained"]+=int(after==UNKNOWN)
        if before!=after:
            priority=0 if "readyButton" in (before,after) or "waiting" in (before,after) else 1
        elif after==UNKNOWN or margin<.4:
            priority=2
        else:
            continue
        rows.append(dict(cid=cid,second=t,sha256=entry["sha256"],previous=before,current=after,
                         priority=priority,margin=round(margin,5)))
    choices=shortlist(rows,exclude,limit)
    result=dict(offline=True,canClick=False,verifiedLive=False,requiresReview=True,cid=cid,
                sourceSha=source["sourceSha"],priorSha=sha256(old).hexdigest(),modelSha=sha256(new).hexdigest(),
                stats=dict(stats),items=choices)
    with output.open("xb") as stream:
        stream.write(encoded(result))
    return result


if __name__=="__main__":
    cv2.setNumThreads(1)
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("folder","recipe","cid","prior","selected","reviewed","output"):
        parser.add_argument(key,type=str if key=="cid" else Path)
    parser.add_argument("--limit",type=int,default=24)
    info=scan(**vars(parser.parse_args()))
    print(info["stats"],len(info["items"]))
