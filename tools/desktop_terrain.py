"""Occluded board markers for the desktop reader. No account or request data.

Use the shipped stage templates first. A visible fragment must agree with
three separated patches of fixed terrain. Only the geometry and 64-bit
luminance hashes, colour difference and contrast are kept for those patches.
"""
from functools import lru_cache, wraps
from pathlib import Path


STAGE = Path(__file__).resolve().parents[1] / ".runtime/ark-full/ArkHarness/resource/image/stage"
M06 = "act3autochess_m06"
M11 = "act3autochess_m11"

# Each fragment comprises template name, source rectangle, observed rectangle.
# A closed shop exposes two small separated rock edges on M06. On M11 the
# same paired pits are visible in both views, including the offset boss field.
ROCK = ("m06-expanded", (0, 0, 57, 52), (502, 192, 57, 52))
EDGES = (("m06-normal", (0, 38, 24, 24), (509, 288, 24, 24)),
         ("m06-normal", (70, 32, 20, 33), (579, 282, 20, 33)))
ICE = ("m11-normal-a", (0, 0, 119, 56))
PITS = (*ICE, (798, 248, 119, 56))

# Feature rows are (rectangle, mean-threshold bits, red minus blue, contrast).
# M06 includes the paving, double crate and two rock formations. M11 uses
# the left ledge, cliff, lower ice blocks and the ice path by the pits.
PROFILES = {
    True: (
        (M06, (ROCK,), (
            ((304, 152, 120, 96), 0x00777703e0f0f0e3, 49, 13),
            ((843, 182, 88, 144), 0xc37f3da1bfbe8080, 41, 26),
            ((244, 379, 216, 64), 0xdf9c0c47454fdfc6, 97, 14),
            ((434, 144, 64, 104), 0x23001f1f0379fdfb, 86, 25))),
        (M11, ((*ICE, (739, 198, 101, 51)),), (
            ((294, 195, 128, 72), 0x007177f7f77f0f2e, -27, 33),
            ((189, 190, 96, 128), 0xf076737130266278, -87, 31),
            ((260, 385, 144, 64), 0x6f6f5e5e183c2c00, -53, 47),
            ((640, 215, 72, 96), 0xee82c2e2fe7e4101, -77, 28))),
        (M11, ((*ICE, (773, 198, 101, 51)),), (
            ((327, 195, 128, 72), 0x0077f77777370f3f, -31, 33),
            ((222, 190, 96, 128), 0x7a39383826233c7e, -89, 26),
            ((293, 385, 96, 64), 0xbdbd3b3b13030000, -48, 52),
            ((673, 215, 72, 96), 0xfe03c3e2fe7f0101, -77, 26))),
    ),
    False: (
        (M06, EDGES, (
            ((280, 185, 144, 112), 0x0077777702e0f0e0, 51, 14),
            ((918, 225, 112, 176), 0xff3f35b19b9ac0c0, 43, 27),
            ((201, 472, 208, 80), 0xef9f876362626e50, 98, 14),
            ((430, 182, 80, 128), 0xb3849f8f03797d79, 89, 23))),
        (M11, (PITS,), (
            ((270, 237, 144, 80), 0x00007277f3f77704, -26, 31),
            ((156, 223, 88, 152), 0x00e0f7f1f0604603, -85, 42),
            ((238, 476, 128, 80), 0x474747c7d7143600, -53, 39),
            ((682, 203, 96, 120), 0x387d7f7e3c8080c0, -61, 37))),
        (M11, (PITS,), (
            ((270, 237, 144, 80), 0x003077f777773707, -30, 34),
            ((156, 223, 88, 152), 0xf0f3717070400180, -91, 35),
            ((238, 476, 128, 80), 0x77777767670e0600, -42, 57),
            ((682, 203, 96, 120), 0x7f7d7f7c3c8080c0, -59, 38))),
    ),
}


@lru_cache(maxsize=8)
def _template(fragment):
    import numpy as np
    from PIL import Image
    name, (x, y, w, h), (_, _, width, height) = fragment
    with Image.open(STAGE / f"stage-{name}.png") as source:
        if x + w > source.width or y + h > source.height:
            return None
        tile = source.convert("L").crop((x, y, x+w, y+h))
        if (w, h) != (width, height):
            tile = tile.resize((width, height), Image.Resampling.BILINEAR)
        step = 2 if width >= 40 else 1
        ref = np.asarray(tile, dtype=np.float32)[::step, ::step]
        ref = ref - ref.mean()
        return step, ref / max(float(np.linalg.norm(ref)), 1e-6)


def _visible(image, fragment):
    """Normalized correlation over a two-pixel calibration tolerance."""
    import numpy as np
    try:
        template = _template(fragment)
    except OSError:
        return False
    if template is None:
        return False
    step, reference = template
    x, y, w, h = fragment[2]
    area = image[y-2:y+h+2, x-2:x+w+2] @ np.array([.114, .587, .299], dtype=np.float32)
    tiles = np.lib.stride_tricks.sliding_window_view(area, (h, w))[:, :, ::step, ::step]
    centered = tiles - tiles.mean(axis=(-2, -1), keepdims=True)
    norm = np.sqrt((centered * centered).sum(axis=(-2, -1)))
    score = (centered * reference).sum(axis=(-2, -1)) / np.maximum(norm, 1e-6)
    return float(score.max()) >= .89


def _matches(image, row):
    import numpy as np
    (x, y, w, h), expected, warmth, contrast = row
    pixels = image[y:y+h, x:x+w]
    grid = pixels.reshape(8, h//8, 8, w//8, 3).mean(axis=(1, 3))
    b, _, r = grid.mean(axis=(0, 1))
    if abs(r - b - warmth) > 17:
        return False
    luma = grid @ np.array([.114, .587, .299])
    bits = int.from_bytes(np.packbits(luma > luma.mean()).tobytes(), "big")
    return (bits ^ expected).bit_count() <= 7 and .7 * contrast <= luma.std() <= 1.35 * contrast


def detect(image, expanded):
    """Geometry-only check on a normalized BGR frame. Caller guards the scene."""
    import numpy as np
    if (not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3)
            or image.dtype != np.uint8 or type(expanded) is not bool):
        return None
    candidates = set()
    seen = {}
    for stage, fragments, rows in PROFILES[expanded]:
        if fragments not in seen:
            seen[fragments] = all(_visible(image, marker) for marker in fragments)
        if seen[fragments] and sum(_matches(image, row) for row in rows) >= 3:
            candidates.add(stage)
    return next(iter(candidates)) if len(candidates) == 1 else None


def install():
    """Install before the first frame. Native results and conflicts always win."""
    from harness.screen.native import Frame, STAGE_MARKERS
    original = Frame.stage_id
    if getattr(original, "_desktop_terrain", False) is True:
        return False

    @wraps(original)
    def stage_id(frame):
        result = original(frame)
        if result is not None:
            return result
        # Native None means either zero or several hits. Only a complete set
        # of explicit misses qualifies. Frame.node reuses the same-frame cache.
        if not STAGE_MARKERS or any(getattr(frame.node(key), "hit", None) is not False
                                    for _, key in STAGE_MARKERS):
            return None
        if (frame.scene() != "preparation" or not frame.hit("Rest.Text")
                or any(frame.hit(key) for key in ("Board.FacingCancelIcon", "Screen.MatchInfoPanel",
                                                  "Screen.OperatorDetailsVisible", "Recovery.Notice"))):
            return None
        expanded = getattr(frame.node("Shop.Expanded"), "hit", None)
        return detect(frame.image, expanded)

    stage_id._desktop_terrain = True
    Frame.stage_id = stage_id
    return True
