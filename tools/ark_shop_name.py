"""One independent full-name OCR check on a calibrated shop position.

This is a veto, not an order, a price check or permission to click. The caller
selects the current shop layout, checks phase and time, and owns cancellation.
No reader override, inferred identity or cross-frame cache is used here.
"""
from dataclasses import dataclass
from math import isfinite


_NODE = "Screen.ShopCardName"
_MIN_SCORE = .95


@dataclass(frozen=True, slots=True)
class NameCheck:
    ok: bool
    reason: str
    name: str | None = None
    score: float | None = None
    identity: str | None = None


def _clean(name):
    # Match the native catalog's spelling rules, retaining every character.
    return "".join(name.split()).replace("：", ":") if isinstance(name, str) else ""


def _calibrated(reader, position, slot):
    if (type(slot) is not int or not 0 <= slot < 6
            or type(position.get("engineIndex")) is not int or position["engineIndex"] != slot
            or type(position.get("screenIndex")) is not int or not 0 <= position["screenIndex"] < 6):
        return False
    roi = position["nameROI"]
    if (not isinstance(roi, (list, tuple)) or len(roi) != 4
            or any(type(v) is not int for v in roi)):
        return False
    x, y, w, h = roi
    if min(x, y) < 0 or min(w, h) <= 0 or x + w > 1280 or y + h > 720:
        return False
    # A shallow copy of the selected position can be supplied at confirmation.
    return any(position in layout and sum(p["engineIndex"] == slot for p in layout) == 1
               for layout in reader.slots["shop"]["layouts"].values())


def _unique(reader, name):
    choices = reader.offer_names.get(name, ())
    if not name or len(choices) != 1:
        return None
    key, row = choices[0]
    kind = reader.offer_kinds.get(key)
    if (isinstance(key, str) and key and kind in ("item", "chess")
            and _clean(row["name"]) == name and reader.shop_catalog[kind].get(key) == row):
        return key
    return None


def _reading(obj, roi):
    value, score, box = _clean(obj.text), obj.score, tuple(obj.box)
    if (not value or type(score) not in (float, int) or not isfinite(score) or not 0 <= score <= 1
            or len(box) != 4 or any(type(v) is not int for v in box)):
        return None
    x, y, w, h = roi
    left, top, width, height = box
    # The native pipeline may expand above the calibrated rectangle.
    if (min(width, height) <= 0 or left < 0 or top < 0
            or left + width > 1280 or top + height > 720
            or not x <= left + width / 2 < x + w or not y <= top + height / 2 < y + h):
        return None
    return value, float(score), box


def inspect_name(reader, frame, position, expected_id, *, slot):
    """Check exactly one slot on the supplied Frame. slot is zero-based engineIndex.

    Use the entire offer vocabulary. Filtering only for the prediction could
    suppress a different name on a similarly drawn operator or item.
    """
    try:
        if (not _calibrated(reader, position, slot)
                or not isinstance(expected_id, str) or not expected_id):
            return NameCheck(False, "position")
        kind = position.get("kind")
        if kind not in ("chess", "item") or reader.offer_kinds.get(expected_id) != kind:
            return NameCheck(False, "kind")
        target = reader.shop_catalog[kind].get(expected_id)
        if not target or _unique(reader, _clean(target["name"])) != expected_id:
            return NameCheck(False, "catalog")
        image, context, vocabulary = frame.image, frame.context, reader.offer_expected
        if image.shape != (720, 1280, 3) or not isinstance(vocabulary, str) or not vocabulary:
            return NameCheck(False, "frame")
        roi, screen = tuple(position["nameROI"]), position["screenIndex"]
        result = context.run_recognition(_NODE, image, {_NODE: {"roi": list(roi), "expected": vocabulary}})
        if (frame.image is not image or frame.context is not context
                or position["kind"] != kind or position["screenIndex"] != screen
                or tuple(position["nameROI"]) != roi or not _calibrated(reader, position, slot)
                or reader.offer_kinds.get(expected_id) != kind or reader.offer_expected != vocabulary):
            return NameCheck(False, "changed")
        if (result is None or result.name != _NODE or str(result.algorithm) != "OCR"
                or result.hit is not True or len(result.all_results) != 1 or len(result.filtered_results) != 1):
            return NameCheck(False, "unverified")
        seen = _reading(result.filtered_results[0], roi)
        if (not seen or seen != _reading(result.all_results[0], roi)
                or seen != _reading(result.best_result, roi)):
            return NameCheck(False, "ambiguous")
        name, score, _ = seen
        if score < _MIN_SCORE:
            return NameCheck(False, "lowScore", name, score)
        key = _unique(reader, name)
        if not key:
            return NameCheck(False, "catalog", name, score)
        if key != expected_id:
            return NameCheck(False, "mismatch", name, score, key)
        return NameCheck(True, "match", name, score, key)
    except Exception:
        # A missing device feature or malformed native response cannot authorize input.
        return NameCheck(False, "unavailable")


def matches(reader, frame, position, expected_id, *, slot):
    """Boolean form for the current native selection/confirmation callback."""
    return inspect_name(reader, frame, position, expected_id, slot=slot).ok
