"""Same-capture map checks for established PC ultimate co-op sessions.

Normal preparation can veto a visible conflict, never fill a missing map.
Reconnection needs fresh evidence before preparation can resume.
"""
from dataclasses import dataclass, replace
from math import isfinite
from time import perf_counter, time

import desktop_pc_stage as stage
import desktop_terrain as terrain

_CHANGED = "PC 联合模拟的地图与本局不符，已停止操作，请核对当前窗口和对局"
_UNSURE = "重连后的整备画面无法确认本局身份，请回到本人视角重新检测"
_PENDING = "重连后还未核对本人整备画面，请先手动核对当前对局"
_WAIT = {"battle", "readyWaiting", "disconnect", "settlement", "matchCompleted", "matchInterrupted"}


@dataclass(frozen=True, eq=False)
class Binding:
    state: object
    reader: object
    game: int
    expected: str
    band: str | None
    floor: int | None

    def advance(self, snapshot):
        """A returned HUD may be ahead of Live.state until Live.io_phase runs."""
        prior = self.state.round
        if type(prior) is not int or type(self.floor) is not int or not 1 <= self.floor <= 15:
            raise ValueError(_UNSURE)
        low = max(prior, self.floor)
        rnd = snapshot.get("round")
        if rnd is None and snapshot.get("screen") in _WAIT:
            rnd = low
        if (type(rnd) is not int or not 1 <= prior <= low <= rnd <= 15
                or str(rnd) not in self.reader.mode_records[stage.MODE]["rounds"]):
            raise ValueError("重连后回合倒退或无法核实，请重新检测本局")
        return self if rnd == self.floor else replace(self, floor=rnd)

    def verify(self, owner):
        s = self.state
        if (s is not owner.state or self.reader is not owner.reader or type(s.game) is not int
                or s.game != self.game or s.mode_id != stage.MODE or s.stage_id != self.expected
                or s.band_id != self.band or self.reader.stage_hint != self.expected
                or self.reader.mode_id_hint != stage.MODE or not stage._bound(self.reader)
                or owner.req.get("stageId") not in (None, self.expected)
                or owner.req.get("modeId") not in (None, stage.MODE)):
            raise ValueError("PC 联合模拟核图期间对局已变化，请重新检测")


def binding(owner):
    """Only bind after the live state and the PC reader have acquired the map."""
    req = getattr(owner, "req", None) or {}
    if req.get("mode") != "joint" or req.get("device") != "pc":
        return None
    pending = getattr(owner, "_desktop_pc_rejoin", None)
    if isinstance(pending, Binding):
        pending.verify(owner)
        return pending
    s = getattr(owner, "state", None)
    if (getattr(s, "mode_id", None) != stage.MODE or getattr(s, "stage_id", None) not in stage.MAPS
            or (getattr(owner, "facts", None) or {}).get("start") != "current"
            or getattr(owner, "_pc_attach_clock", None) is not None
            or getattr(owner, "_pc_probe_deadline", None) is not None):
        return None
    key = Binding(s, owner.reader, s.game, s.stage_id, s.band_id, s.round)
    key.verify(owner)
    return key


def _visible(frame, mode, expected, observed):
    """The original observe callback already ran stage_id on the same capture."""
    if observed is not None:
        if observed.get("stageId") is not None:
            return observed["stageId"], "snapshot"
    else:
        # stage_id may run an expensive OCR fallback. A native template hit
        # or an explicit miss for each marker costs much less on a normal read.
        from harness.screen.native import STAGE_MARKERS
        for _, name in STAGE_MARKERS:
            if getattr(frame.node(name), "hit", None) is True:
                return frame.stage_id(), "native"
        if not stage._misses(frame, STAGE_MARKERS):
            return None, "unconfirmed"
        opened = frame.node("Shop.Expanded").hit
        if type(opened) is not bool:
            return None, "unconfirmed"
        old = terrain.detect(frame.image, opened)
        if old and old != expected and frame.stage_id() == old:
            return old, "terrain"
        if not opened:
            return None, "unconfirmed"
    # Shape alone is never accepted. It only selects a possible contradiction
    # for full same-frame confirmation including the scene and raw mode.
    cue = stage.landmarks(frame.image, False, False)
    if cue and cue != expected and stage.supplement(frame, mode) == cue:
        return cue, "supplement"
    return None, "unconfirmed"


def _resume(frame, key, mode, snapshot):
    from desktop_pc_timer import _label
    from desktop_round_read import pc_joint
    from desktop_spectator import require_own
    from harness.screen.read import screen_integer

    rnd = snapshot.get("round")
    key.advance(snapshot)
    if (rnd is None or frame.scene() != "preparation" or not _label(frame, "Screen.Mode", "终极模拟")):
        raise ValueError(_UNSURE)
    require_own(frame)
    with pc_joint(enabled=True):
        if screen_integer(frame, "Round.Number", r"回合([0-9]+)") != rnd:
            raise ValueError(_UNSURE)
    found = frame.stage_id() or stage.supplement(frame, mode)
    if found is not None and found != key.expected:
        raise ValueError(_CHANGED)
    if not found or not key.band or stage.commander(frame) != key.band:
        raise ValueError(_UNSURE)


