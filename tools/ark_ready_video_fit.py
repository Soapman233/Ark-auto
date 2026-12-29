"""Fit an offline visibility probe on annotated, indexed joint video frames.

Two independent crops describe the visible button and waiting footer only.
The outputs are never action permissions, player identities or Ready receipts.
"""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[name] = "1"
    os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"

import cv2
import numpy as np

VERSION = "ready-visibility-1"
CLASSES = ("ready", "waiting", "other", "unknown")
LABEL = dict.fromkeys("NTSBPQ", "other") | dict.fromkeys("XFD", "unknown") | {"R":"ready", "W":"waiting"}
CONFIG = dict(version=VERSION, ridge=.025, score=.60, margin=.22,
              footerHigh=.60, footerLow=.40, labels=LABEL,
              button=[1070,70,1278,139], footer=[465,645,815,696])
SCOPE = dict(offline=True, deployed=False, verifiedLive=False, deviceInputs=0,
             purpose="HUD appearance only. No input, ownership, submission or Ready receipt.")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return sha256(data).hexdigest()


def write(path, value):
    with path.open("x", encoding="utf8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def crop(image, key):
    x, y, a, b = CONFIG[key]
    return image[y:b, x:a]


def features(roi, *, footer):
    """Measure fill, text and contrast without relying on a particular HUD skin."""
    b, g, r = cv2.split(roi.astype(np.float32))
    lo, hi = roi.min(2), roi.max(2)
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY).astype(np.float32)
    edges = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0))
    neutral = hi-lo <= 29
    masks = [
        (r > 135) & (r-g > 60) & (r-b > 35),
        (g-r > 11) & (g > 145) & (b > 135) & (r > 105) & (g < 223),
        (g-r > 37) & (b-r > 42) & (g > 100),
        neutral & (gray > 150) & (gray < 225),
        neutral & (gray > 72) & (gray <= 150),
        lo >= 178, lo >= 220, hi <= 83, edges > 140, edges > 260,
    ]
    w, h = (204,23) if footer else (76,22)
    out = []
    for mask in masks:
        # Max-pooling accommodates HUD offsets in videos with side borders.
        cells = cv2.boxFilter(mask.astype(np.float32), -1, (w,h),
                              borderType=cv2.BORDER_CONSTANT)[h//2:-(h//2),w//2:-(w//2)]
        out.extend([float(cells.max()), float(mask.mean())])
    out.extend(np.percentile(gray, [10,50,90,98])/255.)
    out.append(float(gray.std()/128.))
    return np.asarray(out, dtype=np.float64)


def describe(image, phase_features=None):
    button = features(crop(image, "button"), footer=False)
    if phase_features is not None:
        button = np.concatenate([button, phase_features(image)[:11]])
    return button, features(crop(image, "footer"), footer=True)


def fingerprints(image):
    tiny = cv2.resize(image, (32,18), interpolation=cv2.INTER_AREA).astype(np.int16)
    g = cv2.resize(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (9,8), interpolation=cv2.INTER_AREA)
    dh = int.from_bytes(np.packbits(g[:,1:] > g[:,:-1]).tobytes(), "big")
    pair = crop(image, "button").tobytes() + crop(image, "footer").tobytes()
    return digest(image.tobytes()), digest(pair), dh, tiny


def load(report, recipe, cache, phase_features=None):
    metadata = json.loads(report.read_bytes())
    sources = json.loads(recipe.read_bytes())
    require(sources["mode"]=="ultimate", "Wrong video mode")
    lookup = {}
    source_files = set()
    for cid, spec in sources["sources"].items():
        require(cid.isascii() and cid.isdecimal() and len(cid)>3, "Invalid recording id")
        directory = cache/("wide" if "view" in spec else "")/cid
        info = json.loads((directory/"done.json").read_bytes())
        raw = (directory/"index.jsonl").read_bytes()
        require(info["cid"]==cid and digest(raw)==info["indexSha"]==spec["indexSha"]
                and info["sourceSha"]==spec["sourceSha"], "Recording or index changed")
        require(info["sourceSha"] not in source_files, "Repeated video")
        source_files.add(info["sourceSha"])
        short = int(cid[:3])
        require(short not in lookup, "Ambiguous recording id")
        lookup[short] = cid, spec["creator"], directory, raw.splitlines()
    records, inputs, signatures, seen = [], [], [], set()
    for row in metadata["frames"]:
        cid, author, directory, lines = lookup[row["source"]]
        t = row["second"]
        require(type(t) is int and 0 <= t < len(lines) and (cid,t) not in seen, "Duplicate or invalid second")
        seen.add((cid,t))
        idx = json.loads(lines[t])
        code = row["code"]
        require(code in LABEL and row["visual"]==metadata["definitions"][code], "Unknown label")
        require(idx["seconds"]==t and idx["index"]==row["frame"] and idx["ms"]==row["ms"]
                and 0<=idx["ms"]-1000*t<100, "Timestamp mismatch")
        data = (directory/f"{t:05d}.jpg").read_bytes()
        require(digest(data)==idx["sha256"]==row["sha256"], "Frame changed")
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        require(image is not None and image.shape==(720,1280,3), "Unexpected image dimensions")
        inputs.append(describe(image,phase_features))
        signatures.append(fingerprints(image))
        records.append(dict(video=cid, author=author, second=t, segment=row["segment"],
                            sha256=row["sha256"], actual=LABEL[code], code=code,
                            note=row["note"], previouslyLabeled=bool(row["oldLabels"])))
    require(len(records)==metadata["summary"]["frames"] and len(set(r["video"] for r in records))==len(lookup),
            "Missing observations")
    return records, inputs, signatures


def duplicate_pairs(rows, sig):
    """Detect overlap, including recompressed near copies. No labels are used."""
    links = []
    for i,(pixel,hud,dh,small) in enumerate(sig):
        for j in range(i):
            old,other,dh2,small2 = sig[j]
            same = rows[i]["sha256"]==rows[j]["sha256"]
            near = (dh ^ dh2).bit_count() <= 4 and np.abs(small-small2).mean() <= 4
            if same or pixel==old or hud==other or near:
                links.append(dict(left=j,right=i,jpeg=same,pixel=pixel==old,hud=hud==other,near=bool(near),
                                  crossVideo=rows[i]["video"]!=rows[j]["video"]))
    return links


def ridge(x, y, segments, k):
    """Balance class mass, then balance segments within each class."""
    counts = Counter(zip(y, segments))
    groups = Counter(label for label,seg in counts)
    weight = np.array([1./(len(groups)*groups[label]*counts[label,seg]) for label,seg in zip(y,segments)])
    design = np.column_stack([x, np.ones(len(x))])
    gram = (design.T * weight) @ design
    reg = CONFIG["ridge"] * np.eye(len(gram))
    reg[-1,-1] = 0.
    targets = np.eye(k)[y]
    coef = np.linalg.solve(gram + reg, (design.T * weight) @ targets)
    return coef.tolist()


def fit(rows, inputs, train):
    segments = [(rows[i]["video"], rows[i]["segment"]) for i in train]
    labels = [CLASSES.index(rows[i]["actual"]) for i in train]
    require(0 in labels and 1 in labels and 3 not in labels, "Need both annotated button states")
    footer = [int(label==1) for label in labels]
    return dict(button=ridge(np.stack([inputs[i][0] for i in train]), labels, segments, 3),
                footer=ridge(np.stack([inputs[i][1] for i in train]), footer, segments, 2),
                support=dict(Counter(rows[i]["actual"] for i in train)),
                trainVideos=sorted(set(rows[i]["video"] for i in train)))


def classify(model, features):
    button = np.append(features[0],1.) @ model["button"]
    footer = float((np.append(features[1],1.) @ model["footer"])[1])
    best, second = np.argsort(-button)[:2]
    proposed = CLASSES[best]
    if button[best] < CONFIG["score"] or button[best]-button[second] < CONFIG["margin"]:
        reason = "ambiguousButton"
    elif proposed=="waiting" and footer < CONFIG["footerHigh"]:
        reason = "footerUnconfirmed"
    elif proposed!="waiting" and footer > CONFIG["footerLow"]:
        reason = "footerDisagrees"
    else:
        reason = "consistent"
    return dict(predicted=proposed if reason=="consistent" else "unknown", reason=reason,
                buttonScores=button.round(5).tolist(), waitingFooter=round(footer,5))


def metrics(predictions):
    matrix = {k:dict.fromkeys(CLASSES,0) for k in CLASSES}
    for record in predictions:
        matrix[record["actual"]][record["predicted"]] += 1
    known = [r for r in predictions if r["actual"]!="unknown"]
    accepted = [r for r in known if r["predicted"]!="unknown"]
    return dict(n=len(predictions), known=len(known), acceptedKnown=len(accepted),
                correctKnown=sum(r["actual"]==r["predicted"] for r in accepted),
                falseReady=sum(r["predicted"]=="ready" and r["actual"]!="ready" for r in predictions),
                falseWaiting=sum(r["predicted"]=="waiting" and r["actual"]!="waiting" for r in predictions),
                unknownRejected=matrix["unknown"]["unknown"], confusion=matrix)


def evaluate(rows, inputs, links, group, saved=None):
    weights, folds, all_predictions = {}, {}, {}
    known = {i for i,r in enumerate(rows) if r["actual"]!="unknown"}
    for held in sorted(set(r[group] for r in rows)):
        test = {i for i,r in enumerate(rows) if r[group]==held}
        drop = set()
        for pair in links:
            ids = {pair["left"],pair["right"]}
            if test & ids:
                drop.update((ids-test) & known)
        train = sorted(known-test-drop)
        require(all(rows[i][group]!=held for i in train), "Crossed validation boundary")
        model = fit(rows,inputs,train) if saved is None else saved[held]
        require(model["trainVideos"]==sorted(set(rows[i]["video"] for i in train)), "Training group changed")
        weights[held]=model
        predictions = {i:dict(rows[i], **classify(model,inputs[i])) for i in sorted(test)}
        all_predictions.update(predictions)
        folds[held]=dict(trainSupport=model["support"], excludedOverlap=sorted(drop),
                         **metrics(list(predictions.values())))
    predicted = [all_predictions[i] for i in range(len(rows))]
    wr = []
    for a,b in zip(predicted,predicted[1:]):
        if ((a["code"],b["code"])==("W","R") and a["video"]==b["video"]
                and a["segment"]==b["segment"] and a["second"]+1==b["second"]):
            wr.append(dict(video=a["video"], start=a["second"], end=b["second"],
                           pair=[a["predicted"],b["predicted"]],
                           bothCorrect=a["predicted"]=="waiting" and b["predicted"]=="ready"))
    cases = [r for r in predicted if r["predicted"]!=r["actual"] or r["note"] or r["code"] in "PQ"]
    return dict(overall=metrics(predicted), folds=folds, waitingThenReady=wr,
                hardOrUncertain=metrics([r for r in predicted if r["actual"] in ("other","unknown")]),
                keyCases=cases), predicted, weights


def main():
    parser = ArgumentParser(description=__doc__)
    for arg in ("report","recipe","cache","out"):
        parser.add_argument("--"+arg, type=Path, required=True)
    parser.add_argument("--verify", action="store_true", help="Use saved weights without refitting")
    parser.add_argument("--phase", action="store_true", help="Append the existing joint HUD phase descriptors")
    args = parser.parse_args()
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    pins = dict(labels=digest(args.report.read_bytes()), recipe=digest(args.recipe.read_bytes()))
    phase_features = None
    if args.phase:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import ark_joint_video
        phase_features = ark_joint_video.describe
        pins["phaseExtractor"] = digest(Path(ark_joint_video.__file__).read_bytes())
    rows, x, signatures = load(args.report,args.recipe,args.cache,phase_features)
    links = duplicate_pairs(rows,signatures)
    report = dict(**SCOPE, pins=pins, version=VERSION, n=len(rows),
                  videos=len(set(r["video"] for r in rows)), authors=len(set(r["author"] for r in rows)),
                  annotations=dict(Counter(r["code"] for r in rows)),
                  previouslyLabeled=sum(r["previouslyLabeled"] for r in rows),
                  duplicatePairs={k:sum(pair[k] for pair in links) for k in ("jpeg","pixel","hud","near","crossVideo")})
    model = dict(**SCOPE, config=CONFIG, pins=pins)
    predictions = {}
    if args.verify:
        model = json.loads((out/"weights.json").read_bytes())
        require(model["config"]==CONFIG and model["pins"]==pins, "Model protocol or input changed")
    for group in ("video","author"):
        stats, predicted, weights = evaluate(rows,x,links,group,model[group] if args.verify else None)
        report[group] = stats
        predictions[group] = predicted
        model[group] = weights
    train = [i for i,r in enumerate(rows) if r["actual"]!="unknown"]
    if not args.verify:
        model["all"] = fit(rows,x,train)
        write(out/"weights.json",model)
    report["weightsSha256"]=digest((out/"weights.json").read_bytes())
    outputs = {"duplicates.json":links,"predictions.json":predictions,"metrics.json":report}
    for name,value in outputs.items():
        if args.verify:
            require(json.loads((out/name).read_bytes())==value, "Result differs: "+name)
        else:
            write(out/name,value)
    print(json.dumps(dict(verified=args.verify, video=report["video"]["overall"],
                          author=report["author"]["overall"], overlaps=report["duplicatePairs"]), indent=2))


if __name__=="__main__":
    main()
