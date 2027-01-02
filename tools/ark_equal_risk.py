"""Read-only R10 risk check for two paid, non-merging operator offers.

scenario() creates fictional screen reads, free slots and clock values for
offline sensitivity tests. They are not observations from training or play.
The proposal must already be bound by ark_equal_offer to the current step.
Its fingerprint identifies the observation, not a screenshot or a receipt.
No device access, model prediction, purchase or authorization occurs here.
"""
from math import isfinite
from pathlib import Path
from re import fullmatch
import sys

if __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from ark_own_board import _COURT, _LAST, _OPERATOR
from desktop_clock import PrepClock
from desktop_joint import scan_window
from desktop_ready import HUD_DRIFT_MS


MODE = "mode_multi_abyss"
ROUND = 10
SCORES = ("seat", "round", "timer", "funds", "room", "level", "ready",
          "original", "originalPrice", "changed", "changedPrice")
_CARD = ("index", "slot", "code", "baseId", "name", "tier", "price")
_FLAGS = dict(offline=True, deviceInputs=0, verifiedLive=False, deployed=False)


def scenario(q, *, device="pc"):
    """Return fresh, explicitly synthetic evidence. All times are milliseconds."""
    frame = "synthetic-r10"

    def slot(card):
        return dict({k: card[k] for k in _CARD}, frameId=frame, screenSlot=card["slot"],
                    slotMap=dict.fromkeys(("policy", "engine", "screen"), card["slot"]),
                    kind="chess", candidateIds=[card["baseId"]], sold=False, merge=False)

    return dict(synthetic=True, device=device, modeId=MODE, seat=0, round=ROUND,
                step=q["step"], fingerprint=q["fingerprint"], frameId=frame,
                own=True, same=True, confirmed=True, canReady=True, deployed=1, screen="preparation",
                stopped=False, blocked=False, conflict=False, reward=False, pending=False, dirtyAreas=[],
                priorSale=False, unresolvedSale=False, saleRequired=False, overflow=False,
                gold=q["gold"], level=q["level"], room=q["room"], freeSlots=list(range(q["room"])),
                original=slot(q["original"]), changed=slot(q["changed"]),
                scores=dict.fromkeys(SCORES, .99), initialMs=91000, elapsedMs=1000,
                hudMs=90000, ageMs=100, learnedBuyMs=0, learnedScanMs=0)


def _int(n, lo=0, hi=2**31-1):
    return type(n) is int and lo <= n <= hi


def _number(x):
    return type(x) in (int, float) and isfinite(x)


def _need(test, why):
    if not test:
        raise ValueError(why)


def _budget(view):
    # A single optional buy, followed by a mandatory complete reread and
    # one Ready. Same floors as desktop_rescan_budget.full_window. Higher
    # session costs here are incremental durations excluding Ready.
    device = view["device"]
    _need(device in ("pc", "adb"), "device")
    clock = PrepClock()
    ready = clock.layout_reserve(0, boss=False)
    base = scan_window(True, ROUND, device == "pc", MODE, ())["baseSec"]
    full = max(base + ready, 30 + ready, clock.recovery_reserve(boss=False))
    buy = clock._reserve_for("buy", boss=False)
    _need(_int(view["learnedBuyMs"]) and _int(view["learnedScanMs"]), "budget")
    ready_ms = round(ready * 1000)
    buy_ms = max(round((buy-ready)*1000), view["learnedBuyMs"])
    scan_ms = max(round((full-ready)*1000), view["learnedScanMs"])
    return dict(readyMs=ready_ms, buyMs=buy_ms, scanMs=scan_ms, requiredMs=ready_ms+buy_ms+scan_ms)


def _remaining(v):
    start, elapsed, hud, age = (v[k] for k in ("initialMs", "elapsedMs", "hudMs", "ageMs"))
    _need(_int(start, 1, 215000) and _int(elapsed, 0, start-1) and _int(hud, 1, 215000)
          and hud % 1000 == 0 and _int(age, 0, 999) and hud <= start
          and abs(start-elapsed-hud) <= HUD_DRIFT_MS, "clock")
    # Elapsed ends at the new capture. Charge its age once after taking the
    # earlier deadline. A slow decision cannot be refunded by a HUD repaint.
    return max(0, min(start-elapsed, hud)-age)


