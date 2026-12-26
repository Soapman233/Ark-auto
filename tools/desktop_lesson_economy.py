"""Read-only round-two shop evidence. No controller or action dispatch.

A single highlighted prompt never proves a payment. Only compare a logged
action with two fresh observations on each side in the same capture stream.
"""
from hashlib import sha256
import re

import desktop_lesson_follow as follow
from desktop_guide import _panel, _training_badge
from desktop_training import TRAINING, marker
from desktop_tutorial import _outlined
from desktop_tutorial_board import _capacity

# Level II shifts the upgrade card by one full slot. The equipment slot
# always precedes the operators in the displayed order.
_CENTERS = {1: (528,690,852,1013), 2: (366,528,690,852,1013)}
_PROMPTS = {"refresh": (9, 7, 1), "upgrade": (4, 6, 4)}
_NAME = re.compile(r"[\u3400-\u9fff]{2,7}")


def _text(rows):
    if len(rows) == 1 and .95 <= rows[0].score <= 1:
        return "".join(rows[0].text.split())
    return ""


def _level(image, ocr):
    # The tutorial strongly dims the Roman numeral. OCR alone returned
    # confidence .45 on an archived I. Check the LEVEL/升级 pair as well
    # as the expected strokes relative to the adjacent background.
    found = []
    for level, x in ((1,387), (2,225)):
        if (not marker(ocr([x-48,558,98,31], True), "LEVEL", .95)
                or not marker(ocr([x-48,636,98,46], True), "升级", .95)):
            continue
        green = image[590:619, :, 1]
        mid = green[:, x-2:x+2].mean()
        left, right = green[:, x-15:x-8].mean(), green[:, x+8:x+15].mean()
        if (level == 1 and mid > max(left, right) + 32
                or level == 2 and min(left, right) > mid + 32):
            found.append(level)
    return found[0] if len(found) == 1 else None


def _slot(image, ocr, x, item):
    name = _text(ocr([x-46,662,133,42] if item else [x-48,671,115,27], True))
    prices = ocr([x-14,520,26,24], True)
    price = _text(prices)
    if _NAME.fullmatch(name) and price in ("1","2","3","4","5","6"):
        return dict(sold=False, name=name, price=int(price))
    if (not item and not name and not ocr([x-68,663,142,40], False)
            and all(0 <= r.score < .5 for r in prices)
            and image[545:659,x-57:x+57].std(2).mean() < 3
            # Keep both brackets in the text detector's crop with either
            # the desktop BILINEAR or Maa's native 1280 px downsampling.
            and marker(ocr([x-52,588,104,60], False), "[NOINFO]", .90)):
        return dict(sold=True, name=None, price=None)
    return None


def observe(image, ocr, *, observation=None):
    """Return a JSON-safe snapshot or None. Pass the same frame's cached reader."""
    if getattr(image,"shape",None) != (720,1280,3) or image.dtype != "uint8":
        return None
    obs = follow.observe(image, ocr) if observation is None else observation
    if (obs.get("kind") != "trainingHud" or obs.get("round") != 2
            or obs.get("frame") != sha256(image.tobytes()).hexdigest()
            or not _training_badge(image) or not _panel(image,45) or _panel(image,484)
            or not all(marker(ocr(roi,True),text,.95) for roi,text in (
                ([128,16,115,39],"入门协议"), ([140,16,94,35],"入门协议"), ([443,21,74,24],"回合2"),
                ([591,12,112,33],"休息一下"), ([791,20,43,28],"25"), ([1164,97,84,34],"准备就绪")))):
        return None
    phase = obs.get("phase")
    funds = _text(ocr([1185,512,42,35],True))
    remaining = _capacity(ocr)
    level = _level(image,ocr)
    if not re.fullmatch("[0-9]",funds) or remaining is None or not level:
        return None
    if phase is None:
        # An unresolved highlight or a confirmation dialog is not an after-image.
        if (_outlined(image,follow._REFRESH) or _outlined(image,follow._UPGRADE)
                or not marker(ocr([1130,440,128,37],True),"刷新",.95)):
            return None
        phase, cost = "shop", None
    elif (phase in _PROMPTS and level == 1 and
          (int(funds),remaining,obs.get("cost")) == _PROMPTS[phase] and
          int(funds) == obs.get("funds") and remaining == obs.get("remaining")):
        cost = obs["cost"]
    else:
        return None
    slots = [_slot(image,ocr,x,i==0) for i,x in enumerate(_CENTERS[level])]
    if not all(slots):
        return None
    return dict(kind="trainingHud", modeId=TRAINING, frame=obs["frame"], round=2, phase=phase,
                funds=int(funds), remaining=remaining, cost=cost, level=level, slots=slots)


