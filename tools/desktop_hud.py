"""Read recovery evidence on one fresh, unhinted Maa frame.

The caller still obtains two independent frames. This module never performs an
input or retains an image. These ordinary-round paths may only keep the
current board and request ready, so neither needs to read bond layers.
"""

from copy import copy
from hashlib import sha256
from time import perf_counter


def _supported(live, *, unsent=False):
    state = live.state
    recovery = getattr(live, "_desktop_recovery", None)
    key = (state.game, state.round)
    if unsent:
        if (recovery != key or live.facts.get("holdingsApplied") is not True
                or set(state.dirty_areas) != {"board","hand"}):
            return False
    elif recovery == key or live.facts.get("holdingsApplied") is not False:
        return False
    return (live.clock is not None
            and live.facts.get("multi") is True and live.a.multi
            and "board" in state.dirty_areas and state.end_round is None
            and state.round not in (live.gd.boss_round, live.gd.hidden_round)
            and type(live.reader).__module__ == "harness.screen.read"
            and type(live.reader).__name__ == "Reader"
            and not {"read", "read_bonds"}.intersection(vars(live.reader))
            and getattr(live, "_grid_ticket", None) is None
            and getattr(live, "_supply_started", None) is None
            and getattr(getattr(live, "tasker", None), "screen_recognizers", None) is not None)


def _commander(frame, pc):
    from desktop_portrait import _pipeline, ENTRY, dim_bonus
    # Same order and template thresholds as Command.Identify. Do not select
    # the expected ID directly: an earlier conflicting match has priority.
    for node in _pipeline()[ENTRY]["next"]:
        if frame.hit(node):
            return node.removeprefix("Command.Hud.")
    if not pc and dim_bonus(frame.image):
        return "band_bonus"
    return None


def _in_time(live, snap, started, available, minimum):
    """Reject a stale HUD before card and board OCR, never approve an input."""
    rnd, seconds = snap.get("round"), snap.get("prepSeconds")
    if (snap.get("screen") != "preparation" or snap.get("canReady") is not True
            or type(rnd) is not int or rnd != live.state.round or type(seconds) is not int
            or not minimum < seconds <= live.gd.mode["rounds"][str(rnd)]["prepTime"]
            or (live.stop_event is not None and live.stop_event.is_set())):
        return False
    elapsed = perf_counter() - started
    return 0 <= elapsed < min(available, seconds) - minimum


def rank_frame(live, *, started, available, minimum):
    """None selects the original path *before* any screen read.

    Once a frame has been read, all evidence must come from that frame. A
    failed or ambiguous check must never trigger a later, independent retry.
    """
    if not _supported(live):
        return None
    return _capture(live, started, available, minimum, unsent=False)


def deployment_frame(live, *, started, available, minimum):
    # No fallback to hints or multiple independent reads of a changing screen.
    if not _supported(live, unsent=True):
        return {}, None, None
    return _capture(live, started, available, minimum, unsent=True)


def _capture(live, started, available, minimum, *, unsent):
    from harness.screen.read import integer
    from harness.screen.state import screen_snapshot
    from desktop_phase_watch import _bind_probe, _probe_obstruction, _witnesses

    original = live.reader
    reader = copy(original)
    reader.mode_id_hint = reader.stage_hint = None
    reader.read_bonds = lambda frame, scene, *, leader: None
    native = reader.read
    captures = []

    def read(frame):
        # Limit this path to the archived MuMu ultimate recovery layout.
        bind = (unsent and not live.guard.pc and live.state.mode_id == "mode_multi_abyss"
                and live.state.stage_id == "act3autochess_m12")
        binding = _bind_probe(frame, live.state.round, unsent=True) if bind else None
        snap = screen_snapshot(frame)
        witnesses = _witnesses(frame, binding, snap)
        if not unsent and live.clock is not None and snap.get("screen") == "preparation":
            from desktop_spectator import require_own
            require_own(frame)
        band = None
        if (snap.get("screen") == "preparation" and snap.get("round") == live.state.round
                and not frame.hit("Recovery.Notice")):
            if unsent:
                from desktop_recovery import _joint_mode
                if not frame.hit("Scene.BoardVisible") or _probe_obstruction(frame, binding, witnesses):
                    return {}
                try:
                    _joint_mode(frame, live.state.mode_id)
                except RuntimeError:
                    return {}
                own = live.observed["self"]
                if integer(frame.text("Screen.DeployCollapsed", min_score=.75)) != own["deployCap"] - own["deployCount"]:
                    return {}
                snap["frame"] = sha256(frame.image.tobytes()).hexdigest()
            snap["prepSeconds"] = integer(frame.text("Screen.PrepSeconds", min_score=.95))
            if _in_time(live, snap, started, available, minimum):
                band = _commander(frame, live.guard.pc)
        captures.append((snap, band))
        # An empty state is a terminal *rejection* inside this read. Returning
        # None would make ReadScreen report a failed shop update instead.
        if (not band or band != live.state.band_id or not _in_time(live, snap, started, available, minimum)):
            return {}
        return native(frame)

    # Use the normal Live read so the shop level and purchase/equipment
    # context are bound exactly as before. The session runs synchronously.
    reader.read = read
    original.preparation_frame = (None, None)
    live.reader = reader
    try:
        view = live.read_observation(entry="ReadScreen")
    finally:
        live.reader = original
        del reader.read
    if len(captures) != 1:
        return {}, None, None
    snap, band = captures[0]
    return snap, view, band