def _identity(q, v):
    _need(type(v["synthetic"]) is bool and v["modeId"] == MODE and _int(v["seat"], 0, 0)
          and v["screen"] == "preparation" and v["own"] is True and v["same"] is True
          and v["confirmed"] is True
          and _int(v["round"], ROUND, ROUND) and _int(q["round"], ROUND, ROUND)
          and _int(q["step"]) and _int(v["step"]) and q["step"] == v["step"]
          and type(v["frameId"]) is str and v["frameId"].strip()
          and type(q["fingerprint"]) is str and fullmatch("[a-f0-9]{64}", q["fingerprint"])
          and v["fingerprint"] == q["fingerprint"], "scope")
    _need(v["stopped"] is False, "stop")
    _need(v["blocked"] is False and v["conflict"] is False, "conflict")
    _need(v["pending"] is False and v["reward"] is False and v["dirtyAreas"] == [], "pending")
    _need(v["canReady"] is True and _int(v["deployed"], 1, 12), "ready")
    _need(all(v[k] is False for k in ("saleRequired", "unresolvedSale", "priorSale")), "sale")
    free = v["freeSlots"]
    _need(v["overflow"] is False and _int(q["room"], 1, 10) and _int(v["room"], 1, 10)
          and type(free) is list and len(free) == v["room"] == q["room"]
          and all(_int(i, 0, 9) for i in free) and len(set(free)) == len(free), "room")
    _need(_int(q["level"], 1, 6) and _int(v["level"], 1, 6) and q["level"] == v["level"]
          and _int(q["life"], 1), "state")
    _need(_int(q["gold"], 1) and _int(v["gold"], 1) and q["gold"] == v["gold"]
          and _int(q["price"], 1, 5) and q["price"] <= v["gold"], "funds")


def _offers(q, v):
    _need(_int(q["count"], 2, 65535), "proposal")
    for side, chosen in (("original", "expected"), ("changed", "alternative")):
        c, seen = q[side], v[side]
        _need(type(c) is dict and type(seen) is dict and _int(c["index"], 0, q["count"]-1)
              and _int(q[chosen]) and q[chosen] == c["index"] and _int(c["slot"], 0, 7)
              and _int(c["code"], 1, 65535) and _number(c["score"]), "proposal")
        card = _OPERATOR.fullmatch(c["baseId"]) if type(c["baseId"]) is str else None
        _need(card and card[3] == "a" and card[2].isdigit() and _int(c["tier"], 1, 6)
              and int(card[1]) == c["tier"] and 1 <= int(card[2]) <= _LAST[c["tier"]]
              and type(c["name"]) is str and c["name"].strip()
              and c["core"] is (f"{card[1]}_{card[2]}" in _COURT), "identity")
        _need(_int(c["price"], 1, 5) and _int(seen["price"], 1, 5)
              and q["price"] == c["price"] == seen["price"], "price")
        _need(seen["frameId"] == v["frameId"] and seen["kind"] == "chess"
              and seen["sold"] is False and _int(seen["screenSlot"], 0, 7)
              and seen["candidateIds"] == [c["baseId"]]
              and all(type(seen[k]) is type(c[k]) and seen[k] == c[k] for k in _CARD), "offer")
        mapping = seen["slotMap"]
        _need(type(mapping) is dict and all(_int(i, 0, 7) for i in mapping.values())
              and mapping == dict(policy=c["slot"], engine=c["slot"], screen=seen["screenSlot"]), "slot")
        _need(seen["merge"] is False, "merge")
    _need(q["original"]["core"] is False, "core")
    _need(all(q["original"][k] != q["changed"][k] for k in ("baseId", "index", "slot", "code", "name"))
          and v["original"]["screenSlot"] != v["changed"]["screenSlot"], "duplicate")


def assess(q, view):
    """Check pre-choice evidence only. Eligible means suitable to compare offline.

    Unknown evidence always rejects. Cost is a dimensionless risk penalty in
    the style of ark_move_policy.rank, independent of model logits and results.
    """
    report = dict(_FLAGS, status="rejected", reason="missing", cost=1., remainingMs=0, requiredMs=0)
    try:
        _need(type(q) is dict and type(view) is dict, "missing")
        report.update(_budget(view))
        remaining = report["remainingMs"] = _remaining(view)
        _identity(q, view)
        report["synthetic"] = view["synthetic"]
        _offers(q, view)
        scores = view["scores"]
        _need(type(scores) is dict and set(scores) == set(SCORES)
              and all(_number(s) and .95 <= s <= 1 for s in scores.values()), "score")
        required, ready = report["requiredMs"], report["readyMs"]
        _need(remaining > required, "deadline")
        cost = .4 * (1 - min(scores.values())) + .05 * (required-ready) / (remaining-ready)
        report.update(status="eligible", cost=cost, reason="ok")
    except ValueError as exc:
        report["reason"] = str(exc)
    except (KeyError, TypeError, OverflowError, IndexError):
        pass
    return report
