"""Offline introductory tutorial replay, never a controller.

A pair of different, consistent screenshots can record a simulated intent.
Two later screenshots must show its expected transition. Even a successful
transition cannot prove who made the game input or that the server accepted it.
"""
from dataclasses import dataclass, field
from hashlib import sha256

import desktop_training

STEPS = ("briefing_ready", "confirm_strategy", "select_wisadel", "squad_ready",
         "preview_bison", "purchase_bison")
PHASES = ("briefing", "selection", "squad", "squad", "preparation", "preparation")
# The rectangles are measured outline search regions on 1280x720 captures.
# They are not tap coordinates. Each side must be visible in this observation.
BRIEF = (978, 613, 1268, 705)
STRATEGY = (973, 615, 1276, 713)
SQUAD = (520, 359, 650, 603)
SQUAD_READY = (987, 611, 1261, 701)
SHOP = (935, 520, 1093, 711)


def _outlined(image, rect):
    left, top, right, bottom = rect
    for y in (top, bottom):
        if (image[y-5:y+6, left:right].min(2) >= 211).mean(1).max() < .92:
            return False
    for x in (left, right):
        if (image[top:bottom, x-5:x+6].min(2) >= 211).mean(0).max() < .92:
            return False
    return True


def _label(ocr, roi, text, rect):
    rows = [r for r in ocr(roi, False) if r.score >= .90]
    if len(rows) != 1 or "".join(rows[0].text.split()) != text:
        return False
    x, y, w, h = rows[0].box
    return (w > 0 and h > 0 and rect[0] < x < x+w < rect[2]
            and rect[1] < y < y+h < rect[3])


def _teal(image, rect):
    l, t, r, b = rect
    blue, green, red = image[t:b, l:r].astype("int16").transpose(2, 0, 1)
    return ((green - red > 55) & (blue - red > 44) & (green > 105)).mean() > .20


@dataclass(frozen=True)
class Observation:
    digest: str
    kind: str
    phase: str | None
    guide: str | None
    rnd: int | None
    cue: str | None = None
    change: str | None = None
    portrait: object = field(default=None, repr=False, compare=False)


def observe(image, ocr):
    """Read this frame only. OCR uses the same contract as desktop_training."""
    digest = sha256(image.tobytes()).hexdigest()
    if image.shape != (720, 1280, 3) or image.dtype != "uint8":
        return Observation(digest, "unresolved", None, None, None)
    return _observe(image, ocr, desktop_training.inspect(image, ocr), digest)


def cue_for_client(image, ocr, info):
    """Optional single-frame hint only. No cross-frame identity or tap permission."""
    if info.get("kind") not in ("trainingHud", "trainingGuide"):
        return None
    cue = _observe(image, ocr, info, "").cue
    # A portrait match with a previous frame is unavailable in a still image.
    return "review_purchase" if cue == "purchase_bison" else cue


def _observe(image, ocr, info, digest):
    kind, phase, guide = info["kind"], info.get("phase"), info.get("guide")
    rnd = info.get("round")
    cue = change = portrait = None

    def exact(roi, text):
        return desktop_training.marker(ocr(roi, True), text)

    if kind in ("trainingHud", "trainingGuide"):
        if phase == "briefing" and guide == phase:
            if (_outlined(image, BRIEF) and _teal(image, BRIEF)
                    and _label(ocr, [995, 624, 252, 70], "准备就绪", BRIEF)):
                cue = STEPS[0]
        elif phase == "selection" and guide == phase:
            change = "strategy_screen"
            if (_outlined(image, STRATEGY) and _teal(image, STRATEGY)
                    and _label(ocr, [980, 618, 280, 90], "确认选择", STRATEGY)
                    and exact([981, 354, 251, 50], "杜遥夜")):
                cue = STEPS[1]
        elif phase == "squad" and guide == phase:
            if _label(ocr, [528, 531, 116, 37], "维什戴尔", SQUAD):
                if exact([1210, 471, 50, 39], "0/2"):
                    change = "empty_squad"
                    if _outlined(image, SQUAD):
                        cue = STEPS[2]
                elif exact([1210, 471, 50, 39], "1/2"):
                    # Count alone would also match an unrelated operator.
                    blue, green, red = image[368:596, 523:529].mean((0, 1))
                    if red > 42 and red > 1.5 * green and red > 2 * blue:
                        change = "wisadel_selected"
                        if (_outlined(image, SQUAD_READY) and _teal(image, SQUAD_READY)
                                and _label(ocr, [995, 624, 252, 70], "准备就绪", SQUAD_READY)):
                            cue = STEPS[3]
        elif phase == "preparation" and rnd == 1 and guide:
            funds = [1185, 512, 42, 35]
            price = [1002, 522, 24, 21]
            label = [942, 667, 139, 36]
            if guide in ("shop", "trait", "preparation", "funds") and exact(funds, "3") and exact(price, "2"):
                # Retain a small normalized crop only in memory for the two
                # shop stages. The confirmation text covers the original name.
                portrait = image[548:583, 995:1063].mean(2)
                if _label(ocr, label, "拜松", SHOP):
                    change = "initial_shop"
                    if guide == "shop" and _outlined(image, SHOP):
                        cue = STEPS[4]
                elif _label(ocr, label, "确认购买", SHOP):
                    change = "purchase_preview"
                    if (guide == "shop" and _outlined(image, SHOP)
                            and _teal(image, (952, 631, 1065, 702))):
                        cue = STEPS[5]
            elif (guide in ("bench", "deploy") and exact(funds, "1")
                    and not ocr(price, True) and not ocr(label, False)
                    and image[545:659, 956:1076].std(2).mean() < 3):
                change = "slot_empty_funds_1"
    return Observation(digest, kind, phase, guide, rnd, cue, change, portrait)


