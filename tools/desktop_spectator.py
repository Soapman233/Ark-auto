"""Veto a visible teammate view. Absence of a match never authorizes an input."""

MESSAGE = "检测到正在观战，请手动点「返回战场」回到本人整备页后重新读取。"
PANELS = frozenset(("preparation", "readyWaiting", "operatorDetails", "matchInfo",
                    "enemyPreview", "bondDetail", "directionPicker", "decisionCollapsed"))


def _candidate(image):
    """Cheap scan down the avatar column for a pale return tile, at any seat."""
    if getattr(image, "shape", None) != (720, 1280, 3):
        return False
    import numpy as np
    # Sample the green channel. Dark return arrow, its lower bar and the
    # label occupy three bands separated by light gaps on both tested skins.
    strip = image[100:525, :, 1]
    tile = strip[:, 26:74:3].mean(axis=1)
    middle = strip[:, 48:57].mean(axis=1)
    left = strip[:, 28:34].mean(axis=1)
    paper = np.minimum.reduce((tile[:-51], middle[15:-36], tile[29:-22], tile[51:]))
    ink = np.maximum.reduce((middle[9:-42], middle[22:-29], tile[39:-12]))
    return bool(((paper >= 128) & (left[9:-42] >= 128) & (left[22:-29] >= 128)
                 & (paper-ink >= 22)).any())


def is_spectator(frame):
    if not _candidate(getattr(frame, "image", None)):
        return False
    # Override only this recognition. A normal Screen.Mode read on this frame
    # must retain the original ROI and results. No cached evidence across frames.
    rows = frame.rows("Screen.Mode", roi=[5, 110, 107, 402], only_rec=False, expected="^返回战场$")
    return any(row.text.strip() == "返回战场" and .85 <= row.score <= 1 for row in rows)


def require_own(frame):
    if is_spectator(frame):
        raise RuntimeError(MESSAGE)
