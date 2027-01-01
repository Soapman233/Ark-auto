"""Read the joint rack after TouchUp, while the original intent is still pending."""

import time

ERROR = "装备操作已提交，未核实原格和余额，请手动核对装备与就绪状态，勿重复拖动"
ENTRIES = ("Equip.Board", "Equip.Hand", "Equip.Destroy")
INSPECT = "Desktop.RackInspect"


def badge(image, center):
    """Dark pixels inside the tier marker above an expanded rack position."""
    x, y = center
    patch = image[y-77:y-60, x-36:x-19]
    if patch.shape != (17, 17, 3):
        raise ValueError("rack badge geometry")
    return int((patch.sum(axis=2) < 3*84).sum())


def marker(image, center, pc):
    """Cross-check the tier's dark square and bright strokes, never a touch point."""
    if type(pc) is not bool:
        raise ValueError("unknown rack profile")
    x, y = (center[0]-29, 333) if pc else (center[0]-32, 324)
    patch = image[y-10:y+11, x-10:x+11]
    if patch.shape != (21, 21, 3):
        raise ValueError("rack marker geometry")
    dark = (patch.sum(axis=2) < 3*84).sum()
    strokes = (patch[5:16, 3:18].max(axis=2) > 123).any(axis=1).sum()
    return bool(dark >= 265 and strokes >= 9)


def conflict(image, center, pc):
    """A native bare scan lacks a pre-image, so only use strong counterevidence."""
    return (pc and badge(image, center) >= 210) or marker(image, center, pc)


def _integer(n):
    return type(n) is int and n >= 0


def _funds(old, new, gain, bounds):
    if not _integer(old) or not _integer(new):
        return False
    delta = new - old
    if gain is not None and (not _integer(gain) or delta != gain):
        return False
    if bounds is None:
        return delta == (gain or 0)
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
        return False
    low, high = bounds
    return _integer(low) and low <= delta and (high is None or _integer(high) and delta <= high)


def _empty(row):
    score = row.get("p_empty")
    return (row.get("occupied") is False and type(score) in (float, int)
            and .995 <= score <= 1 and not row.get("candidates") and not row.get("icon_id"))


def _cleared(old, new):
    return type(old) is int and type(new) is int and 145 <= old <= 289 and 0 <= new < 145 and old-new >= 32


def compare(before, after, slot, probe):
    """A vanished source and observed funds do not establish who received the item."""
    if (type(slot) is not int or not 0 <= slot < 5 or slot != probe.item_slot
            or any(len(s["rows"]) != 5 or any(type(r.get("slot")) is not int or r["slot"] != i
                                               for i, r in enumerate(s["rows"])) for s in (before, after))):
        return "slot"
    from desktop_rack_layout import _source
    if _source(before["rows"], slot, probe.item_name):
        return "identity"
    for snap in (before, after):
        if type(snap["hud"][0]) is not int or snap["hud"][0] != probe.expected_round:
            return "round"
    if not _empty(after["rows"][slot]):
        return "source"
    # Even a 0.9999 empty prediction missed a visible coin in compressed PC video.
    # A surviving marker or no measurable change cannot confirm removal.
    if (before.get("marker") is not True or after.get("marker") is not False
            or not _cleared(before["badge"], after["badge"])):
        return "badge"
    if not _funds(before["hud"][1], after["hud"][1], probe.expected_gain, probe.gain_range):
        return "funds"
    for i, (old, new) in enumerate(zip(before["rows"], after["rows"])):
        if i == slot:
            continue
        # Neighbours can be partly hidden by a hand operator. Reject positive
        # contradictions, but never infer a neighbour's tier from its icon.
        if ((_empty(old) and new.get("occupied") is True and new["confidence"] >= .8)
                or (_empty(new) and old.get("occupied") is True and old["confidence"] >= .8)
                or (old.get("occupied") and new.get("occupied")
                    and min(old["confidence"], new["confidence"]) >= .8
                    and old.get("icon_id") != new.get("icon_id"))):
            return "neighbour"
    return None


def observe(checked, frame):
    """Called by a separate DoNothing task. A recognition miss must never replay the drag."""
    from desktop_rack_layout import _reason
    if not checked.inspecting or checked.after is not None:
        raise RuntimeError("unexpected rack read")
    snapshot = {}
    checked.after = snapshot
    checked.problem = _reason(checked.live, checked.probe, False, frame, snapshot=snapshot, after=True)
    if not checked.problem:
        checked.problem = compare(checked.before, snapshot, checked.index, checked.probe)
    return (0, 0, 1, 1)


def _read(checked, run, tasker):
    checked.after = None
    checked.problem = "missing"
    checked.inspecting = True
    try:
        cfg = {INSPECT: dict(recognition="Custom", custom_recognition="ArkEquip",
                             custom_recognition_param="receipt", action="DoNothing",
                             pre_delay=0, post_delay=0, max_hit=1, timeout=1200, next=[])}
        outcome = run(tasker, INSPECT, cfg)
    finally:
        checked.inspecting = False
    if not outcome.finished(INSPECT) or checked.denied or checked.after is None:
        return "missing"
    return checked.problem


