"""Local recording -> review -> offline supply classifier. Never touches live receipts."""
import argparse
from collections import Counter, deque
from contextlib import ExitStack, closing, contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory, NamedTemporaryFile

import cv2
import numpy as np

import ark_supply_vision as vision
from ark_video_decode import iter_frames, _source
from desktop_supply_review import regular

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "runs" / "vision" / "supply"
MODES = ("standard", "danger", "ultimate")
MAX_FRAME_BYTES = 512 * 1024 * 1024
MAX_ENTRIES = 2400
LABELS = frozenset((*vision.CLASSES, vision.UNKNOWN))


def need(ok, message="离线数据不完整或已被修改"):
    if not ok:
        raise ValueError(message)


def identifier(value):
    need(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}", value)
         and not re.fullmatch("(?i)con|aux|prn|nul|com[0-9]|lpt[0-9]", value),
         "请用简短的字母、数字、下划线或连字符作为匿名编号")
    return value.lower()


def folder_for(area, name):
    path = BASE / area / identifier(name)
    for node in [*reversed(path.parents), path]:
        if node == node.parent:
            continue
        if node.exists() or node.is_symlink():
            regular(node, directory=True)
    return path


def encoded(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False)+"\n").encode("utf8")


def read(path, limit=4*1024*1024):
    count = regular(path).st_size
    need(0 < count <= limit)
    data = path.read_bytes()
    need(len(data) == count)
    return data


@contextmanager
def create(area, name):
    final = folder_for(area, name)
    need(not final.exists(), "该名称已存在，请换一个新名称，保留旧版结果")
    final.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".import-", dir=final.parent) as temp:
        stage = Path(temp)/"new"
        stage.mkdir()
        yield stage
        need(not final.exists(), "目标已存在")
        stage.rename(final)


def collect(folder, frames, meta, *, dense=False):
    """Keep context around candidates and periodic negatives. No implicit labels."""
    recent = deque(maxlen=12)
    entries = []
    written = panels = seen = 0
    last = last_ms = active_until = -1
    next_background = 0

    def save(index, ms, frame, hint):
        nonlocal written
        need(len(entries) < MAX_ENTRIES, "超过 2400 张，请按起止时间分段导入")
        ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
        need(ok, "无法保存采样图")
        data = jpg.tobytes()
        written += len(data)
        need(written <= MAX_FRAME_BYTES, "本次图片超过 512 MiB，请缩短时间段")
        name = f"frame-{index:08}.jpg"
        (folder/name).write_bytes(data)
        entries.append(dict(file=name, index=index, ms=ms, hint=hint, sha256=sha256(data).hexdigest()))

    for index, ms, frame in frames:
        need(type(index) is int and last < index <= 99999999 and type(ms) is int and ms > last_ms
             and frame.shape == (720, 1280, 3) and frame.dtype == np.uint8, "异常的帧或时间戳")
        last, last_ms = index, ms
        seen += 1
        panel = vision.panel_hint(frame)
        while recent and recent[0][1] < ms-2000:
            recent.popleft()
        if panel:
            panels += 1
            active_until = ms+10000
            for row in recent:
                save(*row, "context")
            recent.clear()
        if panel or dense or ms <= active_until or ms >= next_background:
            hint = "panel" if panel else ("context" if ms <= active_until else "sample")
            save(index, ms, frame, hint)
            next_background = ms + 30000
        else:
            recent.append((index, ms, frame.copy()))
    need(entries, "没有读到该区间的画面")
    entries.sort(key=lambda row: row["index"])
    info = dict(meta, schema=1, offline=True, verifiedLive=False, dense=dense, decodedSamples=seen,
                panelHints=panels, saved=len(entries), imageBytes=written, entries=entries)
    raw = encoded(info)
    (folder/"frames.json").write_bytes(raw)
    write_labels(folder, sha256(raw).hexdigest(), {})
    return {k: v for k, v in info.items() if k != "entries"}


