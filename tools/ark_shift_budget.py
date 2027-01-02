"""Read-only timing audit for one R15 board shift after a confirmed layout.

All timestamps share a monotonic millisecond clock. elapsedMs ends at beforeMs,
ageMs runs from that capture to press.startMs. The visual verifier must supply
observed from the same motion. An offline timing check cannot authenticate the
pixels, establish completeness of an input log or authorize a live action.
"""
from re import fullmatch

if __package__:
    from . import desktop_ready as ready_limits
    from .ark_own_board import _LAST, _OPERATOR
    from .desktop_clock import PrepClock
    from .desktop_facing import pc_blind_tiles
else:
    import desktop_ready as ready_limits
    from ark_own_board import _LAST, _OPERATOR
    from desktop_clock import PrepClock
    from desktop_facing import pc_blind_tiles


# Batch 142 historical completed gestures inside ordinary layouts only.
# Neither the quantile nor the maximum is an end-to-end latency bound.
_HISTORY = {"pc": (24, 3992, 4297), "adb": (8, 2128, 2128)}
# Prospective allowance for a new read, not a measured scan duration.
_READBACK_MS = 1000
_SCOPE = "session game taskId commandId device modeId stageId deployField seat round"
_WINDOW = ("scope initialMs elapsedMs ageMs hudSec score confirmed legal own "
           "unresolvedSale saleRequired recovered issues")
_EVENT = "event startMs atMs ok"
_OBSERVED = ("status scope uid id source target facing round commandId beforeMs captureMs "
             "lastGestureMs observedMs hudSec minScore offline verifiedLive deviceInputs")
_RECEIPT = ("scope op uid id fromRow fromCol row col facing physicalFacing submitted "
            "facingSwipes resumed")
_FLAGS = dict(offline=True, verifiedLive=False, deviceInputs=0, reviewCandidate=False,
              samePolicyVerified=False, releaseAllowed=False)


def _require(ok, why):
    if not ok:
        raise ValueError(why)


def _fields(obj, spec):
    _require(type(obj) is dict and set(obj)==set(spec.split()), "fields")


def _integer(value, low=1, high=None):
    return type(value) is int and low<=value and (high is None or value<=high)


def _score(value):
    return type(value) in (int,float) and .95<=value<=1


def budget(device, *, clock=None):
    """Quote a minimum at press time, retaining the existing boss ready floor.

    The historical gesture and learned first-step allowance cover overlapping
    work. Take their maximum, then reserve a fresh visual verification.
    """
    _require(type(device) is str and device in _HISTORY, "device")
    clock = PrepClock() if clock is None else clock
    floor, one = (clock.layout_reserve(n,boss=True) for n in (0,1))
    _require(all(type(v) in (float,int) and 0<v<=215 for v in (floor,one))
             and floor>=26 and one>=floor+4, "clock")
    count,p95,maximum = _HISTORY[device]
    ready_ms,one_ms = round(1000*floor),round(1000*one)
    gesture = max(maximum,one_ms-ready_ms)
    return dict(historyCount=count, observedP95Ms=p95, observedMaxMs=maximum,
                readyReserveMs=ready_ms, clockReserveMs=one_ms, gestureReserveMs=gesture,
                readbackReserveMs=_READBACK_MS, requiredMs=ready_ms+gesture+_READBACK_MS)


def _scope(scope):
    _fields(scope,_SCOPE)
    _require(type(scope["session"]) is str and scope["session"].strip()
             and _integer(scope["game"],0) and _integer(scope["taskId"])
             and type(scope["commandId"]) is str and fullmatch("[a-f0-9]{32}",scope["commandId"])
             and scope["device"] in _HISTORY and scope["modeId"]=="mode_multi_abyss"
             and fullmatch("act3autochess_m(0[1-69]|1[0-2])",scope["stageId"])
             and scope["deployField"] in ("bossLeft","bossRight")
             and _integer(scope["round"],15,15) and _integer(scope["seat"],0,0), "scope")
    return scope


