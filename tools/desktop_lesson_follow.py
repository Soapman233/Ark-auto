"""Read-only hints after the first introductory deployment.

The two known round-2 pictures show different prompts and different balances.
Neither picture acknowledges a previous action, a battle result or a purchase.
"""
from hashlib import sha256
import re

from desktop_course import frame_ocr
from desktop_guide import _panel, _training_badge
from desktop_lesson import identify
from desktop_lesson_board import milestone
from desktop_training import marker
from desktop_tutorial import observe as tutorial, _label, _outlined, _teal
from desktop_tutorial_board import _capacity


_REFRESH = (1118, 432, 1265, 485)
_UPGRADE = (329, 522, 444, 713)
_TERMINAL = {"joint", "trainingMenu", "exitPrompt", "interrupted"}


def _round2(image, ocr, obs):
    if (obs.phase != "preparation" or not _panel(image, 45) or _panel(image, 484)
            or not all(marker(ocr(roi, True), text, .95) for roi, text in (
                ([128, 16, 115, 39], "入门协议"), ([140, 16, 94, 35], "入门协议"),
                ([443, 21, 74, 24], "回合2"), ([591, 12, 112, 33], "休息一下"),
                ([791, 20, 43, 28], "25"), ([1164, 97, 84, 34], "准备就绪")))):
        return {}
    refresh, upgrade = _outlined(image, _REFRESH), _outlined(image, _UPGRADE)
    if refresh == upgrade:
        return {}
    if refresh:
        b, g, r = image[439:479, 1126:1258].astype("int16").transpose(2, 0, 1)
        gold = (r > 169) & (g > 94) & (r-g > 18) & (g-b > 25)
        if (obs.guide != "refresh" or gold.mean() < .5
                or not _label(ocr, [1130, 440, 128, 37], "刷新", _REFRESH)
                or not marker(ocr([1185, 420, 24, 22], True), "1", .95)):
            return {}
        phase, funds, cost, remaining = "refresh", 9, 1, 7
    else:
        # The only archived upgrade prompt is still revealing its text.
        # Identify the highlighted control only, never assume it was pressed.
        if (obs.guide is not None or not _teal(image, _UPGRADE)
                or not _label(ocr, [339, 636, 98, 46], "升级", _UPGRADE)
                or not marker(ocr([367, 522, 40, 24], True), "4", .95)):
            return {}
        phase, funds, cost, remaining = "upgrade", 4, 4, 6
    if (_capacity(ocr) != remaining
            or not marker(ocr([1185, 512, 42, 35], True), str(funds), .95)):
        return {}
    return dict(phase=phase, funds=funds, remaining=remaining, cost=cost)


def observe(image, ocr):
    """Classify one fresh BGR image. A phase never authorizes input."""
    if getattr(image, "shape", None) != (720, 1280, 3) or image.dtype != "uint8":
        return dict(kind="unresolved", frame=None, round=None, phase=None)
    obs = tutorial(image, ocr)
    result = dict(kind=obs.kind, frame=obs.digest, round=obs.rnd, phase=None)
    if obs.kind != "trainingHud" or not _training_badge(image):
        return result
    if obs.rnd == 1:
        phase = milestone(obs, image, ocr)
        if phase == "battle_transition":
            result.update(phase=phase)
        elif phase == "deployed_bonds" and identify(image, ocr, obs) == "deployed_trait":
            result.update(phase="deployed_trait", funds=1, remaining=7)
    elif obs.rnd == 2:
        result.update(_round2(image, ocr, obs))
    return result


def _prior_frames(report):
    # Never backfill an unverified or incomplete deployment with later frames.
    steps = report.doc.get("lessonSteps") or []
    last = steps[-1] if steps else {}
    after = last.get("after")
    if (last.get("page") == "deploy" and last.get("kind") == "deployment"
            and last.get("state") == "confirmed" and last.get("round") == 1
            and last.get("facing") == "RIGHT" and isinstance(after, list) and len(after) == 2
            and all(isinstance(d, str) and re.fullmatch("[0-9a-f]{64}", d) for d in after)
            and after[0] != after[1]):
        return set(after)
    return set()


def follow(controller, tasker, report, guard, foreground, *, clock, wait, started):
    """Observe for up to eight seconds. Stop on any prompt needing player help."""
    guard.check()
    begin = clock()
    deadline = min(begin + 8, started + 180)
    seen = _prior_frames(report)
    samples = []
    reads = 0
    first = None

    def finish(status):
        guard.check()
        elapsed = clock() - begin
        return dict(status=status, phase=samples[-1]["phase"] if samples else None,
                    samples=samples, reads=reads, durationMs=round(elapsed * 1000),
                    round=2 if status == "round2" else None)

    def ready():
        guard.check()
        return started <= begin <= clock() < deadline

    if not seen:
        return finish("manual")
    if not ready():
        return finish("timeout")
    foreground()
    while ready() and reads < 16:
        # Avoid submitting a fresh native read at the end of the session.
        at = clock()
        if deadline - at < .75:
            break
        job = controller.post_screencap()
        reads += 1
        while not job.done:
            if not ready():
                return finish("timeout")
            wait(max(0, min(.02, deadline-clock())))
        if not ready():
            return finish("timeout")
        if not job.succeeded:
            return finish("manual")
        image = job.get()
        if getattr(image, "shape", None) != (720, 1280, 3) or image.dtype != "uint8":
            return finish("manual")
        key = sha256(image.tobytes()).hexdigest()
        if key in seen and reads > 1:
            return finish("manual")
        ocr = frame_ocr(tasker, image)
        obs = observe(image, ocr)
        if (obs.get("round") == 2 and obs.get("phase") in ("refresh", "upgrade")
                and getattr(image, "ndim", 0) == 3 and ready() and deadline-clock() >= .5):
            from desktop_lesson_economy import observe as read_shop
            shop = read_shop(image, ocr, observation=obs)
            if shop:
                obs["economy"] = shop
        if not ready() or not 0 <= clock()-at <= 2:
            return finish("timeout")
        if obs["frame"] != key:
            return finish("manual")
        samples.append(dict(obs, atMs=round((at-begin) * 1000)))
        if obs["kind"] in _TERMINAL:
            return finish(obs["kind"])
        if key in seen or obs["kind"] != "trainingHud":
            return finish("manual")
        seen.add(key)
        phase = obs["phase"]
        if phase in ("refresh", "upgrade") and obs["round"] == 2:
            if first:
                if (not .2 <= at-first[0] <= 4
                        or any(first[1][k] != obs[k] for k in ("phase", "funds", "remaining", "cost"))):
                    return finish("manual")
                foreground()
                result = finish("round2" if ready() and 0 <= clock()-at <= 2 else "timeout")
                a, b = first[1].get("economy"), obs.get("economy")
                if (result["status"] == "round2" and a and b and a["frame"] != b["frame"]
                        and all(a[k] == b[k] for k in ("level","slots","phase","funds","remaining","cost"))):
                    result["economy"] = b
                return result
            first = at, obs
        elif first or phase != "battle_transition" or obs["round"] != 1:
            return finish("manual")
        wait(max(0, min(.25 if first else .50, deadline-clock())))
    return finish("timeout")
