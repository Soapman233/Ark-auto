"""Offline, small linear scene classifier. No gameplay or command interface."""
from collections import Counter
import cv2
import numpy as np

CLASSES = ("other", "peer", "self", "selected", "confirm", "rack")
UNKNOWN = "unknown"
VERSION = "ark-supply-visual-v1"
# Regions are in the game's 1280x720 viewport. Do not learn names, chat, streamer
# banners, or the identity of the person in the upper right.
REGIONS = (
    (166, 20, 183, 65, 16, 6),       # supply title
    (975, 44, 107, 27, 18, 5),       # turn prompt below the name
    (1207, 366, 63, 34, 6, 3),       # fold
    (368, 246, 544, 232, 12, 5),    # modal
    (400, 507, 480, 180, 12, 5),    # selection / confirmation
    (900, 643, 366, 72, 12, 3),     # lower HUD
)


def cells():
    for i in range(6):
        yield 173 + i % 3 * 342, 93 + i // 3 * 297


def panel_cues(image):
    """Two weak visual cues. Neither establishes turn ownership."""
    b, g, r = cv2.split(image[20:85, 166:349])
    mint = (g > 130) & (b > 95) & (r < 115)
    outlines = 0
    for x, y in cells():
        top = image[y:y+6, x:x+288:3]
        left = image[y:y+242:3, x:x+6]
        outlines += int((top.min(axis=2) > 142).any(axis=0).mean() > .65 and
                        (left.min(axis=2) > 142).any(axis=1).mean() > .65)
    return bool(mint.mean() > .07), outlines >= 3


def panel_hint(image):
    """Retain loose matches for manual inspection, including tactical lookalikes."""
    return any(panel_cues(image))


def describe(image):
    """Local intensity and color, plus per-slot contrast and border statistics."""
    if image.shape != (720, 1280, 3) or image.dtype != np.uint8:
        raise ValueError("需要 1280×720 游戏区域")
    parts = []
    for x, y, w, h, cols, rows in REGIONS:
        roi = image[y:y+h, x:x+w]
        data = cv2.resize(roi, (cols, rows), interpolation=cv2.INTER_AREA).astype(np.float32)/255
        # Normalize each block's total contribution. Retain a color channel for
        # the mint title and confirmation highlight.
        block = np.stack((data.mean(2), data[:, :, 1]-data[:, :, 2]), axis=2)
        parts.append(block.ravel() / np.sqrt(rows*cols))
    for x, y in cells():
        tile = image[y:y+242, x:x+288]
        edges = [tile[:6, ::4], tile[-6:, ::4], tile[::4, :6], tile[::4, -6:]]
        band = tile[92:109:2, 108:256:2]
        body = tile[122:205:4, 10:270:4]
        parts.append(np.array([*(e.mean()/255 for e in edges), band.mean()/255,
                               body.mean()/255, body.std()/255]) / np.sqrt(42))
    return np.concatenate(parts).astype(np.float64)


def signature(image):
    # Use a denser viewport for near-duplicate rejection across split boundaries.
    roi = image[16:708, 135:1268]
    return cv2.resize(roi, (32, 18), interpolation=cv2.INTER_AREA)


def check_splits(train, test):
    """Reject repeated creators, games, source files and visually copied frames."""
    for field in ("creator", "match", "sourceSha"):
        if {s[field].casefold() for s in train} & {s[field].casefold() for s in test}:
            raise ValueError(f"训练和测试重叠，检查 {field}")
    if not test:
        return
    # Bounded matrix chunks, avoiding an N x M x pixels allocation.
    base = np.vstack([s["signature"].reshape(-1) for s in train]).astype(np.float32)
    for i in range(0, len(test), 32):
        part = np.vstack([s["signature"].reshape(-1) for s in test[i:i+32]]).astype(np.float32)
        distances = cv2.batchDistance(part, base, cv2.CV_32F, normType=cv2.NORM_L1, K=1)[0]
        if distances.min()/base.shape[1] <= 3.0:
            raise ValueError("训练和测试含重复或高度相似的画面，请按录像来源重新分组")


