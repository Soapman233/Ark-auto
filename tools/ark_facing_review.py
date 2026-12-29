"""Suggest a direction-picker centre for manual review of an archived frame.

The anchor is the estimated picker centre from the same frame's cancel icon,
in a 1280 x 720 viewport. This tool cannot establish that the icon is present,
that a gesture is legal or that the frame is current. It has no input API.
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np


def _point(value):
    return (type(value) in (tuple, list) and len(value) == 2
            and all(type(axis) is int for axis in value))


def _vertices(mask, anchor, *, extended):
    """Match the upper and lower arms of two vertices on a common row."""
    x, y = anchor
    steps = [4, 8, 12, 16, 22, 28]
    if extended:
        steps += [34, 40, 46, 52, 58, 64]
    dy = np.array(steps)[:, None]
    inward = np.rint(dy * np.arange(.85, 1.61, .05)).astype(np.int32)
    rows = np.arange(y - 47, y + 15)
    # One horizontal dilation covers each sample's two-pixel tolerance.
    wide = cv2.dilate(mask.astype(np.uint8), np.ones((1, 5), np.uint8))
    halves = []
    for sign, low, high in ((1, x - 270, x - 125), (-1, x + 125, x + 270)):
        cols = np.arange(low, high)
        if extended:
            cols = cols[(cols > x - 255) & (cols < x + 245)]
        xx = cols[None, :, None] + sign * inward[:, None, :]
        arms = []
        for direction in (-1, 1):
            yy = rows[None, :] + direction * dy
            # Keep the same slope along each arm. Do not fit each pixel independently.
            hits = wide[yy[:, :, None, None], xx[:, None, :, :]]
            arms.append(hits.sum(axis=0, dtype=np.uint8).max(axis=-1))
        weakest = np.minimum(*arms)
        # A full pair of arms has at most 24 hits. Prioritize the weaker arm
        # before breaking ties by the combined number of hits.
        score = weakest.astype(np.int16) * 32 + sum(arms) if extended else weakest
        ix = score.argmax(axis=1)
        pick = np.arange(len(rows)), ix
        halves.append((weakest[pick], cols[ix], score[pick]))

    (a, left, first), (b, right, second) = halves
    if extended:
        valid = ((a >= 9) & (b >= 9) & (right - left >= 340) & (right - left <= 465)
                 & (np.abs((left + right) // 2 - x) <= 50))
    else:
        valid = (a >= 5) & (b >= 5)
    if not valid.any():
        return None
    best = int(np.where(valid, first + second, 0).argmax())
    return int(left[best]), int(right[best]), int(rows[best])


def review(image, anchor, *, native_center=None):
    """Return a read-only review suggestion on a BGR image, or a rejection reason.

    Supply native_center only if already documented by the original reader for
    this frame. A preserved result is not independently verified here.
    """
    def result(reason, suggestion=None):
        return dict(offline=True, reviewOnly=True, canClick=False, verifiedLive=False,
                    reason=reason, suggestedCenter=suggestion)

    if anchor is None:
        return result("missingAnchor")
    if not _point(anchor):
        return result("invalidAnchor")
    if (not isinstance(image, np.ndarray) or image.dtype != np.uint8
            or image.shape != (720, 1280, 3)):
        return result("unsupportedImage")
    x, y = anchor
    # Reject partial search windows. Never wrap around a cropped frame.
    if not (270 <= x <= 1010 and 111 <= y <= 641):
        return result("anchorOutOfBounds")
    if native_center is not None:
        if (not _point(native_center) or abs(native_center[0] - x) > 50
                or not y - 47 <= native_center[1] < y + 15):
            return result("invalidNativeCenter")
        return result("preservedNative", list(native_center))

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    bright = gray >= 238
    short = _vertices(bright, anchor, extended=False)
    if short is None:
        return result("missingShortArms")
    # Discard flat highlights before the longer check. A direction arrow can
    # imitate one vertex near the tip without both full sides being visible.
    contrast = cv2.subtract(gray, cv2.blur(gray, (15, 5)))
    long = _vertices(bright & (contrast >= 10), anchor, extended=True)
    if long is None:
        return result("incompleteOutline")
    if max(abs(a - b) for a, b in zip(short, long)) > 5:
        return result("conflictingVertices")
    left, right, row = long
    return result("outlineSuggestion", [(left + right) // 2, row])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--anchor", type=int, nargs=2, metavar=("X", "Y"),
                        help="同帧取消图标推算的中心，缺失时不给建议")
    parser.add_argument("--native-center", type=int, nargs=2, metavar=("X", "Y"),
                        help="同帧已有的原始识别结果，仅保留供人工复查")
    args = parser.parse_args()
    cv2.setNumThreads(1)
    if not args.image.is_file() or not 0 < args.image.stat().st_size <= 12 * 1024 * 1024:
        parser.error("需要本机已归档的图片，大小不超过 12 MiB")
    data = np.frombuffer(args.image.read_bytes(), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    print(json.dumps(review(image, args.anchor, native_center=args.native_center)))


if __name__ == "__main__":
    main()