def _timeline(events, after, extras):
    _require(type(events) is list and events, "missing events")
    for event in events:
        name = event["event"]
        _require(name in extras, "unexpected event")
        _fields(event,_EVENT+" "+extras[name])
        start,end = event["startMs"],event["atMs"]
        _require(event["ok"] is True and _integer(start) and _integer(end)
                 and after<=start<end, "event order")
        after = end
    return [e["event"] for e in events]


def _delivery(scope, motion, seen):
    _fields(motion,"scope events receipt")
    receipt = motion["receipt"]
    _fields(receipt,_RECEIPT)
    _fields(seen,_OBSERVED)
    _require(all(_scope(v["scope"])==scope for v in (motion,receipt,seen)), "task mismatch")
    _require(seen["status"]=="observed" and seen["offline"] is True
             and seen["verifiedLive"] is False and _integer(seen["deviceInputs"],0,0)
             and _integer(seen["round"],15,15) and seen["commandId"]==scope["commandId"]
             and _score(seen["minScore"]), "unverified landing")
    card = _OPERATOR.fullmatch(seen["id"])
    _require(_integer(seen["uid"]) and _integer(receipt["uid"]) and seen["uid"]==receipt["uid"]
             and seen["id"]==receipt["id"] and card and card[2].isdigit()
             and 1<=int(card[2])<=_LAST[int(card[1])]
             and seen["facing"]==receipt["facing"] and seen["facing"] in ("UP","DOWN","LEFT","RIGHT")
             and receipt["op"]=="move" and receipt["submitted"] is True
             and _integer(receipt["facingSwipes"],1,1), "operator mismatch")
    source,target = seen["source"],seen["target"]
    for tile,keys in ((source,("fromRow","fromCol")),(target,("row","col"))):
        _require(type(tile) is list and len(tile)==2 and _integer(tile[0],9,12)
                 and _integer(tile[1],2,10) and all(_integer(receipt[k]) for k in keys)
                 and tile==[receipt[k] for k in keys], "tile mismatch")
    _require(source!=target, "stationary")
    physical = seen["facing"]
    if scope["deployField"]=="bossRight":
        physical = {"RIGHT":"LEFT","LEFT":"RIGHT"}.get(physical,physical)
    _require(receipt["physicalFacing"]==physical, "direction")
    if scope["device"]=="pc":
        state = dict(config=dict(modeId=scope["modeId"]),match=dict(round=15,stageId=scope["stageId"]),
                     self=dict(deployField=scope["deployField"]))
        blind = pc_blind_tiles(state)
        _require(tuple(source) not in blind and tuple(target) not in blind, "blind")
    times = [seen[k] for k in ("beforeMs","lastGestureMs","captureMs","observedMs")]
    _require(all(map(_integer,times)), "landing clock")
    before,last,capture,observed = times
    events = motion["events"]
    _require(4<=len(events)<=64, "gesture count")
    names = _timeline(events,before,dict.fromkeys(("press","drag","release","facing","resumeFacing"),""))
    resumed = names[-1]=="resumeFacing"
    if resumed:
        names.pop()
    _require(len(names)>=4 and names[0]=="press" and all(n=="drag" for n in names[1:-2])
             and names[-2:]==["release","facing"] and receipt["resumed"] is resumed, "gesture")
    _require(events[-1]["atMs"]==last and last<capture<=observed
             and observed-capture<_READBACK_MS, "landing order")
    return events[0]["startMs"],last


