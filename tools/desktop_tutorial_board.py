"""Read-only evidence after desktop_tutorial's shop sequence.

The moving arrow in the guide is a direction cue, never a drag endpoint.
No controller is loaded. All locations returned are logical slots or tiles;
none are valid input coordinates. A second-round image cannot acknowledge
a first-round deployment.
"""
from hashlib import sha256
import json

import desktop_training
from desktop_tutorial import _outlined

VIEW = "shopExpanded"
STAGE = "act3autochess_m01"
MODE = "mode_training_2"


def direction(image, centers, cells):
    """Check the unique source marker and project the shaft, not its moving tip."""
    import numpy as np
    # The source is marked by a solid orange disc. Reject partial and duplicate
    # markers before measuring the shaft against the calibrated melee grid.
    blue, green, red = image.astype("int16").transpose(2, 0, 1)
    orange = (red > 215) & (green > 95) & (green < 205) & (blue < 55) & (red-green > 43)
    marked = [i for i, (x, y) in enumerate(centers)
              if 410 <= orange[y-13:y+13, x-13:x+13].sum() <= 555
              and orange[y-4:y+4, x-4:x+4].all()]
    if len(marked) != 1:
        return {}
    slot = marked[0]
    x, y = centers[slot]
    result = {"sourceSlot": slot}
    left = max(0, min(v[0] for v in cells.values()) - 35)
    top = max(0, min(v[1] for v in cells.values()) - 16)
    if x - 65 <= left or y - 33 <= top:
        return result
    ys, xs = np.where(orange[top:y-33, left:x-65])
    if len(xs) < 400 or np.ptp(xs) < 140:
        return result
    dx, dy = xs + left - x, ys + top - y
    slope = float((dx * dy).sum() / (dx * dx).sum())
    if not 0 < slope < 1 or np.percentile(abs(dy - slope * dx), 99) > 5:
        return result
    distances = sorted((abs(ty-y - slope * (tx-x)), cell)
                       for cell, (tx, ty) in cells.items() if tx < x and ty < y)
    if len(distances) < 2 or distances[0][0] > 7 or distances[1][0] < 20:
        return result
    result.update(slope=round(slope, 6), residualPx=round(distances[0][0], 2),
                  nextResidualPx=round(distances[1][0], 2), candidate=distances[0][1])
    return result


def _capacity(ocr):
    full = ocr([1091, 372, 189, 36], True)
    digit = ocr([1246, 371, 28, 36], True)
    for n in range(9):
        if (desktop_training.marker(full, f"剩余可放置角色：{n}")
                and desktop_training.marker(digit, str(n))):
            return n
    return None


def _operator(row, threshold):
    if not row:
        return None
    best = (row.get("top") or [(None, 0)])[0][0]
    # Never promote a top guess into a confirmed name.
    return dict(top=best, score=row.get("confidence", 0),
                reliable=bool(row.get("operator") == "拜松" and row["confidence"] >= threshold
                              and row["p_empty"] <= 1 - threshold))


class Reader:
    """Uses the frozen kit's geometry and field model, with no device setup."""
    def __init__(self, kit):
        from harness.screen.deploy import read_board, tile_point
        from harness.screen.board import field
        raw = json.loads((kit / "data/catalog-newsim.json").read_text("utf8"))["raw"]
        mode, stage = raw["config"]["modes"][MODE], raw["stages"][STAGE]
        bison = raw["chess"]["chess_char_1_14_a"]
        board = read_board(kit / "calib/board.m01.json")
        if (mode.get("type") != "LOCAL" or mode.get("stages") != [STAGE]
                or MODE not in stage["modes"] or board["stageId"] != STAGE
                or bison["name"] != "拜松" or bison["position"] != "MELEE"
                or stage["options"]["characterLimit"] != 8):
            raise ValueError("训练模式、地图或干员记录不一致")
        self.cells = {tuple(t): tile_point(board, *t, view_name=VIEW)
                      for t in stage["deployTiles"]["normal"]["melee"]}
        hand = json.loads((kit / "calib/hand.json").read_text("utf8"))
        self.centers = hand["centersByView"][VIEW]
        self.model, self.threshold = field.recognizer(), field.FIELD_CONFIDENCE
        if self.model is None or len(self.centers) != 10 or len(self.cells) != 19:
            raise ValueError("缺少已知的训练画面校准或场上识别模型")

    def inspect(self, obs, image, ocr):
        if (obs.kind not in ("trainingHud", "trainingGuide") or type(obs.rnd) is not int
                or obs.rnd not in (1, 2) or image.shape != (720, 1280, 3) or image.dtype != "uint8"
                or not obs.digest or sha256(image.tobytes()).hexdigest() != obs.digest):
            return None
        remaining = _capacity(ocr)
        if remaining is None:
            return None
        data = dict(frame=obs.digest, round=obs.rnd, remaining=remaining)
        if obs.rnd == 2:
            if (obs.guide == "refresh" and _outlined(image, (1117, 432, 1264, 485))
                    and desktop_training.marker(ocr([1195, 437, 47, 40], True), "刷新")):
                data["hint"] = "refresh"
            elif (_outlined(image, (329, 521, 444, 713))
                  and desktop_training.marker(ocr([329, 643, 112, 54], True), "升级")):
                data["hint"] = "upgrade"
            return data
        if (remaining not in (7, 8) or not desktop_training.marker(ocr([1185, 512, 42, 35], True), "1")
                or (remaining == 8 and obs.guide != "deploy")):
            return None
        rgb = image[:, :, ::-1]
        hand = self.model.recognize_bench(rgb, include_empty=True, view=VIEW)
        board = self.model.recognize(rgb, STAGE, view=VIEW, cells=list(self.cells), include_empty=True)
        if (len(hand) != len(self.centers) or {e["slot"] for e in hand} != set(range(len(hand)))
                or len(board) != len(self.cells) or {(e["row"], e["col"]) for e in board} != self.cells.keys()
                or any(1 - self.threshold < e["p_empty"] < self.threshold for e in hand)):
            return None
        ambiguous = [e for e in board if 1 - self.threshold < e["p_empty"] < self.threshold]
        data["unverifiedBoardTiles"] = len(ambiguous)
        occupied = [e for e in hand if e["occupied"]]
        placed = [e for e in board if e["occupied"]]
        if remaining == 8:
            clue = direction(image, self.centers, self.cells)
            if len(occupied) != 1 or occupied[0]["slot"] != clue.get("sourceSlot") or placed:
                return None
            if any((e["row"], e["col"]) == clue.get("candidate") for e in ambiguous):
                return None
            data.update(**clue, handIdentity=_operator(occupied[0], self.threshold))
        else:
            if occupied or len(placed) != 1 or ambiguous:
                return None
            tile = placed[0]
            data.update(occupiedCell=(tile["row"], tile["col"]),
                        boardIdentity=_operator(tile, self.threshold),
                        validatedStage=self.model.is_validated(STAGE))
        return data


