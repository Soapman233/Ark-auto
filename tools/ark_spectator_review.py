"""Flag possible spectator screens before labeling cached recording frames.

Read only local, normalized 1280x720 frames from ark_joint_video. Neither the
template nor this review is used by a live input controller. A low score says
nothing about ownership, button state, or the outcome of a click.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT/"runs/desktop/assessment091/gray/model.json"
PIN = "d9b3c4251372d44739dc4ffd4460c13df6bb372ab072d86d5f65dbb7e852fceb"


def make_scorer(model=MODEL):
    raw = model.read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("观战模板与已核对版本不符")
    import cv2
    import numpy as np

    saved = json.loads(raw)
    weights = np.asarray(saved["weights"], dtype=np.float32)
    if weights.shape != (24, 36) or not np.isfinite(weights).all():
        raise ValueError("观战模板尺寸或数值异常")
    bank = [cv2.resize(weights, None, fx=i/100, fy=i/100,
                       interpolation=cv2.INTER_LINEAR) for i in range(76, 125, 4)]

    def score(data):
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.shape != (720, 1280, 3):
            raise ValueError("需要已对齐的 1280×720 录像缓存帧")
        patch = image[584:668, 470:583]
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).astype(np.float32)
        detail = cv2.GaussianBlur(gray, (3, 3), .65) - cv2.GaussianBlur(gray, (0, 0), 3.2)
        best = 0.
        for template in bank:
            matches = cv2.matchTemplate(detail, template, cv2.TM_CCOEFF_NORMED)
            _, peak, _, (x, y) = cv2.minMaxLoc(matches)
            if peak > best:
                h, w = template.shape
                x, y = x + w//2, y + h//2
                if detail[y-7:y+8, x-12:x+13].std() >= 3.:
                    best = peak
        return round(best, 6)

    return score, saved["threshold"]


def review(folder, score, threshold, *, start=0, stop=None):
    index = (folder/"index.jsonl").read_bytes()
    rows = index.splitlines()
    end = len(rows) if stop is None else stop
    if not 0 <= start < end <= len(rows):
        raise ValueError("缓存时间范围无效")
    flagged = []
    for second in range(start, end):
        spec = json.loads(rows[second])
        if (not isinstance(spec, dict) or type(spec.get("seconds")) is not int
                or spec["seconds"] != second):
            raise ValueError(f"第 {second} 秒的帧索引不连续")
        data = (folder/f"{second:05d}.jpg").read_bytes()
        if not data or sha256(data).hexdigest() != spec.get("sha256"):
            raise ValueError(f"第 {second} 秒的帧与索引不符")
        similarity = score(data)
        if not 0 <= similarity <= 1:
            raise ValueError("观战评分异常")
        if similarity >= threshold:
            flagged.append(dict(seconds=second, sha256=spec["sha256"], similarity=similarity))
    return dict(offline=True, deviceInputs=0, label="needs_review", indexSha256=sha256(index).hexdigest(),
                start=start, stop=end, frames=end-start, threshold=threshold, flagged=flagged)


def main():
    parser = argparse.ArgumentParser(description="只读筛选疑似观战帧，供人工复核。未命中不能推断为本人操作。")
    parser.add_argument("cache", type=Path, help="含 index.jsonl 和逐秒 JPG 的单段录像缓存目录")
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--stop", type=int, help="截止秒数，不含此秒")
    args = parser.parse_args()
    try:
        score, threshold = make_scorer()
        report = review(args.cache, score, threshold, start=args.start, stop=args.stop)
    except (OSError, ValueError, ImportError) as error:
        parser.error(str(error))
    print(json.dumps(dict(report, modelSha256=PIN), ensure_ascii=False))


if __name__ == "__main__":
    main()