def _valid(s):
    if (s["kind"] != "trainingHud" or s["modeId"] != TRAINING or s["round"] != 2
            or not re.fullmatch("[0-9a-f]{64}",s["frame"])
            or any(type(s[k]) is not int for k in ("round","funds","remaining","level","atMs","sequence"))
            or s["sequence"] < 0 or not 0 <= s["funds"] <= 9
            or not isinstance(s["slots"],list) or len(s["slots"]) != len(_CENTERS[s["level"]])):
        return False
    for i, card in enumerate(s["slots"]):
        if card["sold"] is True:
            if not i or card["price"] is not None or card["name"] is not None:
                return False
        elif (card["sold"] is not False or type(card["price"]) is not int
              or not 1 <= card["price"] <= 6 or not _NAME.fullmatch(card["name"])):
            return False
    return True


def verify(before, after, *, session, action_id, action, issued_ms, seen):
    """Check a contiguous sequence of four independently observed captures.

    Append session/actionId/sequence/atMs at capture time. Use one seen set
    per audit across actions. Refuse to count a prior action or reuse frames.
    Returns evidence of a visual transition only, never of who caused it.
    """
    try:
        if (not isinstance(seen,set) or action not in _PROMPTS or type(issued_ms) is not int
                or not all(isinstance(k,str) and k.strip() for k in (session,action_id))
                or len(before) != 2 or len(after) != 2):
            return None
        rows = [*before,*after]
        if not all(_valid(r) and r["session"]==session and r["actionId"]==action_id for r in rows):
            return None
        frames = [r["frame"] for r in rows]
        keys = {(session, "action", action_id), *((session,"frame",f) for f in frames)}
        if len(keys)!=5 or seen.intersection(keys):
            return None
        if any(b["sequence"]!=a["sequence"]+1 for a,b in zip(rows,rows[1:])):
            return None
        t0,t1,t2,t3 = (r["atMs"] for r in rows)
        if (t0 < 0 or not 200 <= t1-t0 <= 2000 or not t1 < issued_ms <= t1+1000
                or not issued_ms < t2 <= issued_ms+3000 or not 200 <= t3-t2 <= 2000):
            return None
        for a,b in (before,after):
            if any(a[k]!=b[k] for k in ("phase","funds","remaining","cost","level","slots")):
                return None
        a,b = before[0],after[0]
        if (a["phase"]!=action or type(a["cost"]) is not int or type(before[1]["cost"]) is not int
                or (a["funds"],a["remaining"],a["cost"])!=_PROMPTS[action] or a["level"]!=1
                or b["phase"]!="shop" or b["cost"] is not None or b["remaining"]!=a["remaining"]
                or b["funds"]!=a["funds"]-a["cost"] or b["level"]!=(1 if action=="refresh" else 2)):
            return None
        if action=="refresh" and (any(s["sold"] for s in a["slots"]+b["slots"])
                or not any(x["name"]!=y["name"] for x,y in zip(a["slots"],b["slots"]))):
            return None
        seen.update(keys)
        return dict(session=session, actionId=action_id, action=action, frames=frames,
                    spent=a["cost"], funds=b["funds"], level=b["level"], visualOnly=True)
    except (TypeError, KeyError, AttributeError, IndexError, ValueError):
        return None