def _receipt(checked, attempt):
    before, after = checked.before, checked.after
    return dict(round=after["hud"][0], slot=checked.index, item=checked.probe.item_name,
                fundsBefore=before["hud"][1], fundsAfter=after["hud"][1],
                badgeBefore=before["badge"], badgeAfter=after["badge"],
                markerBefore=before["marker"], markerAfter=after["marker"],
                emptyScore=after["rows"][checked.index]["p_empty"], reads=attempt)


def finish(live):
    """Run before LiveEquip.Record can consume the item or attach it in Track."""
    if getattr(live, "req", {}).get("mode") != "joint":
        return
    e = live._equipment
    if e.execution.reward or e.replace is not None:
        return
    record = getattr(e, "desktop_rack_receipt", None)
    receipt = e.receipt
    if (not isinstance(record, dict) or record.get("round") != live.state.round or e.rnd != live.state.round
            or record.get("slot") != e.slot or receipt.get("itemSlot") != e.slot
            or record.get("item") != e.name or receipt.get("name") != e.name
            or receipt.get("before") != dict(round=e.rnd, funds=record["fundsBefore"])):
        raise RuntimeError(ERROR)
    del e.desktop_rack_receipt
    record.update(itemUid=e.item, targetUid=e.piece.uid)
    receipt["rackReceipt"] = record
    receipt["after"] = dict(round=e.rnd, funds=record["fundsAfter"])


def recorded(row):
    """Only credit an item use backed by the current command's rack evidence."""
    result = row["result"]
    proof = result.get("rackReceipt")
    if (not isinstance(proof, dict) or proof != row.get("rackReceipt")
            or any(type(v) is not type(row["rackReceipt"][k]) for k, v in proof.items())):
        return False
    cmd = row.get("command")
    if not isinstance(cmd, dict) or proof.get("itemUid") == proof.get("targetUid"):
        return False
    for key, ref in (("itemUid", "item"), ("targetUid", "target")):
        uid = proof.get(key)
        if (not _integer(uid) or uid == 0 or type(cmd.get(key)) is not int or cmd[key] != uid
                or type(result.get(ref)) is not int or result[ref] != uid):
            return False
    rnd, slot, score = proof.get("round"), proof.get("slot"), proof.get("emptyScore")
    old, new = proof.get("fundsBefore"), proof.get("fundsAfter")
    return (_integer(rnd) and rnd > 0 and _integer(row.get("round")) and rnd == row["round"]
            and _integer(slot) and slot < 5
            and type(result.get("itemSlot")) is int and result["itemSlot"] == slot
            and isinstance(proof.get("item"), str) and bool(proof["item"]) and result.get("name") == proof["item"]
            and _integer(proof.get("reads")) and proof["reads"] in (1, 2)
            and type(score) in (float, int) and .995 <= score <= 1
            and _cleared(proof.get("badgeBefore"), proof.get("badgeAfter"))
            and proof.get("markerBefore") is True and proof.get("markerAfter") is False
            and _integer(old) and _integer(new) and new >= old
            and all(result.get(field) == dict(round=rnd, funds=balance)
                    and all(type(value) is int for value in result[field].values())
                    for field, balance in (("before", old), ("after", new))))


def verify(session, run, tasker, entry, job):
    """Wait for one fresh image, with at most one passive reread after an animation."""
    if entry not in ENTRIES or not job.finished("Equip.Submitted"):
        return
    name, checked = session.desktop_rack_task
    live = checked.live
    probe = checked.probe
    e = getattr(live, "_equipment", None) if entry != "Equip.Destroy" else None
    problem = "binding"
    try:
        if (name != "ArkEquip" or session.desktop_rack_owner is not live or checked.denied
                or not checked.before or checked.index != probe.item_slot or checked.reading
                or session._recognizers[name].active is not checked):
            raise ValueError("unbound rack")
        if e is not None:
            if e.slot != checked.index or e.name != probe.item_name or e.rnd != probe.expected_round:
                raise ValueError("equipment changed")
            # A choice/replacement covers the rack. Its separate workflow must
            # close the dialog first and cannot claim a rack receipt here.
            if e.replace is not None or e.execution.reward:
                return
        problem = "deadline"
        for attempt in (1, 2):
            live.guard.check()
            if not checked.in_time(3 if attempt == 1 else 7):
                problem = "deadline"
                break
            if attempt == 2:
                time.sleep(.10)
                live.guard.check()
                if not checked.in_time(7):
                    problem = "deadline"
                    break
            problem = _read(checked, run, tasker)
            live.guard.check()
            if not checked.in_time(3):
                problem = "deadline"
                break
            if not problem:
                record = _receipt(checked, attempt)
                if e is not None:
                    e.desktop_rack_receipt = record
                if isinstance(getattr(live, "row", None), dict):
                    live.row["rackReceipt"] = record
                return
            if problem not in ("obstructed", "source", "badge", "funds", "shop", "hud", "unknown"):
                break
    except Exception as exc:
        checked.denied = "receipt-" + (problem or "unverified")
        live.guard.check()
        raise RuntimeError(ERROR) from exc
    checked.denied = "receipt-" + problem
    raise RuntimeError(ERROR + " [" + problem + "]")
