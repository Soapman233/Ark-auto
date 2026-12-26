"""Read-only six-item equipment draft at 1280x720. No input or scene changes."""
from desktop_tactic_clock import _PATTERNS


def _valid_image(image):
    return getattr(image, "shape", ()) == (720, 1280, 3) and image.dtype.name == "uint8"


def _visible(card):
    """All six cells must still be bright, framed, with icons and dark text panels."""
    # The six equipment slots do not have the same dimensions or offsets as
    # the bounty or tactic grid. Do not interpret an inverted slot as free.
    edge = card.min(axis=2) > 155
    if (edge[:4].any(axis=0).mean() < .80 or edge[213:].any(axis=0).mean() < .80
            or edge[:, :4].any(axis=1).mean() < .80 or edge[:, 254:].any(axis=1).mean() < .80
            or edge[32:88, 9:15].any(axis=1).mean() < .85
            or edge[19:85, 84:89].any(axis=1).mean() < .85):
        return False
    label = card[34:71, 96:253]
    body = card[90:175, 8:250]
    return ((label.min(axis=2) >= 190).sum() >= 140 and
            8 < card[71:87, 96:235].mean() < 65 and
            card[29:83, 20:79].std() > 15 and
            .012 <= (body.max(axis=2) > 100).mean() <= .40)


def _one(rows, score):
    if len(rows) == 1 and score <= rows[0].score <= 1:
        return rows[0].text.strip()


def read_grid(frame, reader):
    """Return six unique catalog resolutions in row-major order, or abstain.

    The caller must check confirmation presence/slot independently, re-read
    the whole grid at every input and compare the complete ordered signature.
    """
    from harness.screen.read import clean

    image = frame.image
    if (not _valid_image(image) or frame.scene() != "equipmentSelection"
            or not frame.hit("Supply.Screen") or frame.hit("Recovery.Notice")
            or frame.hit("Result.EndPanel") or frame.hit("Scene.Obstruction")):
        return None
    if (_one(frame.rows("Bounty.MultiTurn", roi=[971, 24, 147, 32]), .95) != "当前轮到你决策"
            or _one(frame.rows("Bounty.MultiName0", roi=[158, 23, 157, 50]), .95) != "机密商店"
            or _one(frame.rows("Bounty.MultiName0", roi=[1156, 365, 50, 28]), .95) != "收起"):
        return None
    # A greyed out or dimmed turn label can still produce high OCR confidence.
    b, g, r = image[24:56, 971:1118].transpose(2, 0, 1)
    if ((g > 165) & (b > 115) & (r < 70)).sum() < 550:
        return None
    offers = []
    for i in range(6):
        x, y = 220 + i % 3 * 308, 120 + i // 3 * 267
        if not _visible(image[y:y+217, x:x+258]):
            return None
        rows = frame.rows(f"Bounty.MultiName{i}", roi=[x+96, y+34, 157, 37])
        text = _one(rows, .95)
        if not text:
            return None
        name = clean(text)
        items = [(key, data) for kind, key, data in reader.shop_names.get(name, ())
                 if kind == "item" and not data.get("isGolden")]
        if len(items) != 1:
            return None
        key, data = items[0]
        tier = data.get("tier")
        if not key or type(tier) is not int or not 1 <= tier <= 6:
            return None
        offers.append(dict(idx=i, id=key, name=name, kind=data.get("kind"), tier=tier))
    return offers


def read_seconds(frame):
    """Require both the compact supply timer strokes and matching native OCR."""
    import numpy as np

    image = frame.image
    if not _valid_image(image):
        return None
    # Same segment order as tactic digits, smaller glyphs shifted to the right.
    cells = np.stack([image[y-1:y+2, x+dx-1:x+dx+2] for x in (1160, 1188)
                      for dx, y in ((0,25),(9,33),(9,52),(0,63),(-10,52),(-10,33),(0,44))])
    b, g, r = cells.reshape(14,9,3).transpose(2,0,1)
    green = ((g >= 165) & (b >= 115) & (r <= 70)).sum(axis=1)
    orange = ((r >= 165) & (b <= 70) & (g >= 38) & (g <= 154)).sum(axis=1)
    if green.any() == orange.any():
        return None
    votes = green if green.any() else orange
    if ((votes > 1) & (votes < 8)).any() or (cells[votes <= 1].min(axis=3) > 135).any():
        return None
    b, g, r = image[26:63, 1133:1139].transpose(2,0,1)
    if (((g >= 165) & (b >= 115) & (r <= 70)) | ((r >= 165) & (b <= 70) &
            (g >= 38) & (g <= 154))).sum() > 10:
        return None
    bits = "".join("1" if n >= 8 else "0" for n in votes)
    if bits[:7] not in _PATTERNS or bits[7:] not in _PATTERNS:
        return None
    value = _PATTERNS.index(bits[:7])*10 + _PATTERNS.index(bits[7:])
    if value > 30:
        return None
    text = _one(frame.rows("Screen.PrepSeconds", roi=[1141, 18, 63, 51]), .95)
    return value if text in (str(value), f"{value:02d}") else None
