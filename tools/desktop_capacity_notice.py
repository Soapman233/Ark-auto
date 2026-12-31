"""Detect the PC joint operator-capacity notice on one standard MaaFW frame.

Only a visible notice is evidence. A miss does not establish an empty slot.
"""

_OPEN, _CLOSED = 522, 677
_GLYPHS = (562, 738)  # The two 干 in 干员已满，无法继续调度干员.


def _moving_rows(image):
    # The shop slides vertically. Look for a roughly 30 px amber band on
    # both sides of the text, then apply the same checks as at rest.
    b, g, r = image[505:694:3, 483:797:312].astype("int16").transpose(2, 0, 1)
    warm = ((r - g > 36) & (g - b > 38) & (r >= 115) & (g >= 65)).all(1)
    if warm.sum() < 6:
        return
    start = 0
    for end, present in enumerate(warm.tolist() + [False]):
        if present:
            continue
        if 6 <= end - start <= 13:
            y = 505 + 3 * (start + end - 1) // 2
            if _OPEN < y < _CLOSED:
                yield y
        start = end + 1


def _amber_notice(image, y):
    # Reject the red overflow warning. Both operator and equipment capacity
    # warnings have the same amber background and dark triangular icon.
    reds = []
    for x in (473, 769):
        wing = image[y-5:y+6:2, x:x+40:3]
        b, g, r = map(int, wing.sum((0, 1)))
        n = wing.shape[0] * wing.shape[1]
        if r < 115*n or g < 65*n or r - g < 36*n or g - b < 38*n:
            return False
        reds.append(r / n)
    return min(reds) - float(image[y+2:y+8, 525:539, 2].mean()) >= 28


def _has_crossbars(green, x, y):
    block = green[y-7:y+7, x-6:x+7]
    lower = block[9:13]
    upright = int(lower[:, 4:9].sum(0).max()) / 4
    blank = (int(lower[:, :4].sum()) + int(lower[:, -4:].sum())) / 32
    rows = block[:9, 1:-1].sum(1)
    horizontal = int(min(rows[:3].max(), rows[5:].max())) / 11
    return upright - blank >= 25 and horizontal - blank >= 20


def _stem(green, x, y):
    """Return horizontal offset and 干 contrast against its two blank flanks."""
    import numpy as np

    foot = green[y+2:y+7, x-8:x+9].sum(0)
    offset = int(foot[6:11].argmax()) - 2
    j = offset + 8
    # The lower upright stands alone. A second equally bright vertical
    # must not be hidden by trying a different row offset below.
    if foot[j] <= max(foot[j-6:j-2].max(), foot[j+3:j+7].max()):
        return offset, 0.0
    center = x + offset
    block = green[y-8:y+9, center-7:center+8]
    # Evaluate five possible vertical offsets together. For each, average
    # the upright's upper three and lower five rows with equal weight.
    sums = block.cumsum(0, dtype=np.int32)
    upper = sums[4:9] - sums[1:6]
    lower = sums[12:17] - sums[7:12]
    strokes = upper * 5 + lower * 3
    sides = np.maximum(strokes[:, :5].max(1), strokes[:, -5:].max(1))
    # Both horizontal strokes must also stand out at this same alignment.
    # A shifted 装 can otherwise pass the central upright check.
    bars = block[:11, 2:13].sum(1, dtype=np.int32)
    peaks = np.maximum(bars[:-1], bars[1:])
    both = np.minimum(peaks[:5], peaks[5:])
    # Compare means over 30 weighted samples and 11 columns on one scale.
    contrast = np.minimum(strokes[:, 7] * 11, both * 30) - sides * 11
    return offset, int(contrast.max()) / (30 * 11)


def _operator_text(image, y):
    green = image[:, :, 1]
    if not all(_has_crossbars(green, x, y) for x in _GLYPHS):
        return False
    (left, a), (right, b) = (_stem(green, x, y) for x in _GLYPHS)
    return abs(left - right) <= 1 and min(a, b) >= 8 and a + b >= 30


def _operator_notice(image, y):
    return _amber_notice(image,y) and _operator_text(image,y)


def position(image, *, moving=True):
    """Return the banner center y for 1280×720 uint8 BGR, or None if unknown.

    The caller must establish the standard PC joint layout and current scene.
    This detector neither authorizes purchases nor estimates remaining space.
    """
    import numpy as np

    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3) or image.dtype != np.uint8:
        return None
    retry = []
    for y in (_OPEN, _CLOSED):
        if not _amber_notice(image,y):
            continue
        if _operator_text(image,y):
            return y
        retry.append(y)
    if moving:
        for y in _moving_rows(image):
            if _operator_notice(image, y):
                return y
    # Normalization can shift a stationary banner by two pixels. Recheck
    # both wings, the icon and the full text at the same physical height.
    for center in retry:
        for y in (center-2,center+2):
            if _operator_notice(image,y):
                return y
    return None
