"""One native 7/8 deployment candidate after a verified paid-shop rescan."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from math import isfinite
from time import perf_counter
from types import SimpleNamespace


_window = ContextVar("shop_recovery_candidate", default=None)


def _stamp(live):
    from desktop_shop_recovery import _shop_turn
    state = live.state
    track = live.track.to_screen(include_overflow=True)["self"]
    return deepcopy((_shop_turn(state), state.actions, state.freezes, state.move_history,
                     live._unconfirmed_card, getattr(live, "_shop_copies", {}),
                     getattr(live, "_desktop_ready_epoch", 0), live.observed, track, live.prep_deadline()))


def arm(live, view):
    """Called only by the completed, full, same-round shop reconciliation."""
    state = live.state
    prior = getattr(live, "_unconfirmed_card", None)
    if (not prior or prior[:3] != (state.game, state.round, state.shop_level)
            or (state.game, state.round, "shop_confirmation") not in getattr(live, "_recovery_attempts", ())
            or view is not live.observed or view["self"].get("deployCount") != 7
            or view["self"].get("deployCap") != 8 or live.req.get("mode") != "joint"):
        return
    live._shop_field_scan = SimpleNamespace(live=live, track=live.track, observed=view,
                                            stamp=_stamp(live), started=perf_counter())


@contextmanager
def decision(live):
    ticket, live._shop_field_scan = live._shop_field_scan, None
    token = _window.set(ticket)
    try:
        yield
    finally:
        _window.reset(token)


def _fresh(ticket, view):
    from desktop_shop_recovery import _context, _offers, _same_shop
    from desktop_recovery import ready_context
    from desktop_resolution import JointClock, ensure_clear
    live = ticket.live
    state = live.state
    live.guard.check()
    ensure_clear(live)
    own = view["self"]
    track = live.track.to_screen(include_overflow=True)["self"]
    return (0 <= perf_counter() - ticket.started < 5 and ticket.track is live.track
            and ticket.observed is live.observed and ticket.stamp == _stamp(live)
            and live.model_state == view and live._shop_open and live._shop_rescan is None
            and (live.stop_event is None or not live.stop_event.is_set()) and _context(live, False)
            and isinstance(live.clock, JointClock) and not getattr(live, "facing_pending", False)
            and not getattr(live, "core_conflicts", None) and not state.dirty_areas and state.end_round is None
            and live.facts.get("holdingsApplied") is True and not state.layout_step and not state.layout_before
            and live.backend.turn == (state.game, state.round) and state.round == state.clock_round
            and state.round not in (live.gd.boss_round, live.gd.hidden_round)
            and live.facts.get("multi") is True and _same_shop(state, view, state.shop_level)
            and _same_shop(state, live.observed, state.shop_level) and _offers(view) == _offers(live.observed)
            and ready_context(live, view) == ready_context(live, live.observed)
            and own.get("deployField") == "normal" and own.get("canReady") is True
            and own.get("deployCount") == 7 and own.get("deployCap") == 8 and live.track.deployed_chess_count() == 7
            and len(own["hand"]) == 10 and all(own[k] == track[k] for k in ("board", "hand", "temp"))
            and not state.move_history and live.squad10 is None and live.reverse is None)


def prepare(sc, view, options):
    from desktop_shop_recovery import _quote, repeats_paid
    ticket = _window.get()
    if ticket is None:
        return
    _window.set(None)
    live = ticket.live
    if live.sc is not sc or not _fresh(ticket, view):
        return
    backend = live.backend
    if (options.get("stats") != dict(backend.counts, steps=live.state.actions)
            or options.get("fielded") != sorted(backend.fielded)
            or options.get("benched") != sorted(backend.benched)
            or options.get("frozen") is not bool(live.state.freezes)):
        return
    slots = tuple(i for i in range(len(view["self"]["shop"]["slots"]))
                  if _quote(view, i) and repeats_paid(live, view, i))
    if slots:
        return SimpleNamespace(ticket=ticket, slots=slots, seq=sc.seq+1, sc=sc, view=deepcopy(view),
                               benched=set(backend.benched), fielded=set(backend.fielded))


def _source(live, own, uid, dest):
    """Rebuild the normal calibrated tiles independently of the node answer."""
    from harness.planning.layout import calibrated_layout_tiles, layout_tiles, permits, piece_features
    stage = live.state.stage_id
    board = live.board_calibration(stage)
    loc = live.track._loc_by_uid(uid)
    if (not loc or loc["area"] != "hand" or loc["piece"].kind != "chess"
            or sum(1 for p in own["hand"] + own["temp"] + own["board"] if p and p.get("uid") == uid) != 1
            or board["stageId"] != stage or board.get("deployField", "normal") != "normal"):
        raise RuntimeError("备选部署手牌或地图与本轮不符")
    tiles = layout_tiles(live.stages[stage], "normal")
    valid = {f"{r},{c}" for r, c in calibrated_layout_tiles(board)}
    allowed = {k: v for k, v in tiles.items() if k in valid}
    profile = piece_features(live.gd.chess(loc["piece"].id))
    first = next((k for k in allowed if live.track.board.get(k) is None
                  and permits(tiles, profile, tuple(map(int, k.split(","))))), None)
    if list(allowed.items()) != list(own["deployTiles"].items()) or first != f'{dest["row"]},{dest["col"]}':
        raise RuntimeError("备选部署未命中原生可用落点")
    return loc["piece"]


def choose(plan, view, result):
    """Substitute before AlphaBackend decodes the command or changes any counters."""
    from harness.adapters.alpha import decode
    from desktop_shop_recovery import repeats_paid
    alt = result.pop("shopBackup")
    if not plan or not isinstance(alt, dict):
        raise RuntimeError("备选部署缺少对应重扫记录")
    live = plan.ticket.live
    original = result["action"]
    index = original.get("idx")
    if (live.sc is not plan.sc or plan.seq != plan.sc.seq or result.get("id") != plan.seq
            or result.get("ok") is not True or view != plan.view or original.get("kind") != "buy"
            or type(index) is not int or index not in plan.slots or not repeats_paid(live, view, index)
            or any(k in result for k in ("candidateGuard", "openingGuard", "squad10", "shopField"))
            or not _fresh(plan.ticket, view) or live.backend.benched != plan.benched
            or live.backend.fielded != plan.fielded):
        raise RuntimeError("备选部署与当前整备记录不符")
    try:
        candidate = alt["action"]
        before, after, fields, n = alt["originalIndex"], alt["selectedIndex"], alt["fields"], result["count"]
        probability, top = alt["probability"], result["probability"]
        uid, to = candidate["uid"], candidate["to"]
        row, col = to["row"], to["col"]
        own = view["self"]
        if (not all(type(v) is int for v in (before, after, fields, n, uid, row, col)) or min(row, col) < 0
                or before == after or not (0 <= before < n and 0 <= after < n and 0 < fields < n)
                or fields > sum(1 for p in own["hand"] if p and p["kind"] == "chess")
                or not all(type(v) in (int, float) and isfinite(v) for v in (probability, top))
                or not 0 < probability <= top <= 1 or top + probability > 1.000000001
                or (n-fields)*top + fields*probability < 1 - 1e-9
                or candidate != dict(kind="field", uid=uid, to=dict(area="board", row=row, col=col))
                or uid < 1 or uid in plan.benched or uid in plan.fielded):
            raise RuntimeError("备选部署与原生候选不符")
        piece = _source(live, own, uid, to)
        _, move = decode(candidate, own)
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError) as exc:
        raise RuntimeError("备选部署缺少可核验的候选信息") from exc
    deadline, _ = live._joint_ready_bounds()
    seconds = deadline - perf_counter()
    reserve = deepcopy(live.clock).reserve(move, seconds, rnd=live.state.round, boss=False, view=view, track=live.track)
    if not _fresh(plan.ticket, view) or deadline != live.prep_deadline() or not deadline-perf_counter() > reserve:
        return result
    detail = dict(original=original, originalProbability=top, reserveSec=reserve, originalIndex=before,
                  selectedIndex=after, fields=fields, reason="repeatedPaid")
    selection = dict(result, action=candidate, probability=probability, shopField=detail)
    live._shop_field_move = SimpleNamespace(plan=plan, move=deepcopy(move), selection=selection,
                                            piece=piece, reserve=reserve)
    return selection


def before_move(live):
    """One use. Do not let a disappeared source fall through to an unguarded move."""
    from desktop_move_guard import _request
    binding, live._shop_field_move = getattr(live, "_shop_field_move", None), None
    if not binding or binding.plan.ticket.live is not live:
        raise RuntimeError("备选部署重扫凭据已失效")
    plan, move = binding.plan, binding.move
    uid = move["uid"]
    if (live.command != move or live.row.get("command") is not live.command
            or live.row.get("alphaArk") is not binding.selection or "result" in live.row
            or live.row.get("decision") != "prep" or live.row.get("round") != live.state.round
            or not live.row.get("commandId") or live.facts.get("moveVisits") != 0
            or live.sc is not plan.sc or plan.sc.seq != plan.seq or live.backend.benched != plan.benched
            or live.backend.fielded != plan.fielded | {uid} or not _fresh(plan.ticket, plan.view)
            or _source(live, plan.view["self"], uid, move["to"]) is not binding.piece or not _request(live)
            or not live._joint_ready_bounds()[0] - perf_counter() > live.row.get("reserveSec", 0) >= binding.reserve):
        raise RuntimeError("备选部署手牌、落点或时间已变化，已停止输入")
