"""Screen evidence for the first introductory deployment.

milestone() needs only the OCR callback of the captured image. Reader and
Review are for multi-frame verification. No phase, score or transition here
authorizes a gesture or proves which controller made a move.
"""
from hashlib import sha256

from desktop_training import marker
import desktop_tutorial_board as board


def milestone(obs, image, ocr):
    """A single frame may support a hint, never a confirmed deployment."""
    if (getattr(obs, "kind", None) != "trainingHud" or type(getattr(obs, "rnd", None)) is not int
            or obs.rnd != 1 or getattr(image, "shape", None) != (720, 1280, 3)
            or image.dtype != "uint8" or obs.digest != sha256(image.tobytes()).hexdigest()):
        return None
    prompt = obs.phase == "preparation" and obs.guide == "deploy"
    if not prompt and obs.phase != "training":
        return None

    def exact(area, value):
        return marker(ocr(area, True), value, .95)

    if not (exact([140, 16, 94, 35], "入门协议") and exact([443, 21, 74, 24], "回合1")
            and exact([791, 20, 43, 28], "25")):
        return None
    phase = ocr([591, 12, 112, 33], True)
    battle = marker(phase, "开始作战", .95)
    if not battle:
        if not (marker(phase, "休息一下", .95) and exact([1164, 97, 84, 34], "准备就绪")
                and exact([1185, 512, 42, 35], "1")):
            return None
        capacity = board._capacity(ocr)
        if prompt:
            return "deploy_prompt" if capacity == 8 else None
        if capacity != 7:
            return None
    elif prompt or ocr([1164, 97, 84, 34], True):
        return None
    # The two digits are on-screen badge labels, not a count of operators.
    if (exact([589, 113, 24, 22], "炎") and exact([653, 113, 55, 22], "坚守")
            and all(exact([x - 11, 95, 22, 22], "2") for x in (600, 680))):
        return "battle_transition" if battle else "deployed_bonds"
    return None


def _chip(image, center):
    """Keep only a zero-mean unit-length face patch, never the full capture."""
    import numpy as np
    from PIL import Image

    x, y = center
    face = image[y-62:y-30, x-17:x+21].mean(2, dtype=np.float32)
    if face.shape != (32, 38) or face.std() < 5:
        return None
    # In the shop-expanded calibration units on row 10 have about 7/8
    # the scale of the bench. Exclude the orange tutorial disc at their feet.
    face = np.asarray(Image.fromarray(face).resize((34, 28), Image.Resampling.BILINEAR))
    face = face - face.mean()
    norm = np.linalg.norm(face)
    return face / norm if norm > 1 else None


def _appearance(chip, windows):
    """Search all eligible tiles to reject an accidental or ambiguous match."""
    import numpy as np

    if chip is None or len(windows) != 19:
        return None
    found = []
    for tile, patch in windows.items():
        if patch.shape != (38, 44):
            return None
        # Only permit +/-5 px of idle animation in either direction.
        samples = np.lib.stride_tricks.sliding_window_view(patch, chip.shape)
        centered = samples - samples.mean((2, 3), keepdims=True)
        norms = np.sqrt((centered**2).sum((2, 3)))
        scores = (centered*chip).sum((2, 3)) / np.maximum(norms, 1)
        found.append((float(scores.max()), tile))
    found.sort(reverse=True)
    (best, tile), (second, _) = found[:2]
    return dict(tile=tile, score=round(best, 4), runnerUp=round(second, 4),
                unique=best >= .80 and best-second > .20)


def _right_arrow(image, point):
    """Cross-check the visible right-pointing gold chevron at the unit's feet."""
    import numpy as np

    x, y = point
    patch = image[y-28:y+39, x-33:x+34]
    if patch.shape != (67, 67, 3):
        return False
    blue, green, red = patch.astype("int16").transpose(2, 0, 1)
    gold = ((red >= 64) & (green >= 30) & (5*red > 6*green) & (green > blue*3)
            & (5*blue < red) & (5*green > 2*red))

    def wedge(mask):
        # Tip is to the right of both branches. A solid block or vertical
        # border next to the tile is not a direction marker.
        crop = mask[19:48, 50:67]
        ys, xs = np.where(crop)
        top, mid, low = xs[ys < 7], xs[(ys >= 11) & (ys < 18)], xs[ys > 21]
        return (85 <= len(xs) <= 195 and len(top) >= 10 and len(low) >= 10 and len(mid) >= 30
                and mid.max() >= 13 and mid.mean() > max(top.mean(), low.mean()) + 3)
    return bool(wedge(gold) and not any(wedge(np.rot90(gold, n)) for n in (1, 2, 3)))


