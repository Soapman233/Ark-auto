"""Cross-round chronology for an already matched native Ready task."""

_BOUNDARIES = {"match start", "match attached", "match end", "match resumed",
               "match reattached", "disconnect", "reconnect", "manual takeover", "stop"}
_PREVIOUS = {"prep", "prep recovery", "waiting for battle result"}


def _time(value):
    return type(value) in (int, float) and 1_500_000_000 < value < 4_102_444_800


def ready_order_ok(records, rnd, start, starts, task):
    """A prior receipt or battle wait must precede this task's ReadyOnce.

    The caller has paired the task's native lifecycle in this session. A
    scan-clock shortcut need not have a prep start or a prior battle wait.
    """
    if (type(rnd) is not int or not 1 <= rnd <= 15
            or type(task) is not int or task <= 0 or type(start.get("round")) is not int
            or start["round"] != rnd
            or start.get("decision") != "starting battle"):
        return False
    if rnd == 1:
        return True
    previous = []
    found = False
    for row in records:
        kind = row.get("decision")
        if kind in _BOUNDARIES:
            if found:
                break
            previous.clear()
        elif row is start:
            found = True
        elif kind in _PREVIOUS and row.get("round") == rnd - 1:
            if found:
                return False
            previous.append(row)
    if not found or not previous:
        return found
    once = [at for entries in starts.values() for at, info in entries
            if info.get("name") == "Battle.ReadyOnce" and type(info.get("task_id")) is int
            and info["task_id"] == task]
    if (len(once) != 1 or not _time(once[0])
            or any(type(row["round"]) is not int or not _time(row.get("t")) for row in previous)):
        return False
    # The two logs use wall time. Keep their 50 ms allowance, avoiding an
    # extra millisecond from rounding each side of the boundary separately.
    return round((max(row["t"] for row in previous) - once[0]) * 1_000_000) <= 50_000
