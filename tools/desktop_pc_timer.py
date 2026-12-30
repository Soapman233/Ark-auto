"""Distinguish the PC joint timer from the match-info X on one native frame.

MAA's recognition API ignores the task-level inverse flag. Use a positive
obstruction test, retaining the original X as its box source. No input, timer
reading, wall clock estimate or decision is produced here.
"""
from hashlib import sha256
import json

OBSTRUCTION = "Scene.Obstruction"
CROSS = "Screen.MatchInfoCross"
TITLE = "Panel.MatchInfoTitle"
GUARD = "ArkAuto.PcMatchInfo"
CHECK = "ArkAuto.PcTimerConflict"
_VETO = ("Multi.Spectating", "Screen.DragIcon", "Battle.ReadyPrompt",
         "Screen.EnemyPanel", "Scene.ActionBoundary")
_ORDER = ("Battle.MultiReadyWaiting", "Battle.LeaderActive", "Battle.Settlement")
_ORDER_PROFILE = _ORDER + ("Battle.LeaderHud", "Battle.BadgeColor", "Round.Number",
                           "Rest.Text", "Battle.CancelReadyText", *_VETO)
_ORDER_HASH = "c5bd0553eb8f28acd1e1e7230d886252ae5cc735a6a3ceba87bec9b95801b486"
_PROFILE = (OBSTRUCTION, CROSS, TITLE, "Screen.PrepHud", "Rest.Text", "Prep.ReadyText",
            "Screen.Mode", "Round.Number", "Screen.PrepSeconds", *_VETO)
_PC = "882128e7e7dbac08d6cd2359e9848a4482f074c94fff1db79fc44402a9566b6d"
TIMER_PROFILE = _PROFILE + (GUARD,)
TIMER_HASH = "07b8daef6f1479e9220a02f4573229b4db929a2d86aac8091fd7c444d41946ae"