def _bison_pair(raw):
    """Validate the catalog before using these two board-only bonds."""
    bonds = ("yanShip", "steadShip")
    for key, name in zip(bonds, ("炎", "坚守")):
        bond = raw["bonds"][key]
        if bond["name"] != name or bond["countMode"] != "BOARD" or bond["countsHand"] is not False:
            return False
    matches = {key for key, chess in raw["chess"].items()
               if set(chess.get("bonds") or ()) == set(bonds)}
    return matches == {"chess_char_1_14_a", "chess_char_1_14_b"} and all(
        raw["chess"][key]["name"] == "拜松" for key in matches)


class Reader:
    """Construct explicitly for video/replay analysis. inspect returns transient data."""

    def __init__(self, kit):
        import json
        self.reader = board.Reader(kit)
        raw = json.loads((kit / "data/catalog-newsim.json").read_text("utf8"))["raw"]
        if not _bison_pair(raw):
            raise ValueError("无法从当前目录核实拜松的羁绊")

    def inspect(self, obs, image, ocr):
        import numpy as np
        phase = milestone(obs, image, ocr)
        if not phase:
            return None
        if phase == "battle_transition":
            return dict(frame=obs.digest, round=obs.rnd, phase=phase)
        data = self.reader.inspect(obs, image, ocr)
        if not data or data["remaining"] != (8 if phase == "deploy_prompt" else 7):
            return None
        if phase == "deploy_prompt":
            source = self.reader.centers[data["sourceSlot"]]
            return dict(data, phase=phase, _face=_chip(image, source))

        tile = data["occupiedCell"]
        point = self.reader.cells[tile]
        # White HUD letters provide a local reference for the tutorial dimmer.
        # Retain both predictions, never use the second as a confidence override.
        white = float(np.percentile(image[368:406, 1093:1278], 99.9))
        if not 85 <= white <= 115 and not 230 <= white <= 255:
            return None
        gain = 255 / white
        rgb = image[:, :, ::-1]
        lit = np.clip(rgb.astype("float32") * gain, 0, 255).astype("uint8")
        raw, adjusted = [self.reader.model.recognize(
            arr, board.STAGE, view=board.VIEW, cells=[tile], include_empty=True)[0]
            for arr in (rgb, lit)]
        arrow = _right_arrow(image, point)
        threshold = self.reader.threshold
        facing = arrow and all(row.get("dir") == "RIGHT" and row.get("dir_confidence", 0) >= threshold
                               and row["p_empty"] <= 1-threshold for row in (raw, adjusted))
        windows = {k: image[y-56:y-18, x-20:x+24].mean(2, dtype=np.float32)
                   for k, (x, y) in self.reader.cells.items()}
        return dict(data, phase=phase, gain=round(gain, 4), arrow=arrow,
                    originalDirection=raw.get("dir"), directionConfidence=raw.get("dir_confidence"),
                    facing="RIGHT" if facing else None,
                    corrected=board._operator(adjusted, threshold),
                    normalTierOne=bool(adjusted.get("tier") == 1 and adjusted.get("gold") is False
                                       and adjusted.get("tier_confidence", 0) >= threshold),
                    _windows=windows)


class Review:
    """Follow the same-round handoff independently from any submitted action."""

    def __init__(self):
        self.motion = board.Review()
        self.chips = []
        self.crosschecks = []
        self.transition = False

    def step(self, obs, evidence):
        if self.motion.closed:
            return "closed"
        if (evidence and evidence.get("phase") == "battle_transition" and obs.kind == "trainingHud"
                and obs.phase == "training" and type(obs.rnd) is int and obs.rnd == 1
                and evidence.get("round") == obs.rnd and obs.digest == evidence.get("frame")
                and obs.digest not in self.motion.seen):
            self.transition = bool(self.crosschecks)
            self.motion.closed = True
            self.chips.clear()
            return "battle_transition" if self.transition else "unmatched_battle"
        code = self.motion.step(obs, evidence)
        if code == "geometry_only":
            self.chips.append(evidence.get("_face"))
            self.chips = self.chips[-2:]
        if self.motion.closed:
            self.chips.clear()
        if code != "occupancy_only":
            return code
        matches = [_appearance(face, evidence.get("_windows", {})) for face in self.chips]
        consistent = (len(matches) == 2 and all(match and match["unique"] and
                      match["tile"] == self.motion.candidate for match in matches))
        corrected = evidence.get("corrected") or {}
        corroborated = bool(evidence.get("phase") == "deployed_bonds" and consistent
                            and corrected.get("top") == "拜松" and evidence.get("normalTierOne")
                            and evidence.get("facing") == "RIGHT")
        self.crosschecks.append(dict(matches=matches, corroborated=corroborated,
                                     facing=evidence.get("facing"), corrected=corrected,
                                     original=evidence["boardIdentity"], gain=evidence.get("gain"),
                                     directionConfidence=evidence.get("directionConfidence")))
        return "corroborated" if corroborated else "occupancy_only"

    def summary(self):
        result = self.motion.summary()
        result.update(crosschecks=self.crosschecks, battleTransition=self.transition,
                      corroboratedFrames=sum(e["corroborated"] for e in self.crosschecks))
        return result