def _same_card(left, right):
    import numpy as np
    return (left is not None and right is not None and left.shape == right.shape
            and left.std() > 2 and right.std() > 2
            and np.corrcoef(left.ravel(), right.ravel())[0, 1] >= .98)


class Replay:
    """Ordered, single-use replay. No device, callback, gesture or time source."""
    expected = ("strategy_screen", "empty_squad", "wisadel_selected", "initial_shop",
                "purchase_preview", "slot_empty_funds_1")

    def __init__(self):
        self.index = 0
        self.pending = None
        self.paused = self.terminal = None
        self.seen = set()
        self.first = self.evidence = self.portrait = None
        self.misses = 0

    def pause(self, reason="paused"):
        self.first = self.evidence = None
        self.paused = reason

    def resume(self):
        # Never clear an unacknowledged intent or a terminal stop.
        if not self.terminal:
            self.paused = None
            self.misses = 0

    def step(self, obs):
        if self.terminal:
            return {"status": self.terminal}
        if obs.kind in ("joint", "exitPrompt", "interrupted", "trainingMenu"):
            self.terminal = obs.kind
            return {"status": self.terminal}
        if self.paused:
            return {"status": self.paused}
        if obs.kind not in ("trainingHud", "trainingGuide"):
            self.pause("unverified")
            return {"status": self.paused}
        if self.index == len(STEPS):
            return {"status": "manual_deployment"}
        repeated = obs.digest in self.seen
        self.seen.add(obs.digest)
        result = {"status": "observing"}
        if self.pending:
            changed = obs.change == self.expected[self.index]
            if self.pending == "preview_bison":
                changed = changed and _same_card(self.portrait, obs.portrait)
            if not changed or repeated:
                self.evidence = None
                self.misses += 1
                if self.misses >= 4:
                    self.pause("stalled")
                return {"status": self.paused or "waiting_transition"}
            self.misses = 0
            if self.evidence is None:
                self.evidence = obs.digest
                return {"status": "rechecking_transition"}
            result.update(status="transition", transition=self.pending,
                          after=[self.evidence, obs.digest])
            self.index += 1
            self.pending = self.evidence = None
            if self.index == len(STEPS):
                self.portrait = None
                return result
        if (repeated or obs.phase != PHASES[self.index] or obs.cue != STEPS[self.index]
                or (obs.phase == "preparation" and obs.rnd != 1)
                or (self.index == 5 and not _same_card(self.portrait, obs.portrait))):
            self.first = None
            return result
        if self.first is None:
            self.first = obs
            return result
        if self.index in (4, 5) and not _same_card(self.first.portrait, obs.portrait):
            self.first = None
            return {"status": "card_mismatch"}
        self.pending = STEPS[self.index]
        if self.index == 4:
            self.portrait = obs.portrait
        result.update(status="simulated", intent=self.pending, before=[self.first.digest, obs.digest])
        self.first = None
        return result
