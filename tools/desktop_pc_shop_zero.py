"""Same-frame evidence for an unreadable tier-I price on the blue PC shop.

The caller still checks the session, level, shop phase, order, and clock.
Only use this fallback for a zero quote when the native price is missing.
"""

_WIDE = "Screen.UpgradePrice.2"
_TIGHT = "Screen.UpgradePriceTight.2"
_BOXES = ((_WIDE, [462, 541, 23, 23]), (_TIGHT, [464, 542, 20, 19]))
_CROP = [0, 0, 36, 36]


def _calibrated(frame, name, box):
    node = frame.data(name)
    rec = node["recognition"]
    p = rec["param"]
    return (node["enabled"] is True and node["inverse"] is False
            and rec["type"] == "OCR" and p["model"] == "digits" and p["only_rec"] is True
            and p["roi"] == box and p["roi_offset"] == [0, 0, 0, 0]
            and p["threshold"] == .3 and p["expected"] == ["^[0-9]+$"]
            and not p["replace"] and not p["color_filter"])


def _zero(result, name, box, floor):
    if (result is None or result.name != name or str(result.algorithm) != "OCR"
            or result.hit is not True or len(result.all_results) != 1
            or len(result.filtered_results) != 1 or result.best_result is None):
        return False
    raw = result.all_results[0]
    return all(row.text == "0" and list(row.box) == box
               and type(row.score) in (float, int) and floor <= row.score <= 1
               and row.score == raw.score
               for row in (raw, result.filtered_results[0], result.best_result))


def _ring(image):
    # A paid price can also be cyan. Require the gold rim, the pink card
    # and one hollow digit with both side strokes intact on every middle row.
    for x, y in ((478, 540), (478, 563), (464, 552), (492, 552)):
        b, g, r = map(int, image[y, x])
        if not (r >= 110 and r-g >= 20 and g-b >= 38):
            return None
    for x in (450, 505):
        b, g, r = map(int, image[580, x])
        if not (b >= 150 and b-g >= 46 and r-g >= 35):
            return None
    # The price can remain visible during a flash that erases the level.
    # Require the single dark I stroke between two bright flanks.
    for line in image[595:602, 468:488].tolist():
        if (sum(map(sum, line[8:12])) > 12*72
                or min(sum(map(sum, line[:4])), sum(map(sum, line[-4:]))) < 12*130):
            return None
    pixels = image[544:560, 470:486].tolist()
    ink = [[g > 120 and g-r > 40 and b-r > 20 for b, g, r in line] for line in pixels]
    if not 52 <= sum(map(sum, ink)) <= 80:
        return None
    if any(row[0] or row[-1] for row in ink) or any(ink[0]) or any(ink[-1]):
        return None
    for y in (2, 3, 12, 13):
        if not all(ink[y][6:10]):
            return None
    for y in range(4, 12):
        row = ink[y]
        if not (any(row[2:6]) and any(row[10:14]) and not any(row[6:10])):
            return None
    if any(max(pixel) > 64 for row in pixels[5:11] for pixel in row[6:10]):
        return None
    # A clipped black patch across an inside edge can erase a paid
    # digit's middle bar. Keep both antialiased inside edges visible.
    if any(max(pixels[y][x][1] for y in range(5, 11)) < 18 for x in (5, 10)):
        return None
    return pixels


def _recognize(frame, pixels, offset, gain):
    import numpy as np
    from harness.screen.native import Frame
    # Cyan-on-black to dark-on-white. Fixed contrast and padding, no
    # resampling, inpainting, expected-digit whitelist or adjacent frame.
    _, green, red = np.asarray(pixels, dtype=np.int16).transpose(2, 0, 1)
    contrast = np.clip(255 - (green-red-offset)*gain, 0, 255).astype("uint8")
    crop = np.repeat(np.pad(contrast, 10, constant_values=255)[:, :, None], 3, axis=2)
    return Frame(frame.context, crop).node(_WIDE, roi=list(_CROP))


def free_price(frame) -> bool:
    """Return only positive zero-price evidence. False includes unknowns."""
    try:
        image = frame.image
        if image.shape != (720, 1280, 3) or image.dtype.name != "uint8":
            return False
        if not all(_calibrated(frame, name, box) for name, box in _BOXES):
            return False
        pixels = _ring(image)
        if pixels is None:
            return False
        # The default crops are vetoes only. A weak or absent reading never
        # substitutes for the two same-frame contrast checks below.
        if not all(_zero(frame.node(name), name, box, .3) for name, box in _BOXES):
            return False
        return all(_zero(_recognize(frame, pixels, offset, gain), _WIDE, _CROP, .95)
                   for offset, gain in ((10, 3), (0, 4)))
    except (AttributeError, ImportError, IndexError, KeyError, OverflowError, RuntimeError,
            TypeError, ValueError):
        return False
