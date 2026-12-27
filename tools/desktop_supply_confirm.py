"""Read-only PC six-card supply checks. A missing box never authorises a click.

The real post-selection layout is unknown. Accept only an intact original
grid with a unique white action strip, never adapt a three-card target.
The caller still owns offer identity, round, timer, and input history.
"""
import re

import desktop_supply_view as grid


_page = grid.layout


def _bands(image):
    """Treat even an incomplete or dimmed button as an obstruction."""
    import numpy as np

    for index, (x, y) in enumerate(grid.cells()):
        top = y + 169
        zone = image[top:top+97, x:x+258]
        # A four-pixel card border is normal. A larger light patch means
        # the selection state cannot be cleared, even without readable text.
        light = zone.min(axis=2) >= 145
        bright = light.sum(axis=1) >= 64
        edges = np.flatnonzero(np.diff(np.r_[0, bright, 0]))
        for a, b in zip(edges[::2], edges[1::2]):
            if b - a >= 8:
                yield index, x, int(top+a), int(b-a)


def _labels(frame):
    for top in (289, 556):
        # Use unfiltered text so that a second, imperfect confirmation is
        # not discarded by the OCR node's expected-string filter.
        for row in frame.rows("Bounty.MultiName0", roi=[214, top, 886, 97]):
            text = "".join((row.text or "").split())
            if not text or any(s in text for s in ("确认", "选择", "☑", "✓", "✔")):
                yield row


def no_confirm(frame):
    """A positive clear-page check, independent of confirm_box returning None."""
    return _page(frame) and _clear(frame)


def _clear(frame):
    return not any(_bands(frame.image)) and not any(_labels(frame))


def observe(frame, reader, slot=None, *, names=None, selected=None):
    """Validate layout once per callback. Read the selected target on this frame."""
    boxes = []
    page = grid.read_grid(frame, reader, boxes=boxes, names=names, selected=selected)
    if not page:
        return None, (), None
    # read_grid just validated layout(frame), including turn, title and all six
    # borders. The strip and its text remain independent checks on this image.
    return page, boxes, _clear(frame) if slot is None else _target(frame, slot)


def confirm_box(frame, slot):
    """Return the observed OCR bounds only, never a predicted coordinate."""
    return _target(frame, slot) if _page(frame) else None


def _target(frame, slot):
    if type(slot) is not int or not 0 <= slot < 6:
        return None
    bands = list(_bands(frame.image))
    if len(bands) != 1 or bands[0][0] != slot:
        return None
    _, left, top, height = bands[0]
    if not 30 <= height <= 65:
        return None
    labels = list(_labels(frame))
    if len(labels) != 1:
        return None
    row = labels[0]
    if (not row.text or row.score is None or not .90 <= row.score <= 1
            or not re.fullmatch(r"[☑✓✔]?\s*确认选择", row.text.strip())
            or row.box is None or len(row.box) != 4 or any(type(i) is not int for i in row.box)):
        return None
    x, y, w, h = row.box
    if (not 68 <= w <= 170 or not 18 <= h <= 53
            or not left+20 <= x < x+w <= left+238 or not top <= y < y+h <= top+height
            or abs(x+w/2-left-129) > 25 or abs(y+h/2-top-height/2) > 9):
        return None
    image = frame.image
    band = image[top:top+height, left:left+258]
    white = band.min(axis=2) >= 190
    # Check both margins and the ink on the actual label. An OCR box over
    # a blank strip, an inverted teammate card, or an alert cannot suffice.
    if (white.mean() < .70 or white[:, 5:33].mean() < .90 or white[:, -33:-5].mean() < .90
            or any((image[top:top+height, side:side+8].min(axis=2) >= 185).mean() > .20
                   for side in (left-10, left+260))):
        return None
    label = image[y:y+h, x:x+w]
    ink = label.max(axis=2) < 105
    if (not .07 <= ink.mean() <= .50 or (label.min(axis=2) >= 190).mean() < .40
            or any(part.mean() < .04 for part in (ink[:, :w//2], ink[:, w//2:]))):
        return None
    return x, y, w, h