def check(owner, frame, phase, *, key=None, observed=None, resume=None):
    """May stop the read. Never write hints, extend time or authorize an action."""
    key = key or binding(owner)
    if key is None:
        return
    key.verify(owner)
    started = perf_counter()
    reason = "failed"
    try:
        mode = key.reader.mode_records[stage.MODE]
        if resume is not None:
            _resume(frame, key, mode, resume)
            reason = "rechecked"
        elif getattr(owner, "_desktop_pc_rejoin", None) is not None:
            raise ValueError(_PENDING)
        else:
            found, reason = _visible(frame, mode, key.expected, observed)
            if found and found != key.expected:
                reason = "conflict"
                raise ValueError(_CHANGED)
        key.verify(owner)
    finally:
        doc = getattr(getattr(owner, "report", None), "doc", None)
        if isinstance(doc, dict):
            stats = doc.setdefault("pcMapChecks", {}).setdefault(phase, {})
            stats[reason] = stats.get(reason, 0) + 1
            stats["maxMs"] = max(stats.get("maxMs", 0), round(1000*(perf_counter()-started), 2))


def observe(owner, key, flow, context, argv, nav, detail):
    """Only a real, unhinted Observe.Scene may supply a snapshot stage."""
    if key is None:
        return None
    key.verify(owner)
    screen = detail["snapshot"]["screen"]
    pending = getattr(owner, "_desktop_pc_rejoin", None) is key
    if screen == "preparation":
        raw = detail if nav.reader is None and nav.action == "observe" and "stageId" in detail else None
        check(owner, flow.Frame(context, argv.image), "observe", key=key, observed=raw,
              resume=detail["snapshot"] if pending else None)
        return detail["snapshot"] if pending else None
    if pending:
        if screen not in _WAIT:
            raise ValueError(_PENDING)
        owner._desktop_pc_rejoin = key.advance(detail["snapshot"])
    return None


def finish_rejoin(owner, key, snap, started):
    """Do not let an unread mid-round reconnect rearm the full round budget."""
    key.verify(owner)
    if getattr(owner, "_desktop_pc_rejoin", None) is not key:
        raise ValueError(_UNSURE)
    s = key.state
    key.advance(snap)
    rnd, seconds = snap.get("round"), snap.get("prepSeconds")
    limit = key.reader.mode_records[stage.MODE]["rounds"].get(str(rnd), {}).get("prepTime")
    if (snap.get("canReady") is not True or type(rnd) is not int or type(seconds) is not int
            or type(limit) is not int or not 5 < seconds <= limit <= 215):
        raise ValueError("重连后整备倒计时无法核实或余量不足，请手动就绪")
    now = perf_counter()
    ceiling = started + seconds
    if s.clock_round == rnd:
        old = s._deadline
        if old is None and s.prep_expires_at is not None:
            old = now + (s.prep_expires_at - time())
        if old is not None:
            if type(old) not in (int, float) or not isfinite(old):
                raise ValueError(_UNSURE)
            ceiling = min(old, ceiling)
    if not started <= now < ceiling - 5:
        raise ValueError("重连复核后整备时间不足，请手动就绪")
    # Live.io_snapshot will apply the same observed seconds at its earlier
    # capture timestamp. This check does not start or alter a clock.
    owner._desktop_pc_rejoin = None


def recover(flow, task, tasker, entry, override, owner, guard):
    """Keep the native terminal hit. A miss could dispatch another reconnect click."""
    key = binding(owner)
    if key is None:
        return task(tasker, entry, override)
    session = tasker.screen_recognizers
    binding_slot = session._recognizers["ArkNavigation"]
    nav = binding_slot.active
    if nav.action != "recover-match" or nav.reader is not None:
        raise ValueError(_UNSURE)
    analyze = nav.analyze
    returned = None
    error = None

    def checked(context, argv):
        nonlocal returned, error
        result = analyze(context, argv)
        if result:
            try:
                if (returned is not None or binding_slot.active is not nav
                        or session.desktop_wait_owner is not owner):
                    raise ValueError(_UNSURE)
                snap = result.detail["snapshot"]
                seen = snap["screen"]
                if seen == "preparation":
                    check(owner, flow.Frame(context, argv.image), "reconnect", key=key, resume=snap)
                elif seen not in _WAIT:
                    raise ValueError(_PENDING)
                returned = key.advance(snap)
            except Exception as exc:
                error = exc
        return result

    guard()
    nav.analyze = checked
    try:
        job = task(tasker, entry, override)
    finally:
        nav.analyze = analyze
    guard()
    if error is not None:
        raise ValueError(str(error)) from error
    if job.finished("Recovery.Returned"):
        if returned is None or session.desktop_wait_owner is not owner or binding_slot.active is not nav:
            raise ValueError(_UNSURE)
        key.verify(owner)
        # Recovery.Returned does not read the preparation clock. Even if it
        # saw the board, keep the check armed until the next real snapshot.
        owner._desktop_pc_rejoin = returned
    return job
