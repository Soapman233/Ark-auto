"""Read-only secondary evidence for weak normal-view bench slots.

Call only for unresolved hand slots on an unobstructed board. A hint is
never a bench match. The caller also checks the live operation, timer,
round, mode, ledger and destination on both observations.
"""
from copy import copy
from hashlib import sha256
from math import isfinite
import re


OPERATOR = "chess_char_4_01_a"
FROSTLEAF = "chess_char_1_13_a"
# Expected name, tier and minimum native score. Never search for an
# alternate card when the ledger requests an unsupported identity.
_PROFILES = {OPERATOR: ("黑键", 4, .6), FROSTLEAF: ("霜叶", 1, .5)}
_HASH = re.compile("[a-f0-9]{64}")


def eligible(mode, ident, rnd):
    return ((ident == OPERATOR and mode == "mode_multi_funny")
            or (ident == FROSTLEAF and mode == "mode_multi_abyss" and type(rnd) is int and rnd == 1))


def duplicate_recovery_source(request, proof):
    """Classify the verified MuMu opening only. Never grants a drag or Ready."""
    return (isinstance(request, dict) and isinstance(proof, dict)
            and request.get("mode") == "joint" and request.get("device") == "adb"
            and request.get("token") == "127.0.0.1:16384"
            and proof.get("id") == FROSTLEAF
            and request.get("modeId") == proof.get("modeId")
            and eligible(proof.get("modeId"), proof["id"], proof.get("round"))
            and proof.get("stage") == "act3autochess_m12"
            and request.get("stageId") in (None, proof["stage"])
            and proof.get("guarded") is False and proof.get("gesture") is False
            and isinstance(proof.get("noInput"), dict)
            and proof["noInput"].get("reason") == "source_duplicate")


def _score(value):
    return type(value) in (float, int) and 0 <= value <= 1 and isfinite(value)


def _matches(reader, field, row, index, ident):
    # A variant with the same name but a different tier or golden state
    # does not identify the requested card. Require an unambiguous top-1.
    expected, tier, _ = _PROFILES[ident]
    if (type(row["slot"]) is not int or row["slot"] != index
            or row["occupied"] is not True or not _score(row["p_empty"]) or row["p_empty"] > .05
            or type(row["tier"]) is not int or row["tier"] != tier or row["gold"] is not False
            or row["operator"] != expected or not _score(row["confidence"])):
        return False
    top = row["top"]
    if (not isinstance(top, (list, tuple)) or len(top) != 3
            or top[0][0] != row["operator"] or top[0][1] != row["confidence"]
            or any(name == expected or not _score(score) or score > .1 for name, score in top[1:])):
        return False
    identity = field.field_identity(reader, row)
    return bool(identity and identity["id"] == ident and identity["candidateIds"] == [ident])


def hint(reader, image, index, expected_id):
    """Return a serializable observation only, without changing any model or reader."""
    if (type(expected_id) is not str or expected_id not in _PROFILES
            or type(index) is not int or not 0 <= index < 10):
        return None
    from harness.screen import hand
    from harness.screen.board import field
    try:
        if (type(image) is not field.np.ndarray or image.shape != (720, 1280, 3)
                or image.dtype != field.np.uint8 or hand.recognizer is not field.recognizer):
            return None
        model = field.recognizer()
        if (type(model).__module__ != "field_infer" or type(model).__name__ != "FieldRecognizer"
                or len(model.hand) != 10 or model.hand != reader.slots["hand"]["centersByView"]["normal"]):
            return None
        x, y = model.hand[index]
        _, tier, minimum = _PROFILES[expected_id]
        offsets = (0, 4, 8) if expected_id == FROSTLEAF else (0, 4)
        if (type(x) is not int or type(y) is not int
                or not (36 <= x <= 1244 and 104 + offsets[-1] <= y <= 696)):
            return None
        batch = copy(model)
        if batch is model or type(batch) is not type(model):
            return None
        # One batch, same native preprocessor and weights. Frostleaf must
        # also pass a fixed second offset. All crops count as one frame.
        batch.hand = [[x, y-dy] for dy in offsets]
        rows = batch.recognize_bench(image[:, :, ::-1], include_empty=True, view="normal")
        if (len(rows) != len(offsets)
                or not all(_matches(reader, field, row, i, expected_id) for i, row in enumerate(rows))
                or field.confident_operator(rows[0])
                or not minimum <= rows[0]["confidence"] < min(.8, field.FIELD_CONFIDENCE)
                or not all(row["confidence"] >= max(.8, field.FIELD_CONFIDENCE) + .001
                           and field.confident_operator(row) for row in rows[1:])
                or expected_id == FROSTLEAF and rows[2]["confidence"] < .9):
            return None
        # The inner crop excludes the countdown and neighbouring slot. Identical
        # character pixels must not count twice even when another HUD changed.
        subject = image[y-92:y+4, x-24:x+24]
        obs = dict(screenSlot=index, id=expected_id, tier=tier, gold=False,
                   confidence=rows[0]["confidence"], shiftedConfidence=rows[1]["confidence"],
                   frameHash=sha256(field.np.ascontiguousarray(image)).hexdigest(),
                   slotHash=sha256(subject.tobytes()).hexdigest())
        if expected_id == FROSTLEAF:
            obs["shifted8Confidence"] = rows[2]["confidence"]
        return obs
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, RuntimeError, OverflowError):
        return None


def _valid(obs):
    if not isinstance(obs, dict) or type(obs.get("id")) is not str or obs["id"] not in _PROFILES:
        return False
    _, tier, minimum = _PROFILES[obs["id"]]
    return (type(obs.get("tier")) is int and obs["tier"] == tier and obs.get("gold") is False
            and type(obs.get("screenSlot")) is int and 0 <= obs["screenSlot"] < 10
            and _score(obs.get("confidence")) and minimum <= obs["confidence"] < .8
            and _score(obs.get("shiftedConfidence")) and obs["shiftedConfidence"] >= .801
            and (obs["id"] == OPERATOR or
                 _score(obs.get("shifted8Confidence")) and obs["shifted8Confidence"] >= .9)
            and all(isinstance(obs.get(k), str) and _HASH.fullmatch(obs[k]) for k in ("frameHash","slotHash")))


def agree(first, second):
    """Check two slot hints. This does not establish timing or permission to drag."""
    return bool(_valid(first) and _valid(second) and first["id"] == second["id"]
                and first["screenSlot"] == second["screenSlot"]
                and first["frameHash"] != second["frameHash"] and first["slotHash"] != second["slotHash"])


def fresh_native(first, reader, image):
    """After a weak hint, a normal high-confidence match must also use fresh pixels."""
    if not _valid(first) or getattr(image,"shape",None) != (720,1280,3):
        return False
    x, y = reader.slots["hand"]["centersByView"]["normal"][first["screenSlot"]]
    return (sha256(image[y-92:y+4,x-24:x+24].tobytes()).hexdigest() != first["slotHash"]
            and sha256(image.tobytes()).hexdigest() != first["frameHash"])
