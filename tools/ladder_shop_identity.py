"""Resolve the N17 shop portrait collision before the native price calculation.

Install before ladder_vision so the per-frame cache stores the reconciled tuple.
The classifier uses character IDs, whereas the seasonal chess IDs can change.
"""

from functools import wraps


_HEYAK = "char_4027_heyak"
_SKADI = "char_263_skadi"
_LABEL = {"霍尔海雅": _HEYAK, "斯卡蒂": _SKADI}
_CONFIRM = "Shop.ConfirmBuyText"


def _exact_name(frame, name_roi):
    # BuyRecognition.target already checked this exact ROI before reading the
    # portrait. Its unfiltered OCR rows include the card name and bond text.
    x, y, width, height = name_roi
    dx, dy, dw, h = frame.attach(_CONFIRM)["aroundName"]
    roi = [x + dx, y + dy, width + dw, h]
    rows = frame.rows(_CONFIRM, roi=roi, fallback_unfiltered=True)
    names = set()
    for row in rows:
        left, top, w, h = row.box
        if (row.score >= .95 and x <= left + w / 2 < x + width
                and y <= top + h / 2 < y + height):
            names.add("".join(row.text.split()))
    return next(iter(names)) if len(names) == 1 else None


def _install(read):
    original = read.card_identity
    if getattr(original, "_ladder_shop_identity", False) is True:
        return

    @wraps(original)
    def identity(frame, name_roi, expected, *, face_roi, faces):
        result = original(frame, name_roi, expected, face_roi=face_roi, faces=faces)
        key, _, score = result
        if not key:
            return result
        heyak = faces.get(_HEYAK, ())
        if len(heyak) != 1 or key != heyak[0]:
            return result
        # Two independent Skadi purchases scored 0.9802..0.9804 as Ho'olheyak.
        # Verified Ho'olheyak frames were above 0.9998. Never remap by score.
        # High-confidence observations pay no extra OCR cost. On preflight,
        # also use the cached name even when the face score was high.
        weak = score is None or not score >= .995
        cache = getattr(frame, "_ladder_vision", None)
        if not weak and not any(k[0] == _CONFIRM for k in getattr(cache, "nodes", ())):
            return result
        name = _exact_name(frame, name_roi)
        if name is None and not weak:
            return result
        if name in _LABEL and len(faces.get(_LABEL[name], ())) == 1:
            # Delegate exact ID lookup, pricing, reward and budget checks to
            # Reader.read_shop_slot's ordinary OCR path, not the face path.
            return None, name, None
        return None, "", None

    identity._ladder_shop_identity = True
    read.card_identity = identity


def install():
    from harness.screen import read
    _install(read)
