"""Offline evidence for a six-slot supply selection and its equipment rack handoff."""
from collections import Counter
from math import isfinite

from desktop_supply_clock import CONFIRM, PICK, valid_clock


_DRAFT, _HANDOFF = "supply draft", "supply handoff"
_STEPS = ["Desktop.SupplySubmit", PICK, CONFIRM, "Draft.Submitted"]
# act3autochess V3_1_1 special preparation rounds and their maximum seconds.
_LIMITS = {"mode_multi_funny": {3: 65, 9: 125}, "mode_multi_normal": {6: 100, 9: 125},
           "mode_multi_hard": {3: 65, 9: 125, 11: 125}, "mode_multi_abyss": {3: 65, 9: 125, 11: 125}}
_BREAKS = ("stop", "prep cutoff", "reconnect", "disconnect", "match resumed", "match reattached",
           "manual takeover", "operator observed roster", "interrupted action", "prep interrupted")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _obj(value):
    return value if isinstance(value, dict) else {}


def _marked(row):
    result = _obj(row.get("result"))
    steps = result.get("steps")
    if ("supplyTiming" in result or "supplyTiming" in row or row.get("decision") == _HANDOFF
            or {"priorRack", "observedRack"} <= result.keys()
            or isinstance(steps, list) and any(k in steps for k in _STEPS[:3])):
        return True
    # Older three-item selections and unrelated six-card tactic drafts
    # must not be interpreted as the new supply protocol.
    if row.get("decision") == _DRAFT or row.get("screen") == "equipmentSelection":
        match = _obj(_obj(row.get("state")).get("match"))
        cards = _obj(match.get("sp")).get("cards")
        return isinstance(cards, list) and len(cards) == 6
    return False


def _rack(items):
    if not isinstance(items, list) or len(items) != 5 or any(i is not None and not _text(i) for i in items):
        raise ValueError("Incomplete rack")
    return list(items)


def _first_prep_rack(rows, j, draft):
    """Only the adjacent pre-action snapshot can corroborate the handoff.

    Live.io_plan emits a state-less prep start. The first policy input
    includes the just-reconciled ledger, before even an equip is applied.
    Never compare across another event or require fields absent in old logs.
    """
    i = j + 1
    if i < len(rows) and rows[i].get("decision") == "prep start":
        if "command" in rows[i] or "commandId" in rows[i]:
            return True
        i += 1
    if i >= len(rows) or rows[i].get("decision") != "prep":
        return True
    state = _obj(rows[i].get("state"))
    own, match = _obj(state.get("self")), _obj(state.get("match"))
    if "temp" not in own:
        return True
    original, rnd = draft["state"], draft["round"]
    mode = original["config"]["modeId"]
    stage, band = original["match"]["stageId"], original["self"]["bandId"]
    items = own["temp"]
    return (type(rows[i].get("round")) is int and rows[i]["round"] == rnd
            and type(match.get("round", rnd)) is int and match.get("round", rnd) == rnd
            and rows[i].get("stageId", stage) == stage and match.get("stageId", stage) == stage
            and _obj(state.get("config")).get("modeId", mode) == mode and own.get("bandId", band) == band
            and isinstance(items, list)
            and all(p is None or p.get("kind", "item") == "item" for p in items)
            and _rack([p["id"] if p is not None else None for p in items]) == rows[j]["result"]["observedRack"])