def _profile(resource, names):
    profile = {}
    for name in names:
        raw = resource.get_node_data(name)
        profile[name] = {k: raw[k] for k in ("enabled", "inverse", "recognition")}
    data = json.dumps(profile, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return profile, sha256(data).hexdigest()


def _badge(image):
    if (image.shape != (720, 1280, 3) or image.dtype.name != "uint8"
            or not image.flags.c_contiguous):
        return False
    # The protruding white face extends well to the left of the X. Inside
    # it, a blue stroke must continue into the lower half of the digits.
    b, g, r = image[24:118, 1149:1248].astype("int16").transpose(2, 0, 1)
    pale = (b >= 180) & (g >= 180) & (r >= 180) & (abs(b-r) <= 60) & (abs(g-r) <= 60)
    if ((image[35:46, 1204:1215].max(2) < 175).sum() >= 4
            or pale[8:20, 10:27].sum() < 120 or pale[12:20, 44:52].sum() < 54
            or pale[16:47, 23:62].sum() < 600):
        return False
    blue = (b-r > 65) & (b-g > 45) & (b > 120)
    if blue[16:55, 5:61].sum() < 115 or blue[37:55, 5:61].sum() < 65:
        return False
    red = (r-b > 75) & (r-g > 90) & (r >= 165)
    return bool(red[68:93, :45].sum() >= 765 and red[68:93, 45:].sum() >= 560
                and pale[73:86, 5:27].sum() >= 18 and pale[71:89, 32:98].sum() >= 165)


def _uncovered(image):
    # A dark bond-detail overlay can obscure the board without the
    # members icon matching. Require visible board texture above centre.
    if (image[155:220:2, 540:822:2].max(2) < 80).mean() > .75:
        return False
    # The equipment discard target and the amber capacity notice can
    # persist during the transition back to an otherwise normal shop.
    b, g, r = image[638:682, 1135:1263].astype("int16").transpose(2, 0, 1)
    if ((r-g > 45) & (r-b > 15) & (r > 78)).sum() >= 600:
        return False
    b, g, r = image[662:691, 467:814].astype("int16").transpose(2, 0, 1)
    if ((r-g > 45) & (r-b > 90) & (r > 150) & (g > 77)).sum() >= 3800:
        return False
    # The details panel can be fading while both native ready labels are
    # still readable. Check for its blue HP bar, and the turquoise purchase
    # confirmation on any shop slot, independently of the operator's name.
    b, _, r = image[329:342, :330].astype("int16").transpose(2, 0, 1)
    if ((b > 159) & (b-r > 93)).sum(1).max() >= 100:
        return False
    b, g, r = image[654:690, 244:1112:2].astype("int16").transpose(2, 0, 1)
    if ((b-r > 80) & (g-r > 86) & (g >= 140) & (b >= 140)).sum() >= 800:
        return False
    # Positive evidence for the teammate strip. Dragging an item can hide
    # this strip without showing the ordinary operator sell prompt.
    edges = 0
    for y in (160, 236, 312, 388):
        if any(((image[t:t+4, 20:85].min(2) > 120).sum(1) >= 29).any()
               for t in (y-1, y+62)):
            edges += 1
    return edges >= 2


def _label(frame, node, expected):
    rows = frame.rows(node)
    return len(rows) == 1 and rows[0].text.strip() == expected and .90 <= rows[0].score <= 1


def _clear(frame):
    """Require all five native misses on this image. Never modify the caller's pipeline."""
    from maa.pipeline import JOr, JRecognitionType
    profile, digest = _profile(frame.context, _ORDER_PROFILE)
    if digest != _ORDER_HASH:
        return all(frame.node(name).hit is False for name in _VETO)

    # On the known PC resource these three Ands use only fixed ROIs.
    # Test cancel, the leader marker and the settlement HUD before the
    # corresponding text. Keep each original box source when both match.
    local = frame.context.clone()
    options = {}
    for name in _ORDER:
        p = profile[name]["recognition"]["param"]
        options[name] = dict(all_of=p["all_of"][::-1], box_index=1)
        p.update(options[name])
    if not local.override_pipeline(options) or _profile(local, _ORDER_PROFILE)[0] != profile:
        return False
    detail = local.run_recognition_direct(JRecognitionType.Or, JOr(any_of=list(_VETO)), frame.image)
    if detail is None or detail.hit is not False or str(detail.algorithm) != "Or":
        return False
    children, raw = detail.best_result.sub_results, detail.raw_detail
    return (len(children) == len(raw) == len(_VETO)
            and all(child.hit is False and child.box is None and row["box"] is None
                    and child.name == row["name"] == name
                    and str(child.algorithm) == row["algorithm"] == profile[name]["recognition"]["type"]
                    and child.reco_id == row["reco_id"] > 0
                    for name, child, row in zip(_VETO, children, raw)))


def _conflict(context, image):
    # This callback is the final alternative after the native X surround
    # and title. Insufficient evidence must preserve the original obstruction.
    try:
        if _badge(image) and _uncovered(image):
            from harness.screen.native import Frame
            from desktop_spectator import is_spectator
            frame = Frame(context, image)
            if (not is_spectator(frame) and _label(frame, "Rest.Text", "休息一下")
                    and _label(frame, "Prep.ReadyText", "准备就绪")
                    and _clear(frame)):
                return None
    except Exception:
        # Maa treats an uncaught callback error as a miss, which would
        # permit access. Report a hit on any unexpected ABI or OCR error.
        pass
    return (1204, 35, 11, 11)


def install(resource):
    """Install once on a known PC joint worker resource, never on the probe."""
    try:
        profile, digest = _profile(resource, _PROFILE)
        if digest != _PC or GUARD in resource.node_list:
            return False
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
        return False
    from maa.custom_recognition import CustomRecognition

    class Conflict(CustomRecognition):
        def analyze(self, context, argv):
            return _conflict(context, argv.image)

    if not resource.register_custom_recognition(CHECK, Conflict()):
        return False
    branches = list(profile[OBSTRUCTION]["recognition"]["param"]["any_of"])
    branches[2] = GUARD
    dark = dict(recognition="ColorMatch", roi=[1163, 35, 13, 8], method=40,
                lower=[0, 0, 0], upper=[179, 255, 172], count=24)
    reject = dict(recognition="Or", any_of=[dark, TITLE, dict(recognition="Custom", custom_recognition=CHECK)])
    if not resource.override_pipeline({
            GUARD: dict(recognition="And", all_of=[CROSS, reject], box_index=0),
            OBSTRUCTION: dict(any_of=branches)}) or _profile(resource, TIMER_PROFILE)[1] != TIMER_HASH:
        raise RuntimeError("无法验证 PC 计时牌遮挡规则")
    return True
