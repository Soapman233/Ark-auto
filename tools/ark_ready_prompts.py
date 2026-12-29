"""Find candidate Ready dialogs and similar negatives in indexed local recordings.

An offline triage tool only. Similarity does not establish a click, ownership,
the active round or whether the confirmation was accepted.
"""
from hashlib import sha256
from pathlib import Path
import json
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT/"runs/vision/joint077"
RECIPE = ROOT/"runs/vision/joint081/recipe.json"
OUTPUT = ROOT/"runs/desktop/assessment088/prompts"
REF = "1a74c276a3c769a2a0ea6006a297774477a1ec53fe88f263caafd3e0b32ab09b"
# Locate the question, cost warning, left label and right label separately.
BOXES = ((573,281,708,316),(477,317,802,351),(266,446,377,499),(893,444,1007,499))


def require(value, message):
    if not value:
        raise ValueError(message)


def load(path, digest):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest()==digest, "Frame digest differs")
    im = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_REDUCED_GRAYSCALE_2)
    require(im.shape==(360,640), "Unregistered view")
    return im


def scores(image, ref):
    values = []
    for x,y,a,b in BOXES:
        target = ref[y//2:b//2,x//2:a//2]
        window = image[y//2-5:b//2+5,x//2-6:a//2+6]
        score = cv2.matchTemplate(window,target,cv2.TM_CCOEFF_NORMED)
        values.append(round(float(score.max()),5))
    return values


def study():
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    ref = load(CACHE/"44152785851/00506.jpg", REF)
    recipe = json.loads(RECIPE.read_bytes())
    labels, scans, sources = {}, [], set()
    for cid,spec in recipe["sources"].items():
        folder = CACHE/("wide" if "view" in spec else "")/cid
        done = json.loads((folder/"done.json").read_bytes())
        index = (folder/"index.jsonl").read_bytes()
        require(done["cid"]==cid and sha256(index).hexdigest()==done["indexSha"]==spec["indexSha"]
                and done["sourceSha"]==spec["sourceSha"] and done["sourceSha"] not in sources, "Stale archive")
        sources.add(done["sourceSha"])
        rows = [json.loads(r) for r in index.splitlines()]
        require(len(rows)==done["samples"] and rows, "Partial archive")
        result = []
        for i,r in enumerate(rows):
            require(r["seconds"]==i and (i==0 or rows[i-1]["ms"]<r["ms"]), "Timeline")
            values = scores(load(folder/f"{i:05}.jpg",r["sha256"]),ref)
            result.append(dict(video=cid,second=i,ms=r["ms"],scores=values))
        scans.extend(result)
        labels[cid] = dict(samples=len(result), title=[t["second"] for t in result if t["scores"][0]>=.55],
                           message=[t["second"] for t in result if t["scores"][1]>=.55],
                           buttons=[t["second"] for t in result if min(t["scores"][2:])>=.55],
                           candidates=[t["second"] for t in result if min(t["scores"])>=.55],
                           near=sorted(result,key=lambda t:min(t["scores"]),reverse=True)[:4])
        print(cid,len(result),{k:len(v) for k,v in labels[cid].items() if type(v) is list},flush=True)
    OUTPUT.mkdir(exist_ok=True,parents=True)
    for f,v in [("scores",scans),("index",dict(sources=labels,frames=len(scans),reference=REF,
                                       deviceInputs=0,offline=True,verifiedLive=False,canClick=False))]:
        data = (json.dumps(v,ensure_ascii=False,sort_keys=True)+"\n").encode()
        p = OUTPUT/(f+".json")
        if p.exists():
            require(p.read_bytes()==data, "Reproduction differs")
        else:
            with p.open("xb") as stream:
                stream.write(data)


if __name__=="__main__":
    study()
