"""Cross-check an unresolved joint board detail against its own selection frame."""
from functools import wraps
import json
from time import monotonic


class _MissingPixels(Exception):
    """The field reader requested evidence outside the saved selection."""


class _TileImage:
    """Only support field_rows' BGR reversal and the model's exact normal crop.

    Never fill a missing area with invented pixels. The model still performs
    its own resize, normalization and inference on the original selection.
    """
    __slots__ = ("model", "region", "pixels", "rgb")
    shape = (720, 1280, 3)

    def __init__(self, model, region, pixels, rgb=False):
        self.model, self.region, self.pixels, self.rgb = model, region, pixels, rgb

    def __getitem__(self, key):
        if not self.rgb and key == (slice(None), slice(None), slice(None, None, -1)):
            return _TileImage(self.model, self.region, self.pixels[:, :, ::-1], True)
        if self.rgb and key == self.region:
            return self.pixels
        raise _MissingPixels

    def __array__(self, *args, **kwargs):
        raise _MissingPixels


def _snapshot(rec, image, field):
    # MaaFW can reuse the input buffer. Own the raw bytes, but don't load a
    # cold model or assume that an unfamiliar reader uses one fixed crop.
    if (getattr(field, "__name__", None) == "harness.screen.board.field" and hasattr(field, "np")
            and type(image) is field.np.ndarray and image.shape == _TileImage.shape
            and image.dtype == field.np.uint8 and hasattr(field.recognizer, "cache_info")
            and field.recognizer.cache_info().currsize == 1):
        model = field.recognizer()
        if type(model).__module__ == "field_infer" and type(model).__name__ == "FieldRecognizer":
            # field_rows uses the stage offset on validated maps. Otherwise
            # it installs the calibrated foot as gc and calls recognize(None).
            if model.is_validated(rec.stage):
                if rec.tile not in model.gc:
                    return image.copy()
                x, y = model._anchor(model._stage(rec.stage), rec.tile, "normal")
            else:
                x, y = rec.points[rec.tile]
            if type(x) is type(y) is int and 36 <= x <= 1244 and 108 <= y <= 700:
                region = slice(y - 108, y + 20), slice(x - 36, x + 36)
                return _TileImage(model, region, image[region].copy())
    return image.copy()


def _score(value, low, high=1):
    return type(value) in (float, int) and low <= value <= high


def _level(frame):
    # Require the entire calibrated level strip. Cropping the leading glyph of
    # a two-digit rank would turn a genuine 10 into 1.
    node = "Board.OperatorLevel"
    if frame.roi(node) != [110, 216, 50, 32]:
        return None
    gray = frame.image[216:248, 110:160].min(axis=2)
    readings = []
    for threshold in (210, 235):
        white = gray >= threshold
        masked = frame.image.copy()
        masked[216:248, 110:160] = white[:, :, None] * 255
        rows = type(frame)(frame.context, masked).rows(node)
        if len(rows) != 1 or not _score(rows[0].score, .985):
            return None
        text = rows[0].text.strip()
        if text == "1":
            # A narrow stem, a short flag and no ink from a second character.
            if (white[:, 10:16].sum(axis=0).max() < 18 or white[:, 4:11].sum() < 3
                    or white[:, 18:].sum() > 3 or not 30 <= white.sum() <= 100):
                return None
        elif (len(text) != 2 or not text.isascii() or not text.isdecimal()
              or text.startswith("0") or white[:, :24].sum() < 30 or white[:, 24:].sum() < 30):
            return None
        readings.append(int(text))
    return readings[0] if readings[0] == readings[1] else None