class Review:
    """Adjacent-frame analysis of a manual handoff, without emitting commands."""
    def __init__(self):
        self.seen = set()
        self.source = None
        self.slopes = []
        self.candidate = None
        self.after = []
        self.closed = False
        self.last_round = None
        self.issues = set()

    def step(self, obs, evidence):
        if self.closed:
            return "closed"
        if obs.kind not in ("trainingHud", "trainingGuide"):
            self.closed = True
            return "stopped"
        if not obs.digest or obs.digest in self.seen:
            self.issues.add("reused_frame")
            return "duplicate"
        self.seen.add(obs.digest)
        if evidence is not None and (evidence["frame"] != obs.digest or evidence["round"] != obs.rnd):
            self.closed = True
            self.issues.add("different_frame")
            return "different_frame"
        if self.last_round and obs.rnd != self.last_round:
            self.issues.add("round_changed")
            self.closed = True
            return "round_boundary"
        self.last_round = obs.rnd
        if not evidence or obs.rnd != 1:
            self.issues.add("missing_evidence")
            self.closed = True
            return "manual_boundary"
        if evidence.get("unverifiedBoardTiles"):
            self.issues.add("unverified_board_tiles")
        if evidence["remaining"] == 8:
            if (self.after or obs.guide != "deploy" or evidence["handIdentity"]["top"] != "拜松"
                    or self.source not in (None, evidence["sourceSlot"])):
                self.closed = True
                self.issues.add("source_changed")
                self.candidate = None
                return "source_changed"
            self.source = evidence["sourceSlot"]
            if not evidence["handIdentity"]["reliable"]:
                self.issues.add("weak_hand_identity")
            if not evidence.get("candidate"):
                self.issues.add("arrow_absent")
                return "marker_only"
            if (self.candidate not in (None, evidence["candidate"])
                    or any(abs(s - evidence["slope"]) > .01 for s in self.slopes)):
                self.closed = True
                self.issues.add("conflicting_geometry")
                self.candidate = None
                return "conflicting_geometry"
            self.slopes.append(evidence["slope"])
            self.candidate = evidence["candidate"]
            return "geometry_only"
        if (evidence["remaining"] != 7 or len(self.slopes) < 2
                or evidence["occupiedCell"] != self.candidate):
            self.closed = True
            self.issues.add("unmatched_change")
            return "unmatched_change"
        self.after.append(obs.digest)
        if not evidence["boardIdentity"]["reliable"]:
            self.issues.add("weak_board_identity")
        if not evidence["validatedStage"]:
            self.issues.add("unvalidated_stage")
        return "occupancy_only"

    def summary(self):
        issues = set(self.issues)
        if len(self.after) < 2:
            issues.add("insufficient_same_round_after")
        if len(self.slopes) < 2:
            issues.add("insufficient_direction")
        return dict(sourceSlot=self.source, candidate=self.candidate if len(self.slopes) >= 2 else None,
                    directionFrames=len(self.slopes), sameRoundAfter=len(self.after),
                    reasons=sorted(issues), receipt=False, status="manual_deployment")
