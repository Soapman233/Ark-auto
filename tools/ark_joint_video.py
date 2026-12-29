"""Sample reviewed local matches and train a small, offline HUD phase classifier."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import ExitStack, closing
from hashlib import sha256, file_digest
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ark_video_decode import use_local_vision
    use_local_vision()

import cv2
import numpy as np
from ark_supply_video import encoded, identifier, need, read, regular
from ark_supply_vision import check_splits, signature
from ark_video_decode import _source, iter_frames

VERSION = "ark-joint-hud-v4"
CLASSES = ("readyButton", "waiting", "battle", "other")
UNKNOWN = "unknown"
LIMIT = 8000
MARGIN = .22


def sample(root, video, cid):
    """One frame per second. Only a complete decode makes the folder visible."""
    dest = Path(root)/identifier(cid)
    need(not dest.exists(), "已有同名录像批次")
    dest.parent.mkdir(exist_ok=True, parents=True)
    regular(dest.parent, directory=True)
    with TemporaryDirectory(dir=dest.parent) as tmp, ExitStack() as stack:
        _, handle, stable = _source(video, stack)
        digest = file_digest(handle, "sha256").hexdigest()
        stage = Path(tmp)/"frames"
        stage.mkdir()
        count = 0
        with closing(iter_frames(video, fps=1)) as frames, (stage/"index.jsonl").open("xb") as fp:
            for n, (idx, ms, image) in enumerate(frames):
                need(1000*n <= ms < 1000*(n+1), "抽帧时间不连续")
                count += 1
                ok, jpg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 94])
                need(ok)
                data = jpg.tobytes()
                (stage/f"{n:05}.jpg").write_bytes(data)
                fp.write((json.dumps(dict(seconds=n, index=idx, ms=ms, sha256=sha256(data).hexdigest()))+"\n").encode())
        stable()
        need(count > 0, "录像没有可用画面")
        index = read(stage/"index.jsonl")
        info = dict(cid=dest.name, sourceSha=digest, samples=count, lastMs=ms, indexSha=sha256(index).hexdigest())
        (stage/"done.json").write_bytes(encoded(info))
        need(not dest.exists())
        stage.rename(dest)
        return info


def _channels(roi):
    return roi.astype(np.float32).transpose(2, 0, 1)


def _transition(frame):
    # End-of-battle and joint defence banners can outlast the counter. Require
    # a long stripe, not just a few orange tiles or a white combat effect.
    banner = frame[312:388, 644:810]
    b, g, r = _channels(banner)
    orange = (r > 175) & (g < 155) & (b < 90)
    b, g, r = _channels(frame[278:450, 554:828])
    purple = (b > 112) & (b > g+45) & (b > r+15)
    light = (banner.min(2) > 126) & (np.ptp(banner, axis=2) < 40)
    return ((orange.mean() > .2 and orange.mean(1).max() > .8)
            or (light.mean() > .35 and purple.mean(1).max() > .8))


def describe(frame):
    """Use the phase title, button and a centre stripe indicator only."""
    need(frame is not None and frame.shape == (720, 1280, 3) and frame.dtype == np.uint8,
         "需要 1280×720 横屏 BGR 画面")
    header = frame[7:53, 562:718]
    control = frame[73:139, 1100:1280]
    b, g, r = _channels(header)
    white = (header.min(2) > 165).mean()
    dark = (header.mean(2) < 75).mean()
    warm = ((r > 140) & (r-b > 65) & (r-g > 6)).mean()
    mint_text = ((b > 140) & (g > 140) & (r < g-10) & (r > 100)).mean()
    title = .045 < white < .20 and dark > .55 and warm < .025
    b, g, r = _channels(control)
    red = ((r > 140) & (r-g > 65) & (r-b > 35)).mean()
    mint = ((r > 105) & (g > 148) & (g < 220) & (g-r > 11) & (b > 140) & (b-g < 10)).mean()
    # Spectating can dim a grey cancel button to the green skin's palette.
    # A green control needs a matching title, not just a tinted background.
    coloured = red > .17 or (mint > .08 and mint_text > .015)
    bright = (control.min(2) > 134).mean()
    # No button is common during a transition or when spectating. Require
    # some actual strokes in the button area before inferring a waiting state.
    grey = cv2.cvtColor(control, cv2.COLOR_BGR2GRAY)
    edges = cv2.Sobel(grey, cv2.CV_32F, 1, 0)
    strokes = (np.abs(edges) > 150).mean()
    texture = min(1, strokes*10)
    has_control = title and strokes > .035 and bright > .025
    parts = [np.array([2*_transition(frame), 2*title, 2*(title and coloured),
                       2*(has_control and not coloured), min(1, warm*16), min(1, white*13),
                       texture, title*texture, title*(1-texture),
                       min(1, dark*1.8), min(1, bright*6)*.5])]
    for roi in (header, control):
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0,1,2], None, [12,3,3], [0,180,0,256,0,256])
        parts.append(np.sqrt(hist.ravel()/hsv.shape[0]/hsv.shape[1])*.65)
        grid = cv2.resize(roi, (14,5), interpolation=cv2.INTER_AREA).astype(float)/255
        parts.append((grid-.25).ravel()*.04)
    return np.concatenate(parts)


def _manifest(root, cid, spec):
    need(identifier(cid) == cid)
    directory = root/cid
    regular(directory, directory=True)
    info = json.loads(read(directory/"done.json"))
    if "layout" in info or "hudOnly" in info:
        need(info.get("layout") == "wide-1920x872-v1" and info.get("hudOnly") is True
             and info.get("canClick") is False, "不支持此画幅或用途")
    index = read(directory/"index.jsonl")
    need(info["cid"] == cid and info["indexSha"] == spec["indexSha"] == sha256(index).hexdigest()
         and info["sourceSha"] == spec["sourceSha"] and len(info["sourceSha"]) == 64
         and info["sourceSha"] == bytes.fromhex(info["sourceSha"]).hex())
    frames = [json.loads(line) for line in index.splitlines()]
    need(0 < len(frames) == info["samples"] and info["lastMs"] == frames[-1]["ms"])
    prev, stamp = -1, -1
    for i, entry in enumerate(frames):
        need(i == entry["seconds"] and type(entry["index"]) is int and entry["index"] > prev
             and type(entry["ms"]) is int and entry["ms"] > stamp and 1000*i <= entry["ms"] < 1000*(i+1))
        prev, stamp = entry["index"], entry["ms"]
    return frames


def load_rows(root, spec, labels, *, describe_frame=describe):
    """Require labels bound to a reviewed source, never infer them from file titles."""
    root = Path(root)
    regular(root, directory=True)
    need(spec["mode"] in ("standard","danger","ultimate"))
    need(0 < len(labels) <= LIMIT)
    sources = spec["sources"]
    need(1 <= len(sources) <= 128 and len(sources) <= len(labels))
    indices = {cid:_manifest(root, cid, row) for cid,row in sources.items()}
    need(len(set(s["sourceSha"] for s in sources.values())) == len(sources))
    reviewed, hashes, rows = {}, {}, []
    for row in labels:
        cid, sec, label = row["cid"], row["second"], row["label"]
        need(cid in sources and type(sec) is int and 0 <= sec < len(indices[cid]))
        need(label in (*CLASSES, UNKNOWN) and reviewed.setdefault((cid,sec), label) == label,
             "同一秒不得有冲突标注")
        if label == UNKNOWN:
            continue
        source, record = sources[cid], indices[cid][sec]
        digest = record["sha256"]
        need("sha256" not in row or row["sha256"] == digest, "标注与原始画面不符")
        if digest in hashes:
            need(hashes[digest] == (cid,label), "重复帧跨越不同录像或标签")
            continue
        data = read(root/cid/f"{sec:05}.jpg")
        need(digest == sha256(data).hexdigest())
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        need(image is not None)
        hashes[digest] = (cid,label)
        rows.append(dict(cid=cid, second=sec, ms=record["ms"], sha256=digest, label=label,
                         match=identifier(source["match"]), creator=identifier(source["creator"]),
                         sourceSha=source["sourceSha"], features=describe_frame(image), signature=signature(image)))
    need(set(sources) == {r["cid"] for r in rows}, "存在没有有效标注的录像")
    return rows


def fit(rows, mode):
    """Equal class weight, then equal creator and match weight within a class."""
    counts = Counter((r["label"], r["creator"], r["match"]) for r in rows)
    games = Counter((c,a) for c,a,_ in counts)
    authors = Counter(c for c,a in games)
    need(set(authors) == set(CLASSES), "缺少必需的整备、等待、战斗或其他标签")
    w = np.asarray([1/(len(CLASSES)*authors[c]*games[c,a]*counts[c,a,g])
                    for c,a,g in ((r["label"],r["creator"],r["match"]) for r in rows)])
    x = np.vstack([r["features"] for r in rows])
    y = np.eye(len(CLASSES))[[CLASSES.index(r["label"]) for r in rows]]
    center, mean = w @ x, w @ y
    a = (x-center)*np.sqrt(w[:,None])
    b = (y-mean)*np.sqrt(w[:,None])
    if len(a) < a.shape[1]:
        coef = a.T @ np.linalg.solve(a @ a.T + .01*np.eye(len(a)), b)
    else:
        coef = np.linalg.solve(a.T @ a + .01*np.eye(a.shape[1]), a.T @ b)
    return dict(version=VERSION, mode=mode, offline=True, canClick=False, verifiedLive=False,
                classes=list(CLASSES), margin=MARGIN, coef=coef.tolist(), bias=(mean-center@coef).tolist())


def predict(model, x):
    need(model.get("version") == VERSION and model.get("canClick") is False
         and model.get("offline") is True and model.get("verifiedLive") is False
         and model.get("classes") == list(CLASSES) and model.get("margin") == MARGIN)
    coef, bias = np.asarray(model["coef"]), np.asarray(model["bias"])
    need(coef.shape == (len(x),len(CLASSES)) and bias.shape == (len(CLASSES),))
    scores = x @ coef + bias
    need(np.isfinite(scores).all())
    best, second = scores.argsort()[-2:][::-1]
    gap = scores[best]-scores[second]
    label = CLASSES[best]
    transition, title, coloured, waiting = x[:4]
    if transition and label != "other":
        return UNKNOWN
    if (label == "readyButton" and not (title and coloured)) or (label == "waiting" and not waiting):
        return UNKNOWN
    return label if gap >= MARGIN and scores[best] >= .5 else UNKNOWN


def evaluate(model, rows):
    matrix = {label:{c:0 for c in (*CLASSES, UNKNOWN)} for label in CLASSES}
    errors = []
    for r in rows:
        guess = predict(model, r["features"])
        matrix[r["label"]][guess] += 1
        if guess != r["label"]:
            errors.append(dict(cid=r["cid"], second=r["second"], actual=r["label"], predicted=guess))
    return dict(heldOut=len(rows), counts=dict(Counter(r["label"] for r in rows)), confusion=matrix,
                correct=len(rows)-len(errors), unknown=sum(m[UNKNOWN] for m in matrix.values()),
                falseReady=sum(matrix[k]["readyButton"] for k in CLASSES if k!="readyButton"), errors=errors)


def _model(rows, mode):
    model = fit(rows, mode)
    model["trainingSources"] = sorted({r["sourceSha"] for r in rows})
    return model


def _holdout(rows, mode, held):
    base = [r for r in rows if r["creator"] not in held]
    test = [r for r in rows if r["creator"] in held]
    need(base and test and held == {r["creator"] for r in test}, "请指定独立作者的整局录像")
    check_splits(base, test)
    model = _model(base, mode)
    return model, dict(heldOutCreators=sorted(held), trainCounts=dict(Counter(r["label"] for r in base)),
                       modelSha=sha256(encoded(model)).hexdigest(), **evaluate(model, test))


def train(folder, recipe, labels, output, *, crossfit=False):
    """Crossfit reports out-of-fold predictions, never scores the all-data refit."""
    output = Path(output)
    need(not output.exists(), "保留旧模型，请选择新目录")
    raw, annotations = read(recipe), read(labels)
    spec = json.loads(raw)
    rows = load_rows(folder, spec, json.loads(annotations))
    mode = spec["mode"]
    report = dict(offline=True, canClick=False, verifiedLive=False, mode=mode, version=VERSION,
                  recipeSha=sha256(raw).hexdigest(), labelsSha=sha256(annotations).hexdigest())
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)/"model"
        stage.mkdir()
        if crossfit:
            need(not spec.get("heldOutCreators"), "交叉验证会重拟合全部样本，请使用没有预留作者的独立清单")
            folds = []
            for i, author in enumerate(sorted({r["creator"] for r in rows})):
                fold, metrics = _holdout(rows, mode, {author})
                name = f"fold-{i+1}.json"
                (stage/name).write_bytes(encoded(fold))
                folds.append(dict(file=name, **metrics))
            matrix = {a: {b: sum(f["confusion"][a][b] for f in folds)
                          for b in (*CLASSES, UNKNOWN)} for a in CLASSES}
            totals = {k: sum(f[k] for f in folds) for k in ("heldOut","correct","unknown","falseReady")}
            need(totals["heldOut"] == len(rows))
            model = _model(rows, mode)
            report.update(evaluation="development-leave-one-creator-out", folds=folds,
                          confusion=matrix, allDataRefitEvaluated=False, **totals,
                          modelSha=sha256(encoded(model)).hexdigest(),
                          trainCounts=dict(Counter(r["label"] for r in rows)))
        else:
            held = {identifier(a) for a in spec["heldOutCreators"]}
            model, metrics = _holdout(rows, mode, held)
            report.update(evaluation="creator-holdout", **metrics)
        (stage/"model.json").write_bytes(encoded(model))
        (stage/"report.json").write_bytes(encoded(report))
        need(not output.exists())
        stage.rename(output)
    return report


def main():
    parser = ArgumentParser(description="多人界面离线训练，不能驱动游戏")
    sub = parser.add_subparsers(dest="task", required=True)
    scan = sub.add_parser("sample")
    scan.add_argument("root", type=Path)
    scan.add_argument("video", type=Path)
    scan.add_argument("cid")
    for task in ("train", "crossfit"):
        fit_cmd = sub.add_parser(task)
        for field in ("root", "recipe", "labels", "output"):
            fit_cmd.add_argument(field, type=Path)
    predict_cmd = sub.add_parser("predict")
    predict_cmd.add_argument("model", type=Path)
    predict_cmd.add_argument("image", type=Path)
    args = parser.parse_args()
    cv2.setNumThreads(1)
    if args.task == "sample":
        report = sample(args.root, args.video, args.cid)
    elif args.task == "predict":
        model = json.loads(read(args.model))
        image = cv2.imdecode(np.frombuffer(read(args.image), dtype=np.uint8), cv2.IMREAD_COLOR)
        report = dict(predicted=predict(model, describe(image)), offline=True, canClick=False)
    else:
        report = train(args.root, args.recipe, args.labels, args.output, crossfit=args.task == "crossfit")
    print(encoded(report).decode("utf8"))


if __name__ == "__main__":
    main()
