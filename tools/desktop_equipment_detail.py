"""Read one already-open operator detail frame. No navigation or ledger writes."""


def _text(rows):
    if (len(rows) != 1 or not isinstance(rows[0].text, str)
            or type(rows[0].score) not in (float, int) or not .98 <= rows[0].score <= 1):
        return ""
    return "".join(rows[0].text.split())


def _trait_tab(image):
    # The cyan HP line and the bright first tab distinguish the trait page
    # from the skill tab, which also displays icons and descriptions.
    b, g, r = image[330:340, :298].astype("int16").transpose(2, 0, 1)
    return (((b-r > 50) & (g-r > 40)).sum(1).max() >= 260
            and (image[358:382, 28:80, 1] > 215).sum() >= 20
            and image[363:378, 8:22, 1].mean() + 15 < image[363:378, 116:130, 1].mean())


def _icon(image, top, bottom, *, pc=False):
    # Both horizontal and both vertical edges must bound a non-blank icon.
    left, right = (22, 87) if pc else (24, 96)
    white = image[top:bottom+2, left:right].min(axis=2) > 173
    return (min(white[:2].sum(1).max(), white[-2:].sum(1).max()) >= 52
            and min(white[:, :6].sum(0).max(), white[:, -8:-2].sum(0).max()) >= 50
            and image[top+8:top+55, left+11:right-11, 1].std() >= 20)


def _actor(reader, frame, operator_id):
    # Use the full catalog, including elite variants omitted from shop offers.
    name = _text(frame.rows("Board.CarriedName"))
    level = _text(frame.rows("Board.OperatorLevel"))
    if not name or not level.isascii() or not level.isdecimal():
        return False
    choices = [key for kind, key, data in reader.shop_names.get(name, ())
               if kind == "chess" and data.get("status", {}).get("level") == int(level)]
    return choices == [operator_id]


def _item(reader, frame, top, *, pc=False):
    # The description can mention other equipment, so only read the heading.
    first, second = (([90, top-5, 300, 27], [92, top-4, 258, 25]) if pc else
                     ([99, top-5, 306, 28], [101, top-4, 262, 26]))
    name = _text(frame.rows("Bounty.NameLeft", roi=first))
    if not name or name != _text(frame.rows("Bounty.NameLeft", roi=second)):
        return None
    choices = [key for kind, key, _ in reader.shop_names.get(name, ()) if kind == "item"]
    return choices[0] if len(choices) == 1 else None


def _detail_visible(frame, pc):
    if not pc:
        return frame.hit("Scene.Obstruction") is False
    # On PC the operator detail itself is the first Scene.Obstruction branch.
    # Demand that panel and check the unrelated branches independently.
    if (frame.hit("Screen.OperatorDetails") is not True
            or any(frame.hit(node) is not False for node in (
                "Screen.EnemyPanelIcon", "Scene.DirectionPicker", "Screen.BondPanel",
                "Board.SellText", "Screen.MatchInfoPanel", "Panel.MatchInfoTitle"))):
        return False
    cross = frame.hit("Screen.MatchInfoCross")
    if cross is False:
        return True
    from desktop_pc_timer import _badge
    return cross is True and _badge(frame.image)


def confirms(reader, frame, *, operator_id, item_id, pc: bool) -> bool:
    """Confirm catalog IDs visible together on the current trait page only.

    The caller must bind the selected operator and the frame's freshness.
    A match cannot identify an instance UID, its source slot or a prior drag.
    Only the first slot has a measured PC layout. False means unconfirmed,
    including when multiple item variants share a name.
    """
    if type(pc) is not bool or not all(isinstance(key, str) and key.strip() for key in (operator_id, item_id)):
        return False
    try:
        image = frame.image
        top, bottom = (503, 561) if pc else (518, 583)
        if (image.shape != (720, 1280, 3) or image.dtype.name != "uint8"
                or not _trait_tab(image) or not _icon(image, top, bottom, pc=pc)):
            return False
        if frame.hit("Rest.Text") is not True or any(frame.hit(node) is not False for node in (
                "Shop.Expanded", "Equip.DragHint", "Multi.Spectating",
                "Screen.ReturnToDecision", "Screen.EnemyPanel", "Scene.EquipmentFull",
                "EquipChoice.ReplaceTitle")):
            return False
        if not _detail_visible(frame, pc) or not _actor(reader, frame, operator_id):
            return False
        if _item(reader, frame, top, pc=pc) == item_id:
            return True
        return bool(not pc and _icon(image, 625, 689) and _item(reader, frame, 625) == item_id)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, RuntimeError, OverflowError):
        return False