def _ready(scope, ready, seen, deadline):
    _fields(ready,"scope events")
    _require(_scope(ready["scope"])==scope,"ready task")
    events = ready["events"]
    _require(len(events) in (4,5) and all(_integer(ev["taskId"]) and ev["taskId"]==scope["taskId"]
                                     for ev in events), "ready task")
    names = _timeline(events,seen["observedMs"],dict(readyRead="taskId round own score hudSec canReady",
                      clickReady="taskId",confirmReady="taskId score",readyReceipt="taskId round own score signal"))
    confirm = len(events)==5
    _require(names==["readyRead","readyRead","clickReady"]+
             (["confirmReady"] if confirm else [])+["readyReceipt"], "ready sequence")
    first,second,click = events[:3]
    proof = events[-1]
    for event in (first,second,proof):
        _require(_integer(event["round"],15,15) and event["own"] is True
                 and _score(event["score"]), "ready frame")
    seconds = [first["hudSec"],second["hudSec"]]
    gap = second["startMs"]-first["startMs"]
    # Two heads-up display readings may agree after a long pause. Do not
    # count a stale first read as fresh corroboration of the second.
    _require(gap<_READBACK_MS and ready_limits.consistent_hud(seconds,gap)
             and ready_limits.consistent_hud([seen["hudSec"],seconds[0]],first["startMs"]-seen["captureMs"])
             and first["startMs"]-seen["captureMs"]<_READBACK_MS, "ready HUD")
    for event in (first,second):
        deadline = min(deadline,event["startMs"]+1000*event["hudSec"])
        _require(event["canReady"] is True and deadline-event["atMs"]>3000
                 and event["atMs"]-event["startMs"]<1000, "expired ready read")
    _require(click["atMs"]-second["startMs"]<=ready_limits.CLICK_TIMEOUT_MS
             and deadline-click["atMs"]>3000, "late ready click")
    last_input = click
    if confirm:
        prompt = events[3]
        _require(_score(prompt["score"]) and deadline-prompt["atMs"]>3000
                 and prompt["atMs"]-click["startMs"]<=1000*ready_limits.PROMPT_MAX_SEC, "late prompt")
        last_input = prompt
    # Only explicit, numbered-round receipts. No inference from a transition
    # or from an unnumbered boss timer in this independent audit.
    _require(proof["signal"] in ready_limits.SIGNALS and proof["startMs"]>last_input["atMs"]
             and proof["atMs"]-last_input["startMs"]<ready_limits.TERMINAL_TIMEOUT_MS
             and proof["atMs"]<deadline, "unconfirmed ready")
    return dict(deadlineMs=deadline,readyClickMs=click["atMs"],confirmedPrompt=confirm,
                readyReceiptMs=proof["atMs"],marginMs=deadline-proof["atMs"])


def _check(window, motion, seen, ready, clock):
    _fields(window,_WINDOW)
    scope = _scope(window["scope"])
    _require(window["issues"]==[] and window["recovered"] is False
             and window["unresolvedSale"] is False and window["saleRequired"] is False
             and all(window[k] is True for k in ("confirmed","legal","own")), "unsafe window")
    reserve = budget(scope["device"],clock=clock)
    press,last = _delivery(scope,motion,seen)
    initial,elapsed,age = window["initialMs"],window["elapsedMs"],window["ageMs"]
    before = seen["beforeMs"]
    _require(_integer(initial,1,215000) and _integer(elapsed,1,initial)
             and _integer(age,1,999) and age==press-before and _score(window["score"])
             and ready_limits.consistent_hud([window["hudSec"],seen["hudSec"]],
                                              seen["captureMs"]-before), "clock")
    deadline = before+min(initial-elapsed,1000*window["hudSec"])
    remaining = deadline-press
    _require(remaining>reserve["requiredMs"], "insufficient shift budget")
    deadline = min(deadline,seen["captureMs"]+1000*seen["hudSec"])
    _require(deadline-seen["observedMs"]>reserve["readyReserveMs"], "late landing")
    result = _ready(scope,ready,seen,deadline)
    return dict(scope=dict(scope),remainingMs=remaining,gestureMs=last-press,lastGestureMs=last,
                readbackMs=seen["observedMs"]-last,observedMs=seen["observedMs"],**reserve,**result)


def review(window, motion, observed, ready, *, clock=None):
    """Review a complete trace. A bounded trace is never live approval.

    window contains the exact task scope, original and fresh HUD clocks,
    a verified original layout, legal move and an empty anomaly list covering
    the entire interval. motion and observed come from the visual audit.
    ready carries the same scope and ordered events with two fresh reads,
    one click, optional prompt confirmation and a numbered terminal frame.
    The original clock and every later trusted reading can only shorten the
    deadline. The independent audit allows less than a second between reads.
    """
    try:
        return dict(status="bounded",**_FLAGS,**_check(window,motion,observed,ready,clock))
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError) as exc:
        return dict(status="rejected",reason=str(exc) if isinstance(exc,ValueError) else "malformed",**_FLAGS)
