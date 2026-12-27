"""Read-only observer for MuMu joint 道具补给. No selection or confirmation targets."""
from desktop_tactic_clock import seconds


def _label(rows, roi):
    if len(rows) != 1:
        return None
    row = rows[0]
    if not .95 <= row.score <= 1 or not isinstance(row.text, str):
        return None
    x, y, w, h = roi
    a, b, width, height = row.box
    if not (x <= a < a + width <= x + w and y <= b < b + height <= y + h):
        return None
    return row.text.strip()


def _header(frame, roi):
    return _label(frame.rows("Bounty.MultiName0", roi=roi), roi)


def _matches_surface(cell, claimed):
    # A missed native ColorMatch on an inverted card cannot reopen its slot.
    # Require independent evidence from the blank band, frame and icon.
    if cell.shape != (242, 288, 3) or cell[16:100, 11:97].std() < 20:
        return False
    band = cell[92:109, 108:256]
    if band.std() > 16:
        return False
    white = cell.min(axis=2) > 155
    edges = (white[:5].any(axis=0).mean(), white[-5:].any(axis=0).mean(),
             white[:, :5].any(axis=1).mean(), white[:, -5:].any(axis=1).mean())
    body = cell[122:205, 10:270]
    dark = (body.max(axis=2) < 95).mean()
    if claimed:
        return 105 <= band.mean() <= 175 and max(edges) < .25 and .01 <= dark < .35
    return (8 <= band.mean() <= 65 and min(edges) >= .80 and .60 <= dark < .997
            and (cell[172:229, 55:250].min(axis=2) > 180).mean() < .10)


def _card(frame, reader, slot):
    x, y = 173 + slot % 3 * 342, 93 + slot // 3 * 297
    name, taken = f"Bounty.MultiName{slot}", f"Bounty.MultiTaken{slot}"
    box = [x+104, y+34, 180, 56]
    if frame.roi(name) != box or frame.roi(taken) != [x+108, y+92, 148, 17]:
        return None
    claimed = frame.hit(taken)
    if type(claimed) is not bool or not _matches_surface(frame.image[y:y+242, x:x+288], claimed):
        return None
    label = _label(frame.rows(name), box)
    if not label:
        return None
    items = [(key, item) for kind, key, item in reader.shop_names.get(label, ())
             if kind == "item" and not item.get("isGolden")]
    if len(items) != 1:
        return None
    key, item = items[0]
    tier = item.get("tier")
    if not isinstance(key, str) or not key.strip() or type(tier) is not int or not 1 <= tier <= 6:
        return None
    return dict(idx=slot, id=key, name=label, kind=item.get("kind"), tier=tier, soldOut=claimed)


def observe(frame, reader):
    """Return a diagnostic snapshot only while another player is deciding.

    The historical MuMu frames establish neither the local player's turn banner
    nor the confirmation geometry. Never authorize input or emit any target boxes.
    """
    image = frame.image
    if (getattr(image, "shape", None) != (720, 1280, 3) or image.dtype.name != "uint8"
            or frame.scene() != "equipmentSelection" or not frame.hit("Supply.Screen")
            or any(frame.hit(k) for k in ("Bounty.MultiTurn", "Recovery.Notice", "Result.EndPanel",
                                         "Scene.Obstruction"))
            or _header(frame, [166, 20, 183, 65]) != "道具补给"
            or _header(frame, [975, 42, 107, 31]) not in ("正在决策", "正在决策…", "正在决策...")
            or _header(frame, [1207, 366, 63, 34]) != "收起"):
        return None
    remaining = seconds(frame)
    if type(remaining) is not int or not 0 < remaining <= 30:
        return None
    cards = []
    for i in range(6):
        card = _card(frame, reader, i)
        if card is None:
            return None
        cards.append(card)
    if sum(c["soldOut"] for c in cards) > 3:
        return None
    return dict(title="道具补给", turn="other", seconds=remaining, canClick=False, cards=cards)
