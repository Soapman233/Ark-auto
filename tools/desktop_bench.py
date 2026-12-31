"""Verify a single bench cell with the native geometry for its camera view."""
from copy import copy


def _single(reader, image, index, hand, field, view="normal"):
    # A subscriber expects all occupied cells. Don't publish a partial bench.
    if (getattr(reader, "report_recognition", None) or hand.recognizer is not field.recognizer
            or type(image) is not field.np.ndarray or image.shape != (720, 1280, 3)
            or image.dtype != field.np.uint8):
        return None
    model = field.recognizer()
    if (type(model).__module__ != "field_infer" or type(model).__name__ != "FieldRecognizer"
            or len(model.hand) != 10 or model.hand != reader.slots["hand"]["centersByView"]["normal"]):
        return None
    centers = model.hand if view=="normal" else model.hand_views[view]
    if len(centers) != 10 or centers != reader.slots["hand"]["centersByView"][view]:
        return None
    x, y = centers[index]
    if type(x) is not int or type(y) is not int or not (36 <= x <= 1244 and 104 <= y <= 696):
        return None
    # Use the native crop and model, sharing weights only. Other readers can
    # be using the same recognizer at the same time.
    single = copy(model)
    if single is model or type(single) is not type(model):
        return None
    single.hand = [[x, y]]
    if view != "normal":
        single.hand_views = {**model.hand_views, view: [[x,y]]}
    rows = single.recognize_bench(image[:, :, ::-1], include_empty=True, view=view)
    if len(rows) != 1 or rows[0]["slot"] != 0:
        return None
    row = dict(rows[0], slot=index)
    # Avoid deciding boundary cases from a different inference batch size.
    cutoff = field.FIELD_CONFIDENCE + .001
    if row["occupied"] is False and cutoff <= row["p_empty"] <= 1:
        return hand.empty_slot_row(index)
    if (row["occupied"] is True and cutoff <= 1 - row["p_empty"] <= 1
            and cutoff <= row["confidence"] <= 1 and field.confident_operator(row)):
        if identity := field.field_identity(reader, row):
            return dict(screenSlot=index, status="occupied", source="bench", **identity)
    return None


def source_slot(reader, image, index, *, view="normal"):
    """Return the calibrated bench match for index or None, never a tentative hint."""
    if type(index) is not int or not 0 <= index < 10 or view not in ("normal","shopExpanded"):
        return None
    from harness.screen import hand
    from harness.screen.board import field
    try:
        row = _single(reader, image, index, hand, field, view)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, RuntimeError):
        # A different reader or incompatible single-batch model must be read
        # through the full hand path. Errors there still propagate.
        row = None
    if row is not None:
        return row
    matches = [r for r in hand.bench_matches(reader, image, view=view) if r["screenSlot"] == index]
    return matches[0] if len(matches) == 1 else None
