"""Check the blue PC shop on an expanded, standard joint equipment frame only."""


def _key(image, x):
    # The white S and D legends have dark interiors on both sides.
    patch = image[509:525, x-13:x+13, 1]
    core = patch[:, 7:19]
    return (26 <= (core > 145).sum() <= 78
            and (patch[:, :5] < 104).sum() >= 68
            and (patch[:, -5:] < 104).sum() >= 68)


def _button(image):
    # Blue fill between the snowflake and its caption. The reward variant
    # keeps the keyboard hints but has a grey fill and grey snowflake.
    b, g, r = image[467:490, 1054:1066].astype("int16").transpose(2, 0, 1)
    if ((b-g >= 49) & (g <= 61) & (r <= 60) & (b >= 80) & (b <= 166)).sum() < 240:
        return False
    b, g, r = image[461:497, 1009:1054].astype("int16").transpose(2, 0, 1)
    cyan = (b > 176) & (g > 100) & (g-r > 63) & (b-r > 110)
    return (210 <= cyan.sum() <= 395 and cyan[:14, :22].sum() >= 22
            and cyan[:14, 22:].sum() >= 50 and cyan[14:, :22].sum() >= 46
            and cyan[14:, 22:].sum() >= 40 and _key(image, 1065) and _key(image, 1200))


def _windows(mask):
    # Summed areas over a subsampled 76 x 48 region.
    total = mask.cumsum(1, dtype="int32").cumsum(0, dtype="int32")
    return total[12:, 19:] + total[:-12, :-19] - total[12:, :-19] - total[:-12, 19:]


def _sale(image):
    # A yellow sale card follows the selected operator horizontally.
    b, g, r = image[130:427:4, 90:1180:4].astype("int16").transpose(2, 0, 1)
    gold = (r >= 152) & (r-g >= 33) & (g >= 100) & (g-b >= 65) & (b < 69)
    if gold.sum() < 95:
        return False
    ink = (r < 52) & (g < 45) & (b < 45)
    return bool(((_windows(gold) >= 95) & (_windows(ink) >= 22)).any())


def _blocked(image):
    from desktop_capacity_notice import _amber_notice, _moving_rows
    # The persistent red overflow warning spans the bench even when the
    # temporary amber capacity notification is gone. Sample across the strip.
    b, g, r = image[513:531:2, 430:851:6].astype("int16").transpose(2, 0, 1)
    red = (r-g > 50) & (g-b < 32) & (r >= 90)
    if (red.sum(1) >= 32).sum() >= 4:
        return True
    # A fading operator panel can lose its title before the blue HP bar.
    b, g, r = image[329:342, 100:320].astype("int16").transpose(2, 0, 1)
    if ((g-r > 22) & (b-r > 36)).sum(1).max() >= 145:
        return True
    # A pending purchase can have a cyan confirmation strip below a card.
    b, g, r = image[666:705:2, 235:1084:2].astype("int16").transpose(2, 0, 1)
    if ((g-r > 21) & (g-b > -34) & (b-r > 30) & (g > 167)).sum() > 750:
        return True
    return (_sale(image) or _amber_notice(image, 522)
            or any(_amber_notice(image, y) for y in _moving_rows(image)))


def ordinary(live, frame):
    """A local supplement for an unknown native phase. No global shop override."""
    req = live.req
    if (req.get("mode") != "joint" or req.get("device") != "pc" or live.guard.pc is not True
            or live.state.mode_id != "mode_multi_abyss" or live.reader.mode_id_hint != live.state.mode_id
            or any((getattr(live, "facts", None) or {}).get(k)
                   for k in ("rewardVisible", "rewardPending", "equipmentReward", "levelPreview"))
            or any(getattr(live.state, k, None) is not None
                   for k in ("pending_equipment_reward", "pending_mimic_recruit", "pending_upgrade_round"))):
        return False
    image = frame.image
    if (getattr(image, "shape", None) != (720, 1280, 3)
            or getattr(getattr(image, "dtype", None), "name", None) != "uint8"
            or not _button(image) or _blocked(image)):
        return False
    return frame.text("Shop.FreezeText", min_score=.90) == "冻结"
