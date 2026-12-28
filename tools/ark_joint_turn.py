"""Offline author-held-out recognition of the local turn text, never a game action."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ark_video_decode import use_local_vision
    use_local_vision()
    for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[key] = "1"

import cv2
import numpy as np

BOX = (850, 36, 944, 57)
SHAPES = {"self": (6, 26), "peer": (11, 12)}
THRESHOLD = 0.50
SCOPE = dict(offline=True, canClick=False, verifiedLive=False, supplyVerified=False,
             scope="turn-hint-only")


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    need(isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value), "需要小写 SHA-256")
    return value


def identifier(value):
    need(isinstance(value, str) and re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value)
         and not re.fullmatch("(?i)con|aux|prn|nul|com[0-9]|lpt[0-9]", value), "无效匿名编号")
    return value.lower()


def encoded(data):
    return (json.dumps(data, sort_keys=True, allow_nan=False, ensure_ascii=False) + "\n").encode()


def roi(raw):
    frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    need(frame is not None and frame.shape == (720, 1280, 3), "仅支持 1280×720 本地图片")
    left, top, right, bottom = BOX
    return frame[top:bottom, left:right].copy()


def read_image(path, expected=None):
    need(path.is_file() and 0 < path.stat().st_size <= 12*1024*1024, "图片不可用或过大")
    raw = path.read_bytes()
    if expected is not None:
        need(sha256(raw).hexdigest() == expected, "图片 SHA-256 不匹配")
    return roi(raw)


def load_samples(frames, labels, manifest):
    """Pin the labels, recordings and frame digests. No inferred author identities."""
    frames = frames.resolve(strict=True)
    meta = json.loads(manifest.read_bytes())
    raw = labels.read_bytes()
    need(sha256(raw).hexdigest() == digest(meta["labelsSha256"]), "标签 SHA-256 不匹配")
    clips, authors, matches, sources = {}, set(), {}, set()
    for spec in meta["clips"]:
        cid = identifier(spec["cid"])
        creator = identifier(spec["creator"])
        game = identifier(spec["match"])
        source = digest(spec["sourceSha"])
        need(source not in sources and cid not in clips, "重复录像或片段编号，请先合并")
        need(matches.setdefault(game, creator) == creator, "同一局不能跨作者留出")
        folder = frames / spec["cid"]
        need(folder.resolve(strict=True) == folder and folder.is_dir(), "图片目录不能是链接")
        done = folder / "done.json"
        if done.exists():
            need(done.resolve() == done and json.loads(done.read_bytes())["sourceSha"] == source,
                 "采样清单与录像摘要不一致")
        sources.add(source)
        clips[cid] = (creator, folder)
        authors.add(creator)
    need(len(authors) >= 2, "至少需要两位独立作者")
    folds = {name: f"g{i:02d}" for i, name in enumerate(sorted(authors), 1)}
    reviewed = {digest(key) for key in meta.get("reviewedNoPrompt", [])}
    seen, used, samples = set(), set(), []
    for line, text in enumerate(raw.splitlines(), 1):
        row = json.loads(text)
        cid, name = identifier(row["cid"]), row["file"]
        need(cid in clips and isinstance(name, str) and
             re.fullmatch(r"[a-zA-Z0-9_-]{1,96}\.(?:jpg|jpeg|png)", name), "无效片段或帧文件名")
        identifier(name.split(".")[0])
        key = digest(row["sha256"])
        need(key not in seen, "重复帧摘要，不能跨折或重复计权")
        seen.add(key)
        used.add(cid)
        creator, folder = clips[cid]
        path = folder/name
        need(path.resolve() == path, "帧文件不能是链接")
        img = read_image(path, key)
        label = row["turn"]
        need(label in ("self", "peer", "other", "unknown"), "无效轮次标注")
        if label == "unknown":
            if key not in reviewed:
                continue
            reviewed.remove(key)
            label = "other"
        samples.append((line, folds[creator], label, img))
    need(not reviewed and used == set(clips), "复核清单或片段清单含未对应项")
    return samples, sorted(folds.values()), len(seen)-len(samples)


def baseline(img):
    b, g, r = img.astype(np.int16).transpose(2, 0, 1)
    if ((b > 130) & (g > 90) & (b-r > 60) & (g-r > 50)).sum() >= 20:
        return "self"
    return "peer" if (img[4:].min(axis=2) > 110).sum() >= 35 else "other"


def normalize(a):
    a = a-a.mean()
    return a/max(1e-9, float(np.linalg.norm(a)))


def extract(img):
    """Find the first stroke row. Retain the lower part of the initial glyphs."""
    need(img.shape == (21, 94, 3) and img.dtype == np.uint8, "轮次裁片尺寸或类型不符")
    lum = img[:, :, :2].min(axis=2).astype(float)
    ink = lum >= 109
    rows = np.flatnonzero(ink.sum(axis=1) >= 4)
    if not rows.size:
        return "other", None
    top = int(rows[0])
    end = top+1
    while end < len(lum) and ink[end].any():
        end += 1
    pos = np.flatnonzero(ink[top:end].sum(axis=0) >= 2)
    if pos.size < 6 or end-top < 5:
        return "other", None
    x = int(pos[0])
    if top <= 1 and 6 <= end <= 14 and pos[-1]-x >= 23:
        role = "self"
    elif 2 <= top <= 11 and end >= 13 and end-top >= 9 and pos[-1]-x >= 9:
        role = "peer"
    else:
        return "abstain", None
    h, w = SHAPES[role]
    padded = np.pad(np.maximum(0, lum-82), ((4, 4), (4, 4)))
    tiles = []
    for y0 in range(end-h+3, end-h+6):
        for x0 in range(x+3, x+6):
            tiles.append(normalize(padded[y0:y0+h, x0:x0+w]))
    return role, tiles


def learn(samples, groups):
    templates = {}
    for label in SHAPES:
        means = []
        for group in groups:
            cues = []
            for _, author, target, img in samples:
                if author == group and label == target:
                    role, tiles = extract(img)
                    if role == label:
                        cues.append(tiles[4])
            need(cues, "每位作者均需可用的本人和队友提示")
            means.append(np.mean(cues, axis=0))
        center = normalize(np.mean(means, axis=0))
        need(np.linalg.norm(center) > 0.99, "字形模板无有效对比度")
        templates[label] = center.round(10).tolist()
    return dict(**SCOPE, schema=1, box=list(BOX), threshold=THRESHOLD,
                templates=templates, train=groups)


def predict(model, img):
    """Accept a local ROI. The returned hint cannot authorize an action."""
    need(all(model.get(k) is v if type(v) is bool else model.get(k) == v
             for k, v in SCOPE.items()) and model.get("schema") == 1 and
         model.get("box") == list(BOX) and model.get("threshold") == THRESHOLD,
         "无效的离线提示模型")
    templates = {}
    for label, shape in SHAPES.items():
        tpl = np.asarray(model["templates"][label], dtype=float)
        need(tpl.shape == shape and np.isfinite(tpl).all() and
             abs(np.linalg.norm(tpl)-1) < 1e-6, "无效的字形模板")
        templates[label] = tpl
    role, tiles = extract(img)
    score = None
    if tiles is not None:
        similarity = max(float((tile*templates[role]).sum()) for tile in tiles)
        score = round(similarity, 6)
        if similarity < THRESHOLD:
            role = "abstain"
    return dict(**SCOPE, candidate=role, similarity=score)


def scores(rows, key):
    matrix = {label: dict(Counter(r[key] for r in rows if r["target"] == label))
              for label in ("self", "peer", "other")}
    correct = sum(r[key] == r["target"] for r in rows)
    abstain = sum(r[key] == "abstain" for r in rows)
    return dict(n=len(rows), correct=correct, abstain=abstain, wrong=len(rows)-correct-abstain,
                peerAsSelf=matrix["peer"].get("self", 0), otherAsSelf=matrix["other"].get("self", 0),
                matrix=matrix)


def fit(frames, labels, manifest, out):
    need(not out.exists(), "请指定新的输出目录")
    samples, groups, skipped = load_samples(frames, labels, manifest)
    output, files = [], {}
    for held in groups:
        training = [s for s in samples if s[1] != held]
        model = learn(training, [g for g in groups if g != held])
        files[f"without-{held}.json"] = encoded(model)
        for line, group, target, img in samples:
            if group == held:
                output.append(dict(line=line, group=group, target=target, baseline=baseline(img),
                                   **predict(model, img)))
    by = dict(all=output, explicit=[r for r in output if r["target"] != "other"],
              noPrompt=[r for r in output if r["target"] == "other"])
    by.update({g: [r for r in output if r["group"] == g] for g in groups})
    summary = {name: {key: scores(rows, key) for key in ("baseline", "candidate")}
               for name, rows in by.items()}
    files["model.json"] = encoded(learn(samples, groups))
    files["oof.jsonl"] = b"".join(encoded(r) for r in output)
    report = dict(**SCOPE, skippedUnknown=skipped, summary=summary,
                  hashes={k: sha256(v).hexdigest() for k, v in files.items()})
    files["report.json"] = encoded(report)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp)/"result"
        stage.mkdir()
        for name, data in files.items():
            (stage/name).write_bytes(data)
        need(not out.exists(), "输出目录已存在")
        stage.rename(out)
    return report


def main():
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    parser = argparse.ArgumentParser(description="仅用本地图片研究轮次提示，不判定补给或执行操作")
    sub = parser.add_subparsers(dest="command", required=True)
    train = sub.add_parser("fit", help="按作者整局留出")
    train.add_argument("--frames", type=Path, required=True, help="含各匿名片段目录的根目录")
    train.add_argument("--labels", type=Path, required=True, help="JSONL，含 cid、file、sha256、turn")
    train.add_argument("--manifest", type=Path, required=True,
                       help="JSON，含 labelsSha256、clips（cid、creator、match、sourceSha），可选 reviewedNoPrompt")
    train.add_argument("--out", type=Path, required=True, help="新的结果目录")
    infer = sub.add_parser("predict", help="单张本地图片的只读提示")
    infer.add_argument("--model", type=Path, required=True)
    infer.add_argument("--image", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "fit":
            result = fit(args.frames, args.labels, args.manifest, args.out)
        else:
            result = predict(json.loads(args.model.read_bytes()), read_image(args.image))
    except (ValueError, TypeError, KeyError, OSError, AttributeError, cv2.error) as exc:
        parser.error(str(exc) if type(exc) is ValueError else "无法核实本地文件、标注或权重")
    print(encoded(result).decode(), end="")


if __name__ == "__main__":
    main()