def _pair(draft, handoff, mode, rnd):
    state, command, result = draft["state"], draft["command"], draft["result"]
    match, slot = state["match"], command["slot"]
    cards = match["sp"]["cards"]
    if (draft["decision"] != _DRAFT or draft["screen"] != "equipmentSelection"
            or not _text(draft["commandId"]) or not _text(match["stageId"])
            or type(match["round"]) is not int or match["round"] != rnd or match["spRound"] is not True
            or state["config"]["modeId"] != mode or not _text(state["self"]["bandId"])
            or match["sp"]["taken"] != {} or not isinstance(cards, list) or len(cards) != 6
            or type(slot) is not int or not 0 <= slot < 6 or command != {"name": "card", "slot": slot}
            or draft["action"] != f"card{slot}"
            or type(result["slot"]) is not int or result["slot"] != slot or result["submitted"] is not True
            or type(result["round"]) is not int or result["round"] != rnd
            or result["steps"] != _STEPS or result["cardId"] != cards[slot]["id"]
            or not valid_clock(result["supplyTiming"], mode, rnd, page=cards)):
        return False
    if any(c["kind"] != "item" or type(c["price"]) is not int or c["price"] != 0
           or type(c["tier"]) is not int or not 1 <= c["tier"] <= 6 or not _text(c["name"]) for c in cards):
        return False
    alpha = draft["alphaArk"]
    if (alpha["ok"] is not True or type(alpha["count"]) is not int or alpha["count"] != 6
            or type(alpha["action"]["idx"]) is not int or alpha["action"] != {"kind": "card", "idx": slot}):
        return False
    follow = handoff["result"]
    entry, read = follow["entrySeconds"], follow["readSeconds"]
    if (handoff["decision"] != _HANDOFF or handoff["screen"] != "preparation"
            or type(handoff["round"]) is not int or handoff["round"] != rnd
            or "commandId" in handoff or "command" in handoff or "supplyTiming" in follow
            or follow["sourceCommandId"] != draft["commandId"] or follow["modeId"] != mode
            or type(follow["slot"]) is not int or follow["slot"] != slot or follow["cardId"] != result["cardId"]
            or type(entry) is not int or type(read) is not int or not 0 < read <= entry <= _LIMITS[mode][rnd]):
        return False
    if "t" in draft or "t" in handoff:
        if (not all(type(r["t"]) in (int, float) and isfinite(r["t"]) for r in (draft, handoff))
                or handoff["t"] <= draft["t"]):
            return False
    # Match the live rack transaction. Only the rightmost empty cell can
    # change. Identical item counts cannot prove the old slots stayed put.
    before = _rack(follow["priorRack"])
    tracked = state["self"]["temp"]
    if (not isinstance(tracked, list) or None not in before
            or _rack([p["id"] if p is not None else None for p in tracked]) != before):
        return False
    before[4-before[::-1].index(None)] = result["cardId"]
    return _rack(follow["observedRack"]) == before


def supply_errors(rows, device, mode) -> set[str]:
    """Validate the log chain only. Native input and match timing are audited separately."""
    try:
        markers = [i for i, row in enumerate(rows) if _marked(row)]
        if not markers:
            return set()
        if device != "pc" or mode not in _LIMITS or len(markers) % 2:
            return {"supplyChain"}
        commands = Counter(row["commandId"] for row in rows if "commandId" in row)
        previous = 0
        for i, j in zip(markers[::2], markers[1::2]):
            draft, handoff = rows[i], rows[j]
            rnd = draft["round"]
            if (type(rnd) is not int or rnd not in _LIMITS[mode] or rnd <= previous
                    or commands[draft["commandId"]] != 1 or not _pair(draft, handoff, mode, rnd)):
                return {"supplyChain"}
            if any(row.get("round") == rnd and row.get("decision") in ("prep start", "prep", "starting battle")
                   for row in rows[:i]):
                return {"supplyChain"}
            for row in rows[i:j+1]:
                if (row.get("error") or row.get("decision") in _BREAKS
                        or row.get("screen") in ("disconnect", "leaveConfirm", "abandonConfirm")
                        or _obj(row.get("result")).get("screen") == "disconnect"
                        or "round" in row and (type(row["round"]) is not int or row["round"] != rnd)):
                    return {"supplyChain"}
            if any("commandId" in row or "command" in row or row.get("decision") in
                   ("prep start", "prep", "prep recovery", "starting battle", "match end", _DRAFT)
                   for row in rows[i+1:j]):
                return {"supplyChain"}
            # A standalone draft/handoff pair can be reviewed independently.
            # In a longer log the following preparation must be this one.
            prep = next((row for row in rows[j+1:] if row.get("decision") in ("prep start", "prep")), None)
            if prep is not None:
                stage = draft["state"]["match"]["stageId"]
                match = _obj(_obj(prep.get("state")).get("match"))
                if (type(prep["round"]) is not int or prep["round"] != rnd
                        or prep.get("stageId", stage) != stage or match.get("stageId", stage) != stage
                        or not _first_prep_rack(rows, j, draft)):
                    return {"supplyChain"}
            previous = rnd
        return set()
    except (KeyError, AttributeError, IndexError, TypeError, ValueError, OverflowError):
        return {"supplyChain"}