def _variant(reader, detail, row, tile, facing):
    """Resolve the two variants only with an occupied tile and an exact name."""
    name = detail.get("name")
    ids = detail.get("candidateIds") or ()
    if (not name or detail.get("id") is not None or len(ids) != 2 or len(set(ids)) != 2
            or detail.get("kind") not in (None, "chess")
            or (row.get("row"), row.get("col")) != tile or row.get("occupied") is not True
            or not _score(row.get("p_empty"), 0, .002) or row.get("operator") != name
            or not _score(row.get("confidence"), .90)
            or not _score(row.get("tier_confidence"), .995)
            or type(row.get("tier")) is not int or type(row.get("gold")) is not bool
            or facing not in ("RIGHT", "LEFT", "UP", "DOWN") or row.get("dir") != facing
            or not _score(row.get("dir_confidence"), .99)):
        return None
    choices = {cid: data for kind, cid, data in reader.shop_names.get(name, ()) if kind == "chess"}
    if set(choices) != set(ids) or detail.get("baseId") not in choices:
        return None
    levels = {}
    for cid, data in choices.items():
        level = (data.get("status") or {}).get("level")
        if (data.get("tier") != row["tier"] or data.get("baseId") != detail["baseId"]
                or data.get("isGolden") is not (cid != detail["baseId"])
                or data.get("isHidden") or type(level) is not int or level in levels):
            return None
        levels[level] = cid
    cid = next(key for key in choices if choices[key]["isGolden"] == row["gold"])
    return cid, levels


def _confirm(rec, frame, detail, image, field):
    model = field.recognizer()
    if model is None or (isinstance(image, _TileImage) and image.model is not model):
        return None
    try:
        rows = field.field_rows(model, image, rec.stage, {rec.tile: rec.points[rec.tile]}, {}, all_points=True)
    except _MissingPixels:
        return None
    if len(rows) != 1:
        return None
    variant = _variant(rec.reader, detail, rows[0], rec.tile, rec.facings.get(rec.tile))
    if variant is None:
        return None
    cid, levels = variant
    names = frame.rows("Board.CarriedName", expected=rec.reader.chess_detail_expected)
    if (len(names) != 1 or not _score(names[0].score, .95)
            or field.clean(names[0].text) != detail["name"]):
        return None
    original = frame.rows("Board.OperatorLevel")
    if len(original) > 1:
        return None
    if original:
        text = original[0].text.strip()
        if not _score(original[0].score, 0, .97) or (text.isdecimal() and int(text) in levels):
            return None
    level = _level(frame)
    if levels.get(level) != cid:
        return None
    return {**detail, "id": cid, "candidateIds": [cid], "rankProof": {
        "level": level, "tier": rows[0]["tier"], "gold": rows[0]["gold"],
        "nameConfidence": rows[0]["confidence"], "tierConfidence": rows[0]["tier_confidence"]}}


def _install(board_read, field):
    cls = board_read.BoardReadRecognition
    original = cls.analyze
    if getattr(original, "_desktop_rank", False) is True:
        return

    @wraps(original)
    def analyze(rec, context, argv):
        # Native checks include scene, details state, round, funds and selection.
        result = original(rec, context, argv)
        kind = json.loads(argv.custom_recognition_param)
        task_id = getattr(getattr(argv, "task_detail", None), "task_id", None)
        if kind == "pick":
            rec._rank_pick = None
            mode = getattr(rec.reader, "mode_id_hint", None) or ""
            if (result and type(task_id) is int and task_id > 0
                    and mode.startswith("mode_multi_") and rec.field == "normal"
                    and rec.stage in rec.reader.mode_records.get(mode, {}).get("stages", ())
                    and rec.hud and rec.tile in rec.facings and rec.tile not in rec.summons
                    and not rec.allow_missing and rec.tile not in rec.uncertain_tiles
                    and tuple(result[:2]) == tuple(rec.points[rec.tile])):
                rec._rank_pick = (rec.tile, rec.hud, rec.stage, mode, monotonic(), _snapshot(rec, argv.image, field), task_id)
        elif kind == "read" and result is not None:
            pick = getattr(rec, "_rank_pick", None)
            rec._rank_pick = None
            if (pick and pick[:4] == (rec.tile, rec.hud, rec.stage, rec.reader.mode_id_hint)
                    and pick[6] == task_id
                    and 0 <= monotonic() - pick[4] <= 2.0
                    and result.detail.get("id") is None and len(result.detail.get("candidateIds") or ()) == 2):
                proof = _confirm(rec, board_read.Frame(context, argv.image), result.detail, pick[5], field)
                if proof:
                    return rec.AnalyzeResult(result.box, proof)
        return result

    analyze._desktop_rank = True
    cls.analyze = analyze


def install():
    from harness.screen import board_read
    from harness.screen.board import field
    _install(board_read, field)