def scan(name, video, *, creator, match, mode, fps=2, start=0, end=None, crop=None, dense=False):
    need(mode in MODES, "需区分标准、险境和终极模拟")
    creator, match = identifier(creator), identifier(match)
    # Keep the file pinned for hashing and decoding. Never store its absolute
    # path, window title, linked account, or the identity of the streamer.
    with create("sets", name) as folder, ExitStack() as stack:
        _, f, unchanged = _source(video, stack)
        digest = file_digest(f, "sha256").hexdigest()
        unchanged()
        meta = dict(kind="video", creator=creator, match=match, mode=mode, sourceSha=digest,
                    fps=fps, start=start, end=end, crop=crop)
        with closing(iter_frames(video, fps=fps, start=start, end=end, crop=crop)) as frames:
            info = collect(folder, frames, meta, dense=dense)
        unchanged()
        return info


def write_labels(folder, digest, labels):
    need(all(key in LABELS for key in labels.values()), "标注不在约定类别中")
    need(sha256(read(folder/"frames.json")).hexdigest() == digest)
    with NamedTemporaryFile(dir=folder, delete=False, suffix=".tmp") as tmp:
        tmp.write(encoded(dict(framesSha=digest, labels=labels)))
    os.replace(tmp.name, folder/"labels.json")


def dataset(name):
    folder = folder_for("sets", name)
    raw = read(folder/"frames.json")
    info, review = json.loads(raw), json.loads(read(folder/"labels.json"))
    digest = sha256(raw).hexdigest()
    need(review["framesSha"] == digest and info["schema"] == 1 and info["mode"] in MODES
         and info["offline"] is True and info["verifiedLive"] is False
         and info["kind"] in ("video", "archive", "synthetic")
         and re.fullmatch("[0-9a-f]{64}", info["sourceSha"]))
    for key in ("creator", "match"):
        need(identifier(info[key]) == info[key])
    entries = info["entries"]
    need(0 < len(entries) == info["saved"] <= MAX_ENTRIES)
    names = set()
    index = ms = -1
    for row in entries:
        need(type(row["index"]) is int and index < row["index"] <= 99999999
             and type(row["ms"]) is int and row["ms"] > ms)
        index, ms = row["index"], row["ms"]
        need(row["file"] == f"frame-{index:08}.jpg" and row["hint"] in ("sample", "context", "panel")
             and re.fullmatch("[0-9a-f]{64}", row["sha256"]))
        names.add(row["file"])
    labels = review["labels"]
    need(isinstance(labels, dict) and labels.keys() <= names and all(v in LABELS for v in labels.values()))
    return folder, info, digest, labels


def frame_bytes(folder, row):
    raw = read(folder/row["file"], 3*1024*1024)
    need(sha256(raw).hexdigest() == row["sha256"], "帧内容已变化，需重新导入")
    return raw


def review(name, *, smoke=False):
    import ark_video_label
    folder, info, digest, labels = dataset(name)
    baseline = labels.copy()
    frames = {}
    for row in info["entries"]:
        frame_bytes(folder, row)
        frames[row["file"]] = row.copy()
        if info["kind"] == "archive":
            row["archive"] = True

    def save(updated):
        nonlocal baseline
        need(type(updated) is dict and updated.keys() <= frames.keys(), "标注不属于当前批次")
        # Review can remain open while another window edits the same set.
        # Recheck only changed JPGs, not the entire video, at every keystroke.
        for key in baseline.keys() | updated.keys():
            if baseline.get(key) != updated.get(key):
                frame_bytes(folder, frames[key])
        _, _, current, previous = dataset(name)
        need(current == digest and previous == baseline, "批次或标注已变更，请重新打开")
        write_labels(folder, digest, updated)
        baseline = updated.copy()

    ark_video_label.review(folder, info["entries"], labels, save, smoke=smoke)
    return dict(set=name, reviewed=dict(Counter(dataset(name)[3].values())))


def features(folder, row):
    image = cv2.imdecode(np.frombuffer(frame_bytes(folder, row), np.uint8), cv2.IMREAD_COLOR)
    need(image is not None and image.shape == (720, 1280, 3))
    return vision.describe(image), vision.signature(image), all(vision.panel_cues(image))


