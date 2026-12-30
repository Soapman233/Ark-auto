"""Veto a visible teammate view. Absence of a match never authorizes an input."""

MESSAGE = "检测到正在观战，请手动点「返回战场」回到本人整备页后重新读取。"
PANELS = frozenset(("preparation", "readyWaiting", "operatorDetails", "matchInfo",
                    "enemyPreview", "bondDetail", "directionPicker", "decisionCollapsed"))


def _tile_rows(image):
    """Cheap scan down the avatar column for a pale return tile, at any seat."""
    if getattr(image, "shape", None) != (720, 1280, 3):
        return None
    import numpy as np
    # Sample the green channel. Dark return arrow, its lower bar and the
    # label occupy three bands separated by light gaps on both tested skins.
    strip = image[100:525, :, 1]
    tile = strip[:, 26:74:3].mean(axis=1)
    middle = strip[:, 48:57].mean(axis=1)
    left = strip[:, 28:34].mean(axis=1)
    paper = np.minimum.reduce((tile[:-51], middle[15:-36], tile[29:-22], tile[51:]))
    ink = np.maximum.reduce((middle[9:-42], middle[22:-29], tile[39:-12]))
    return ((paper >= 128) & (left[9:-42] >= 128) & (left[22:-29] >= 128)
            & (paper-ink >= 22))


def _candidate(image):
    rows = _tile_rows(image)
    return rows is not None and bool(rows.any())


def _confirm_label(frame, row, tiles):
    # Weak detections can clip the outer strokes. Require the actual text
    # box to be on this arrow, then bypass detection for one padded crop.
    box = getattr(row, "box", None)
    if not isinstance(box, (tuple, list)) or len(box) != 4 or any(type(n) is not int for n in box):
        return False
    x, y, w, h = box
    offset = y - 100  # The box begins 24–38 px below the arrow's top band.
    if (not 52 <= w <= 78 or not 14 <= h <= 28 or not 44 <= x + w / 2 <= 61
            or not 7 <= x <= 110 - w or not 24 <= offset <= 410 - h
            or not tiles[max(0, offset - 38):offset - 24 + 1].any()):
        return False
    rows = frame.rows("Screen.Mode", roi=[x-2, y-2, w+4, h+4], only_rec=True, expected="^返回战场$")
    return len(rows) == 1 and rows[0].text.strip() == "返回战场" and .90 <= rows[0].score <= 1


def is_spectator(frame):
    tiles = _tile_rows(getattr(frame, "image", None))
    if tiles is None or not tiles.any():
        return False
    # Override only this recognition. A normal Screen.Mode read on this frame
    # must retain the original ROI and results. No cached evidence across frames.
    rows = frame.rows("Screen.Mode", roi=[5, 110, 107, 402], only_rec=False, expected="^返回战场$")
    if any(row.text.strip() == "返回战场" and .85 <= row.score <= 1 for row in rows):
        return True
    return (len(rows) == 1 and rows[0].text.strip() == "返回战场" and .80 <= rows[0].score < .85
            and _confirm_label(frame, rows[0], tiles))


def require_own(frame):
    if is_spectator(frame):
        raise RuntimeError(MESSAGE)