def fit(train):
    """Class- and recording-balanced ridge least squares with centered intercept."""
    labels = [r["label"] for r in train]
    classes = [c for c in CLASSES if c in labels]
    if len(classes) < 2 or "other" not in classes or not any(c in classes for c in ("peer", "self")):
        raise ValueError("至少需要人工核对的其他画面和一个补给回合类别")
    groups = Counter((r["label"], r["match"].casefold()) for r in train)
    matches = Counter(c for c, _ in groups)
    weights = np.array([1/(groups[r["label"],r["match"].casefold()]*matches[r["label"]]*len(classes))
                        for r in train], dtype=np.float64)
    x = np.vstack([r["features"] for r in train])
    y = np.eye(len(classes))[[classes.index(s) for s in labels]]
    center = weights @ x
    offset = weights @ y
    a = (x-center)*np.sqrt(weights[:, None])
    b = (y-offset)*np.sqrt(weights[:, None])
    if len(a) < a.shape[1]:
        coef = a.T @ np.linalg.solve(a @ a.T + .015*np.eye(len(a)), b)
    else:
        coef = np.linalg.solve(a.T @ a + .015*np.eye(a.shape[1]), a.T @ b)
    # JSON numeric arrays only. Never load pickled estimators from a recording.
    return dict(version=VERSION, classes=classes, coef=coef.tolist(), bias=(offset-center @ coef).tolist(),
                offline=True, canClick=False, verifiedLive=False, minMargin=.20)


def predict(model, features, *, panel=False):
    names = model["classes"]
    coef, bias = np.asarray(model["coef"], dtype=float), np.asarray(model["bias"], dtype=float)
    if (model.get("version") != VERSION or model.get("canClick") is not False or
            model.get("offline") is not True or model.get("verifiedLive") is not False or
            names != [c for c in CLASSES if c in names] or len(names)<2 or
            coef.shape != (len(features), len(names)) or bias.shape != (len(names),)
            or model.get("minMargin") != .20):
        raise ValueError("无法使用此离线分类器")
    scores = features @ coef + bias
    if not np.isfinite(scores).all():
        raise ValueError("分类器分值无效")
    best, runner = scores.argsort()[-2:][::-1]
    margin = float(scores[best]-scores[runner])
    label = names[best] if margin >= model["minMargin"] else UNKNOWN
    # The difficulty selector in the historical match received a high peer score.
    # Require both independent UI cues for a visible turn. A prompt or opened
    # inventory can legitimately obscure the underlying panel.
    if label in ("peer", "self", "selected") and not panel:
        label = UNKNOWN
    return label, round(margin, 4)


def evaluate(model, rows):
    if not rows:
        return None
    matrix = {c: Counter() for c in CLASSES}
    bad = []
    for r in rows:
        guess, margin = predict(model, r["features"], panel=r["panel"])
        truth = r["label"]
        matrix[truth][guess] += 1
        if guess != truth:
            bad.append(dict(match=r["match"], file=r["file"], ms=r["ms"], expected=truth,
                            predicted=guess, margin=margin))
    per_label = {}
    for c in CLASSES:
        count = sum(matrix[c].values())
        guessed = sum(m[c] for m in matrix.values())
        per_label[c] = dict(samples=count, correct=matrix[c][c],
                recall=round(matrix[c][c]/count, 4) if count else None,
                precision=round(matrix[c][c]/guessed, 4) if guessed else None)
    return dict(frames=len(rows), matches=len({r["match"] for r in rows}),
                unknown=sum(m[UNKNOWN] for m in matrix.values()),
                missing=[c for c in CLASSES if not per_label[c]["samples"]],
                creators=len({r["creator"] for r in rows}),
                byClass=per_label, confusion={k: dict(v) for k, v in matrix.items()},
                peerAsSelf=matrix["peer"]["self"], peerAsActive=sum(matrix["peer"][c] for c in
                ("self","selected","confirm")), misses=bad)


def experiment(train, test):
    check_splits(train, test)
    model = fit(train)
    report = dict(version=VERSION, offline=True, deviceInputs=0, verifiedLive=False,
                  receiptVerified=False, canClick=False, trainCounts=dict(Counter(r["label"] for r in train)),
                  trainMatches=len({r["match"] for r in train}), missing=[c for c in CLASSES if c not in model["classes"]],
                  heldOut=evaluate(model, test))
    return model, report
