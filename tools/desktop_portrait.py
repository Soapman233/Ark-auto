"""Keep the native HUD recognizers first, then check the dim MuMu bonus portrait."""
from functools import lru_cache
import json
from pathlib import Path

RESOURCE = Path(__file__).resolve().parents[1] / ".runtime/ark-full/ArkHarness/resource"
ENTRY = "Command.Identify"
BONUS = "Command.Hud.band_bonus"
DIM = "Desktop.DimBonus"


@lru_cache(maxsize=1)
def _pipeline():
    return json.loads((RESOURCE / "pipeline/COMMAND_HUD.json").read_text("utf-8-sig"))


@lru_cache(maxsize=1)
def _portrait():
    import numpy as np
    from PIL import Image

    with Image.open(RESOURCE / "image" / _pipeline()[BONUS]["template"]) as im:
        if im.size != (56, 56):
            raise ValueError("Unexpected commander template size")
        # The counter below the portrait changes from 0/1 to 1/1. Remove its
        # entire strip and compare each color channel independently in BGR.
        target = np.asarray(im.convert("RGB"), dtype=np.float32)[:48, :, ::-1]
    target = target - target.mean(axis=(0, 1))
    scale = target.std(axis=(0, 1))
    return target / scale, scale


def dim_bonus(image):
    """Require a low-contrast HUD plus a strong match on all three channels."""
    import numpy as np

    if image.shape != (720, 1280, 3):
        return False
    target, scale = _portrait()
    left, top, width, height = _pipeline()[BONUS]["roi"]
    # Match at the calibrated portrait center, allowing one pixel of rounding.
    x0, y0 = left + (width-56)//2, top + (height-56)//2
    for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
        x, y = x0 + dx, y0 + dy
        tile = image[y:y+48, x:x+56].astype(np.float32)
        tile -= tile.mean(axis=(0, 1))
        sigma = tile.std(axis=(0, 1))
        if not np.all((sigma >= scale * .25) & (sigma <= scale * .60)):
            continue
        scores = (target * tile).mean(axis=(0, 1)) / sigma
        if np.min(scores) >= .92 and np.mean(scores) >= .94:
            return True
    return False


def identify_commander(tasker, pc):
    from harness.screen.command import identify_commander as native
    if pc:
        return native(tasker)
    from maa.custom_recognition import CustomRecognition
    from harness.screen.session import run, task_recognition

    class DimPortrait(CustomRecognition):
        def analyze(self, context, argv):
            if dim_bonus(argv.image):
                return self.AnalyzeResult(tuple(_pipeline()[BONUS]["roi"]), {})

    # Appending to the same recognition list reuses the original frame. No
    # second screenshot, retry of a previous action, or request-derived hint.
    nodes = _pipeline()[ENTRY]["next"]
    override = {
        ENTRY: {"next": [*nodes, DIM]},
        DIM: {"recognition": "Custom", "custom_recognition": "ArkReadScreen",
              "pre_delay": 0, "post_delay": 0},
    }
    with task_recognition(tasker, "ArkReadScreen", DimPortrait()):
        job = run(tasker, ENTRY, override)
    if job.finished(DIM):
        return "band_bonus"
    if job.succeeded and job.last in nodes:
        return job.last.removeprefix("Command.Hud.")
    return None
