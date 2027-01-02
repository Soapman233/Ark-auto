"""Independent tier-II evidence for a missing level on the blue PC shop.

Only read the supplied frame. The caller still verifies the phase, account
view, round, funds, price, timing and any pending upgrade separately.
"""
from desktop_rack_pc import _blocked, _button


def _two(image):
    # The pink card prints dark strokes *above* the stock bright-stroke
    # crop. III has ink in the centre and at both outer reference columns.
    patch = image[593:603, 319:346].tolist()

    def pink(side):
        return sum(b > 170 and b-g >= 62 and r-g >= 45 for b, g, r in side)

    left_pink = right_pink = strong = upper = 0
    for y, row in enumerate(patch):
        left_pink += pink(row[:5])
        right_pink += pink(row[-5:])
        # Sum four columns across all three channels. Require each dark
        # bar to stand out against its own flank and against the narrow gap.
        flank_l, bar_l, bar_r, flank_r = (
            sum(sum(pixel) for pixel in row[x:x+4]) for x in (1, 7, 15, 22))
        middle = sum(row[13]) * 4
        if (min(flank_l-bar_l, flank_r-bar_r) >= 40*12
                and middle-max(bar_l, bar_r) >= 50*12):
            strong += 1
            upper += y < 5
    if strong < 7 or upper < 2 or min(left_pink, right_pink) < 38:
        return False
    # Require both ends of the dark LEVEL ribbon on the same card.
    band = image[577:584, 301:363].tolist()

    def mean(start, width):
        return sum(sum(pixel) for row in band for pixel in row[start:start+width]) / (7*width*3)

    return min(mean(0, 6), mean(56, 6))-max(mean(14, 8), mean(36, 8)) >= 39


def tier(frame) -> int | None:
    """Return 2 only for an unselected card with no native tier evidence."""
    try:
        a = frame.image
        if (a.shape != (720, 1280, 3) or a.dtype.name != "uint8"
                or frame.roi("Screen.ShopLevelGlyph.1") != [308, 596, 40, 38]
                or frame.roi("Shop.FreezeText") != [1003, 463, 128, 44]
                or not _button(a) or not _two(a) or _blocked(a)):
            return None
        # Keep every native badge and heading result, including conflicts.
        # The old glyph may briefly return after the confirmation closes.
        if any(frame.node(key).hit is not False for key in (
                "Shop.LevelBadge", "Shop.LevelHeading", "Shop.UpgradeHeading.0",
                "Shop.UpgradeHeading.1", "Shop.UpgradeHeading.2",
                "Shop.FreezeDisabledColor", "Shop.FreezeEnabledColor")):
            return None
        if (frame.node("Shop.ConfirmLevelText", roi=[0, 630, 540, 71]).hit is not False
                or frame.hit("Rest.Text") is not True or frame.hit("Shop.Expanded") is not True
                or frame.image is not a):
            return None
        return 2
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, RuntimeError, OverflowError):
        return None