def samples(names, *, held_out=False):
    records, files, refs = [], {}, []
    for name in names:
        folder, info, digest, labels = dataset(name)
        need(not held_out or info["kind"] == "video", "历史拼接或合成数据不能作为独立录像验证")
        scope = {k: info[k] for k in ("creator", "match", "sourceSha", "mode", "kind")}
        added = 0
        for row in info["entries"]:
            label = labels.get(row["file"], vision.UNKNOWN)
            if label == vision.UNKNOWN:
                continue
            if row["sha256"] in files:
                need(files[row["sha256"]] == label, "同一帧有冲突标注")
                continue
            files[row["sha256"]] = label
            vec, stamp, panel = features(folder, row)
            records.append(dict(scope, file=row["file"], ms=row["ms"], label=label,
                                features=vec, signature=stamp, panel=panel))
            added += 1
        need(added > 0, f"{name} 缺少独立的明确标注")
        refs.append(dict(scope, dataset=name, framesSha=digest, labelsSha=sha256(encoded(labels)).hexdigest(),
                         counts=dict(Counter(labels.values())), unmarked=info["saved"]-len(labels),
                         unique=added))
    return records, refs


def train(name, train_sets, test_sets=()):
    need(len(train_sets) >= 1 and len(train_sets)+len(test_sets) <= 64)
    train_rows, left = samples(train_sets)
    test_rows, right = samples(test_sets, held_out=True)
    modes = {r["mode"] for r in left + right}
    need(len(modes) == 1, "不同模拟模式分别训练和评估")
    model, report = vision.experiment(train_rows, test_rows)
    model["mode"] = report["mode"] = modes.pop()
    raw = encoded(model)
    report.update(train=left, test=right, modelSha=sha256(raw).hexdigest())
    with create("models", name) as folder:
        (folder/"model.json").write_bytes(raw)
        (folder/"report.json").write_bytes(encoded(report))
    return dict(name=name, counts=report["trainCounts"], missing=report["missing"],
                heldOutFrames=len(test_rows), evaluation=report["heldOut"], offline=True, canClick=False)


def inspect(name, model_name):
    model_dir = folder_for("models", model_name)
    raw = read(model_dir/"model.json")
    need(sha256(raw).hexdigest() == json.loads(read(model_dir/"report.json"))["modelSha"])
    model = json.loads(raw)
    folder, info, _, _ = dataset(name)
    need(info["mode"] == model["mode"], "模型与录像模式不同")
    result = []
    for row in info["entries"]:
        vec, _, panel = features(folder, row)
        label, margin = vision.predict(model, vec, panel=panel)
        result.append(dict(file=row["file"], ms=row["ms"], suggestion=label, margin=margin))
    return dict(offline=True, canClick=False, receiptVerified=False, model=model_name, dataset=name, rows=result)



def main():
    parser = argparse.ArgumentParser(description="整局录像离线补给识别训练。只使用允许用于训练的本地文件。")
    actions = parser.add_subparsers(dest="action", required=True)
    ingest = actions.add_parser("scan", help="本地抽帧，保留补给候选前后画面")
    ingest.add_argument("name")
    ingest.add_argument("path")
    ingest.add_argument("--creator", required=True, help="同一录制者使用固定匿名编号")
    ingest.add_argument("--match", required=True, help="同一局在所有视角、剪辑中使用相同编号")
    ingest.add_argument("--mode", choices=MODES, required=True)
    ingest.add_argument("--fps", type=float, default=2.)
    ingest.add_argument("--start", type=float, default=0.)
    ingest.add_argument("--end", type=float)
    ingest.add_argument("--crop", nargs=4, type=int, metavar=("X", "Y", "W", "H"))
    ingest.add_argument("--dense", action="store_true", help="保留该时段每次采样，适合二次密采")
    label = actions.add_parser("review", help="逐帧人工标注")
    label.add_argument("name")
    fit = actions.add_parser("train", help="拟合离线分类器并按独立来源评估")
    fit.add_argument("name")
    fit.add_argument("--train", nargs="+", required=True)
    fit.add_argument("--test", nargs="+", default=[])
    score = actions.add_parser("inspect", help="仅输出逐帧建议，不修改标签")
    score.add_argument("name")
    score.add_argument("--model", required=True)
    args = parser.parse_args()
    cv2.setNumThreads(1)
    try:
        if args.action == "scan":
            result = scan(args.name, args.path, creator=args.creator, match=args.match, mode=args.mode,
                          fps=args.fps, start=args.start, end=args.end, dense=args.dense,
                          crop=tuple(args.crop) if args.crop else None)
        elif args.action == "review":
            result = review(args.name)
        elif args.action == "train":
            result = train(args.name, args.train, args.test)
        else:
            result = inspect(args.name, args.model)
    except (OSError, ValueError, KeyError, TypeError, cv2.error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
