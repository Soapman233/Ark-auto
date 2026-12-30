"""Veto a visible teammate view. Absence of a match never authorizes an input."""

MESSAGE = "检测到正在观战，请手动点「返回战场」回到本人整备页后重新读取。"
PANELS = frozenset(("preparation", "readyWaiting", "operatorDetails", "matchInfo",
                    "enemyPreview", "bondDetail", "directionPicker", "decisionCollapsed"))


def narrow_banner(image):
    """PC teammate strip. Require both cyan panels and the eye around its pupil."""
    if (getattr(image, "shape", None) != (720, 1280, 3)
            or getattr(getattr(image, "dtype", None), "name", None) != "uint8"):
        return False
    import numpy as np
    # The icon shifts horizontally with the arrow at the left of the name.
    blue, green, red = image[612:641, 506:550].astype(np.int16).transpose(2, 0, 1)
    eye = (blue > 170) & (green > 160) & (red <= 110) & (blue > green - 15)
    if not 155 <= np.count_nonzero(eye) <= 285:
        return False
    for left, right in ((501, 583), (722, 777)):
        b, g, r = image[612:642:2, left:right:2].astype(np.int16).transpose(2, 0, 1)
        panel = (b >= 105) & (g >= 90) & (g - r >= 40) & (b >= g - 10)
        if np.count_nonzero(panel) < .70 * panel.size:
            return False
    y, x = np.nonzero(eye)
    cx = int(round(x.mean()))
    cy = int(round(y.mean()))
    if not (18 <= cx <= 30 and 12 <= cy <= 16):
        return False
    # A bright dot between two darker gaps and two broad sides. The upper
    # and lower eyelids meet over the dot, leaving the outer corners dark.
    mid = eye[cy-2:cy+3, cx-11:cx+12].sum(axis=0)
    # Compression can partially fill one gap. The opposite outline and
    # the dark bands above and below the pupil must still separate it.
    gaps = min(mid[6:9]), min(mid[14:17])
    if (min(mid[:5].sum(), mid[-5:].sum()) < 16 or mid[10:13].sum() < 9
            or min(gaps) > 2 or sum(gaps) > 5
            or eye[cy-4:cy-2, cx-2:cx+3].sum() + eye[cy+3:cy+5, cx-2:cx+3].sum() > 15):
        return False
    for edge in (eye[cy-7:cy-4], eye[cy+5:cy+8]):
        if (edge[:, cx-3:cx+4].sum() < 10 or edge[:, cx-11:cx-7].sum() > 4
                or edge[:, cx+8:cx+12].sum() > 4):
            return False
    return True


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
    if narrow_banner(getattr(frame, "image", None)):
        return True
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
