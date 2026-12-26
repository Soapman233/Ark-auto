"""Overlap the M01 operator panel dwell with the successful frame's recognition.

The native Pick and ReadDetails actions still wait 350 ms each after their clicks.
Only one cloned inspection changes, with the same Pick, recognition and close target.
"""
from functools import wraps
from time import perf_counter, sleep

_PICK = "BoardRead.Pick"
_READ = "BoardRead.ReadDetails"
_INSPECT = "BoardRead.Inspect"
_STAGE = "act3autochess_m01"
_DWELL = .2


def _scope(live, *, registering=False):
    req = getattr(live, "req", None)
    if not isinstance(req, dict):
        return False
    waiting = registering and req.get("start") == "jointBriefing" and not req.get("modeId")
    return (req.get("device") == "adb" and req.get("token") == "127.0.0.1:16384"
            and req.get("mode") == "joint" and (waiting or req.get("modeId") == "mode_multi_funny")
            and live.a.multi and not live.guard.pc)


def _eligible(live, session, rec):
    state = live.state
    hud = rec.hud
    return (_scope(live) and session.pending_facing is None
            and state.mode_id == "mode_multi_funny" and state.stage_id == rec.stage == _STAGE
            and type(state.round) is int and 1 <= state.round < 14
            and rec.field == "normal" and rec.board and rec.board.get("stageId") == _STAGE
            and not rec.allow_missing and rec.tile is not None and rec.tile in rec.facings
            and rec.tile not in getattr(live, "_facing_issues", {})
            and rec.tile in rec.points and rec.tile not in rec.summons and rec.tile not in rec.uncertain_tiles
            and type(rec.deploy_cap) is int and 1 <= rec.deploy_cap <= 12
            and isinstance(hud, tuple) and len(hud) == 3 and all(type(v) is int for v in hud)
            and hud[0] == state.round and hud[1] >= 0 and 0 <= hud[2] < rec.deploy_cap)


def _native(context):
    """Reject changed task-local definitions, including recovery and empty-tile overrides."""
    try:
        if context.get_node_data("BoardRead.Empty")["enabled"] is not False:
            return False
        for name, kind, target, pre in ((_PICK, "pick", True, 0), (_READ, "read", [1030, 70, 1, 1], 200)):
            node = context.get_node_data(name)
            action, recognition = node["action"], node["recognition"]
            if (not node["enabled"] or node["inverse"] or node["repeat"] != 1
                    or node["pre_delay"] != pre or node["post_delay"] != 350
                    or action["type"] != "Click" or action["param"]["target"] != target
                    or action["param"]["target_offset"] != [0, 0, 0, 0]
                    or recognition["type"] != "Custom"
                    or recognition["param"]["custom_recognition"] != "ArkBoardRead"
                    or recognition["param"]["custom_recognition_param"] != kind):
                return False
        return not node["next"] and not node["on_error"]
    except (KeyError, TypeError, ValueError, RuntimeError):
        return False


class _TimedRecognition:
    """Use the current bound recognizer, including desktop evidence and funds hooks."""

    def __init__(self, original, guard):
        self.original, self.guard = original, guard
        self.overlap = 0.
        self.picked = False
        self.error = None

    def analyze(self, context, argv):
        if self.error is not None:
            return None
        try:
            return self._analyze(context, argv)
        except Exception as error:
            # Do not throw across a native callback or permit more hits after an error.
            self.error = error
            return None

    def _analyze(self, context, argv):
        started = perf_counter()
        result = self.original.analyze(context, argv)
        if result is None:
            return None
        if argv.node_name == _PICK:
            self.picked = True
        elif argv.node_name == _READ:
            detail = getattr(result, "detail", None)
            elapsed = perf_counter() - started
            # For tokens or unfamiliar results, keep the full original wait *after* recognition.
            if (self.picked and isinstance(detail, dict) and detail.get("kind", "chess") == "chess"
                    and detail.get("candidateIds")):
                self.overlap = min(_DWELL, elapsed)
            else:
                self.overlap = 0.
            if self.overlap < _DWELL:
                sleep(_DWELL - self.overlap)
        self.guard.check()
        return result


def _wrap(board_read, nested):
    original = board_read.run_task
    if getattr(original, "_desktop_read_timing", False):
        return

    @wraps(original)
    def run(tasker, entry, override=None):
        if entry != _INSPECT or override is not None or not isinstance(tasker, nested):
            return original(tasker, entry, override)
        session = tasker.screen_recognizers
        hook = getattr(session, "_desktop_read_timing", None)
        if hook is None:
            return original(tasker, entry, override)
        live, stats = hook
        slot = session._recognizers["ArkBoardRead"]
        rec = slot.active
        if (not stats["enabled"] or not isinstance(rec, board_read.BoardReadRecognition)
                or not _eligible(live, session, rec) or not _native(tasker.context)):
            stats["skipped"] += 1
            return original(tasker, entry, override)
        live.guard.check()
        try:
            isolated = nested(tasker.context.clone(), session)
        except (ValueError, RuntimeError):
            stats["enabled"] = False
            stats["skipped"] += 1
            return original(tasker, entry, override)
        # SessionRecognizers.bind holds the recognition lock until this synchronous job ends.
        timer = _TimedRecognition(rec, live.guard)
        slot.active = timer
        stats["attempts"] += 1
        success = False
        try:
            job = original(isolated, entry, {_READ: {"pre_delay": 0}})
            if timer.error is not None:
                raise timer.error
            live.guard.check()
            success = job.finished(_READ) and timer.picked
            if success:
                stats["completed"] += 1
                stats["overlapMs"] = round(stats["overlapMs"] + 1000 * timer.overlap, 2)
            return job
        finally:
            slot.active = rec
            if not success:
                # No replay of an uncertain gesture.
                stats["enabled"] = False

    run._desktop_read_timing = True
    board_read.run_task = run


def install(live):
    if not _scope(live, registering=True):
        return False
    from harness.screen import board_read
    from harness.screen.session import _NestedTasks
    session = live.tasker.screen_recognizers
    if getattr(session, "_desktop_read_timing", None) is None:
        stats = dict(enabled=True, attempts=0, completed=0, skipped=0, overlapMs=0.)
        _wrap(board_read, _NestedTasks)
        session._desktop_read_timing = live, stats
        live.report.doc["readTiming"] = stats
    return session._desktop_read_timing[1]["enabled"]
