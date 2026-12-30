"""Verify PC joint round and timer labels on the current frame only."""
from contextlib import contextmanager
from functools import wraps

_ROUND = "Round.Number"
_TIMER = "Screen.PrepSeconds"
_STANDARD = [443, 21, 74, 24]
_WIDE = [443, 21, 92, 24]
_DIGITS = [499, 21, 29, 17]
_SALE = [479, 23, 35, 20]
SHORT_ROUNDS = frozenset(range(1, 6))
_SHORT_TEXT = frozenset(f"回合{r}" for r in SHORT_ROUNDS)


def _double_stroke(image):
    # The base crop ends at 517 (exclusive). On the cyan badge the two
    # vertical strokes are at 509 and 517. A single 1 is centred at 513.
    # Compare to both margins so a dimmed banner alone cannot add a digit.
    margins = []
    for x in (501, 523):
        b, g, r = image[24:36, x:x+3].mean((0, 1))
        if not (b >= 125 and g >= 120 and -15 <= b-g <= 36 and r < min(55, .32*g)):
            return False
        margins.append(g)
    if abs(margins[0]-margins[1]) > 20:
        return False
    ref = sum(margins)/2
    green = image[24:36, :, 1]
    a, b, c = (float(green[:, x:x+2].mean()) / ref for x in (509, 513, 517))
    return (.18 < min(a, c) and max(a, c) < .50 and abs(a-c) < .12 and .80 < b < 1.14
            and all((green[:, x:x+2] < .65*ref).sum() >= 18 for x in (509, 517)))


def _pale_one(image):
    # The pale badge centres a single stroke at 505–506. Its two-digit
    # layout has dark ink on both flanks, and a light centre.
    band = image[25:35]
    for margin in (band[:, 489:498], band[:, 514:520]):
        rgb = margin.mean((0, 1))
        if min(rgb) < 145 or max(rgb)-min(rgb) > 45:
            return False
    g = band[:, :, 1]
    return (g[:, 501:504].mean() >= 165 and g[:, 508:510].mean() >= 165
            and (g[:, 505:507] < 125).sum() >= 17)


def _confirm_pale_one(frame, floor):
    # Only recover a missing digit. A low score, a conflicting number or
    # multiple results must remain a veto. Use the same unaltered pixels.
    strict = max(.98, floor)
    cropped = [443, 21, 78, 24]
    digits = [489, 21, 33, 17]
    return (_pale_one(frame.image)
            and _single(frame, _ROUND, _STANDARD, strict) == "回合1"
            and _single(frame, _ROUND, _WIDE, strict, roi=list(_WIDE), fallback_unfiltered=True) == "回合"
            and _profile(frame, _TIMER, "digits", [1096, 21, 101, 54])
            and _single(frame, _ROUND, cropped, strict, roi=list(cropped)) == "回合1"
            and _single(frame, _TIMER, digits, strict, roi=list(digits)) == "1")


def _profile(frame, node, model, area):
    data = frame.data(node)
    rec = data["recognition"]
    params = rec["param"]
    return (data["enabled"] is True and data["inverse"] is False and rec["type"] == "OCR"
            and params["model"] == model and params["only_rec"] is True
            and params["roi"] == area and params["roi_offset"] == [0, 0, 0, 0])


def _single(frame, node, area, floor, **options):
    rows = frame.rows(node, **options)
    if len(rows) != 1 or list(rows[0].box) != area or not floor <= rows[0].score <= 1:
        return ""
    return "".join(rows[0].text.split())


def _check(frame, raw, options):
    """No expected round, previous frame or clock estimate is evidence here."""
    stripped = "".join(raw.split())
    if options.get("roi") == _SALE and ("回合" + stripped in _SHORT_TEXT or stripped == "11"):
        # HandSale.balance retries with a digits-only crop that ends even
        # earlier. Never undo an inconclusive full-label read that way.
        return ""
    if stripped not in _SHORT_TEXT or options.keys() - {"min_score", "confirm_below", "fallback_unfiltered"}:
        return raw
    image = frame.image
    if getattr(image, "shape", None) != (720, 1280, 3) or str(image.dtype) != "uint8":
        return raw
    try:
        if not _profile(frame, _ROUND, "", _STANDARD):
            return ""
        floor = max(options.get("min_score", 0), options.get("confirm_below", 0))
        if _single(frame, _ROUND, _STANDARD, options.get("min_score", 0)) != stripped:
            return ""
        # A shifted or unfamiliar badge can bypass a pixel test. A damaged
        # 12 or final-round label can also look like 2 in the shorter crop.
        if stripped != "回合1" or not _double_stroke(image):
            wide = _single(frame, _ROUND, _WIDE, max(.75, floor), roi=list(_WIDE))
            if not wide and stripped == "回合1" and _confirm_pale_one(frame, floor):
                return raw
            return raw if wide == stripped else ""
        if not _profile(frame, _TIMER, "digits", [1096, 21, 101, 54]):
            return ""
        strict = max(.98, floor)
        if (_single(frame, _ROUND, _WIDE, strict, roi=list(_WIDE)) == "回合11"
                and _single(frame, _TIMER, _DIGITS, strict, roi=list(_DIGITS)) == "11"):
            return "回合11"
    except (AttributeError, IndexError, KeyError, OverflowError, RuntimeError, TypeError, ValueError):
        # A failed second read must not authorize an action.
        pass
    return ""


@contextmanager
def pc_joint(*, enabled):
    """One worker per match. Native callbacks also run on Maa's own threads."""
    if not enabled:
        yield
        return
    from harness.screen.native import Frame
    original = Frame.text
    if getattr(original, "_pc_joint_round", False) is True:
        yield
        return

    @wraps(original)
    def text(frame, name, **options):
        raw = original(frame, name, **options)
        if name == _ROUND and raw:
            return _check(frame, raw, options)
        if name == _TIMER and raw == "" and options == {"min_score": .95}:
            from desktop_pc_clock import supplement
            return supplement(frame)
        return raw

    text._pc_joint_round = True
    Frame.text = text
    try:
        yield
    finally:
        if Frame.text is text:
            Frame.text = original
