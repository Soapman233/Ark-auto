"""Independent, frame-local verification of the angled PC joint preparation clock.

The standard reader keeps precedence. A low-confidence raw miss can be
supplemented only on a verified HUD, with two matching shape profiles and
a separate high-confidence native digit recognition on the rectified clock.
"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

NODE = "Screen.PrepSeconds"
BOX = [1096, 21, 101, 54]
FILE = Path(__file__).resolve().parents[1]/".runtime"/"pc-clock-v1.bin"
DIGEST = "2042bb8f5fde6d997edc81c9995f82c0a8ff6f6104dcd9c845e981ace265908f"
FIRST, LAST = 11, 200
CELLS = 220


@lru_cache(maxsize=1)
def _grid():
    import numpy as np
    y, x = np.mgrid[-15:15,-33:33]
    return (np.rint(60 + x*.265 + y).astype(int), np.rint(1184 + x - y*.20).astype(int))


def features(image):
    """Blue chroma and green-channel darkness in a fixed, deskewed grid."""
    import numpy as np
    b, g, _ = image[_grid()].astype("int16").transpose(2,0,1)
    planes = np.stack((b-g, 225-g))
    cells = np.clip(planes-14,0,100).reshape(2,10,3,22,3).sum((2,4))
    return ((cells+4)//9).reshape(2,CELLS).astype("uint8")


def _normal(x):
    import numpy as np
    x = x.astype("float32")
    return x / np.maximum(1, np.sqrt((x*x).sum(-1,keepdims=True)))


@lru_cache(maxsize=1)
def _model():
    import numpy as np
    raw = FILE.read_bytes()
    if sha256(raw).hexdigest() != DIGEST:
        return None
    table = np.frombuffer(raw,"uint8").reshape(LAST-FIRST+1,1+CELLS*2)
    weights = _normal(table[:,1:].reshape(-1,2,CELLS))
    weights.flags.writeable = False
    return table[:,0], weights


def _match(x, model):
    import numpy as np
    if model is None:
        return None
    counts, weights = model
    scores = np.einsum("ndk,dk->nd", weights, _normal(x))
    indices = scores.argmax(0)
    k = int(indices[0])
    # A rare or ambiguous class still competes with its neighbours but
    # never supplies a reading. This matters near 100 and 200 seconds.
    if k != indices[1] or counts[k] < 2:
        return None
    chroma, ink = scores[k]
    scores[k] = -1
    other, second = scores.max(0)
    if (chroma >= .975 and ink >= .992 and chroma-other >= .003 and ink-second >= .002):
        return k+FIRST
    return None


def _missing(frame):
    # Do not reinterpret an existing result, a near miss above the
    # native filtering floor, a failed engine call or a different ROI.
    node = frame.data(NODE)
    rec = node["recognition"]
    p = rec["param"]
    if not (node["enabled"] is True and node["inverse"] is False and rec["type"] == "OCR"
            and p["model"] == "digits" and p["only_rec"] is True and p["roi"] == BOX
            and p["roi_offset"] == [0,0,0,0] and p["threshold"] == .3
            and not p["replace"] and p["expected"] == ["^[0-9]{1,3}$"]):
        return False
    raw = frame.node(NODE)
    if (raw is None or raw.hit is not False or raw.name != NODE or str(raw.algorithm) != "OCR"
            or raw.filtered_results or raw.best_result is not None or len(raw.all_results) != 1):
        return False
    row = raw.all_results[0]
    return list(row.box) == BOX and 0 <= row.score < .3


@lru_cache(maxsize=1)
def _ocr_grid():
    import numpy as np
    y,x = np.mgrid[:60,:114]/2
    y -= 15
    x -= 28.5
    return np.rint(59+x*.25+y).astype(int), np.rint(1184+x-.2*y).astype(int)


@lru_cache(maxsize=1)
def _contrast_grid():
    # Align the slanted strokes, with a narrow margin on either side.
    import numpy as np
    y, x = np.mgrid[:60, :112] / 2
    y -= 15
    x -= 28
    return np.rint(59+x*.25+y).astype(int), np.rint(1184+x-.3*y).astype(int)


def _crops(image):
    import numpy as np
    # A translucent white overlay can leave only faint strokes in the
    # upper half of a digit. Stretch that range on every frame, independently
    # of the shape prediction. A conflicting filtered digit still stops here.
    light = image[_contrast_grid()][:, :, 1].astype("int16")
    contrast = np.clip(250 - (236-light)*12, 0, 250).astype("uint8")
    yield np.repeat(np.pad(contrast, 2, constant_values=250)[:, :, None], 3, axis=2)
    green = image[_ocr_grid()][:,:,1]
    yield np.repeat(np.pad(green,1,constant_values=245)[:,:,None],3,axis=2)
    b,g,_ = image[_grid()].astype("int16").transpose(2,0,1)
    blue = np.clip(250 - 3*(b-g),0,255).astype("uint8")
    yield np.repeat(blue[:,:,None],3,axis=2)


def _confirmed(frame, expected):
    from harness.screen.native import Frame
    for crop in _crops(frame.image):
        h,w = crop.shape[:2]
        box = [0,0,w,h]
        result = Frame(frame.context, crop).node(NODE, roi=box)
        if (result is None or result.name != NODE or str(result.algorithm) != "OCR"
                or len(result.all_results) != 1):
            return False
        rows = result.filtered_results
        raw = result.all_results[0]
        if list(raw.box) != box or not 0 <= raw.score <= 1:
            return False
        if (result.hit is False and result.best_result is None and not rows
                and raw.score < .3):
            continue
        if (result.hit is not True or result.best_result is None or len(rows) != 1
                or list(rows[0].box) != box or rows[0].score != raw.score or rows[0].text != raw.text):
            return False
        # Even a weaker filtered digit is a veto if it disagrees. A later
        # view must never turn e.g. a possible 5 into 15 seconds.
        if raw.text.strip() != str(expected):
            return False
        if raw.score >= .95:
            return True
    return False


def _transition(image):
    # A fading operator panel can retain a faint cyan HP line. Require a
    # long stripe with a blue excess over the pixels both above and below.
    b, _, r = image[321:350, 90:310].astype("int16").transpose(2, 0, 1)
    blue = b-r
    line = blue[8:-8]
    if ((line > 30) & (line-blue[:-16] > 20) & (line-blue[16:] > 20)).sum(1).max() >= 120:
        return True
    # The translucent bond panel darkens the inside of both vertical edges.
    left, right = image[146:465, [287, 993], 1].astype("int16").T
    if ((left-image[146:465, 291, 1] > 15).sum() >= 160
            and (right-image[146:465, 989, 1] > 15).sum() >= 160):
        return True
    # During a move, both the shop toggle and the teammate borders can dim.
    if (image[662:684, 1154:1233].min(2) > 120).sum() >= 50:
        return False
    return not any((image[t:t+4, 20:85].min(2) > 165).sum(1).max() >= 29
                   for y in (160, 236, 312, 388) for t in (y-1, y+62))


def supplement(frame):
    """Return a digit string or abstain. Never carry seconds across captures."""
    try:
        from desktop_pc_timer import _badge, _uncovered, _label, _clear, TITLE
        from desktop_spectator import is_spectator
        image = frame.image
        if not (_badge(image) and _missing(frame) and _uncovered(image)):
            return ""
        seconds = _match(features(image), _model())
        if (seconds is None or not _confirmed(frame, seconds) or _transition(image) or is_spectator(frame)
                or frame.node(TITLE).hit is not False
                or frame.node("Screen.OperatorDetailsVisible").hit is not False
                or not _label(frame, "Rest.Text", "休息一下")
                or not _label(frame, "Prep.ReadyText", "准备就绪")
                or not _clear(frame)):
            return ""
        return str(seconds)
    except (AttributeError, ImportError, IndexError, KeyError, OSError, OverflowError,
            RuntimeError, TypeError, ValueError):
        return ""
