"""One native 7/8 deployment candidate after a verified paid-shop rescan."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from math import isfinite
from time import perf_counter
from types import SimpleNamespace


_window = ContextVar("shop_recovery_candidate", default=None)


def withdrawn(live, result):
    """Keep only the immediately preceding, committed native withdrawal."""
    from desktop_shop_recovery import _shop_turn
    if not isinstance(result, dict) or result.get("submitted") is not True or "handSlot" not in result:
        return
    try:
        row, state, cmd = live.row, live.state, live.command
        i, uid = result["handSlot"], cmd["uid"]
        piece = live.track.hand[i]
        source = [p for p in row["state"]["self"]["board"] if p["uid"] == uid]
        if (row["command"] is cmd and row["decision"] == "prep" and row["round"] == state.round
                and row["commandId"] and not row.get("decisionSource") and state.pending_action is None
                and row["state"]["config"]["modeId"] == state.mode_id
                and row["state"]["match"]["round"] == state.round
                and row["state"]["match"]["stageId"] == state.stage_id
                and row["state"]["self"]["bandId"] == state.band_id
                and cmd["name"] == "move" and cmd["to"]["area"] == "hand"
                and row["alphaArk"]["action"] == dict(kind="bench", uid=uid, to=cmd["to"])
                and type(i) is int and 0 <= i < 10 and type(uid) is int and uid > 0
                and piece.kind == "chess" and piece.uid == uid and uid in live.backend.benched
                and result["stageId"] == state.stage_id and len(source) == 1
                and (source[0]["row"], source[0]["col"], source[0]["id"]) == (result["row"], result["col"], piece.id)
                and live.gd.chess(piece.id)["name"] == result["name"]):
            return SimpleNamespace(turn=_shop_turn(state), actions=state.actions, track=live.track,
                                   ledger=deepcopy(live.track.to_screen(include_overflow=True)["self"]),
                                   uid=uid, index=i, command=row["commandId"], counts=dict(live.backend.counts),
                                   epoch=getattr(live, "_desktop_ready_epoch", 0))
    except (KeyError, TypeError, AttributeError, IndexError):
        return


def _base_policy(live):
    if live.squad10 is None:
        return True
    # No scoring or veto from squad-10 before round 10. Never override a
    # specialist recommendation or a separate alliance-13 preview.
    import desktop_squad
    st = live.state
    return (type(live.squad10) is desktop_squad.Specialist and live.req.get("squad10") is True
            and not live.req.get("alliance13") and st.round < 10
            and live.squad10.key == (st.mode_id, st.band_id, st.stage_id)
            and live.squad10.latest == (st.game, st.round, live.observed["self"]["lp"]))


def _stamp(live):
    from desktop_shop_recovery import _shop_turn
    state = live.state
    track = live.track.to_screen(include_overflow=True)["self"]
    return deepcopy((_shop_turn(state), state.actions, state.freezes, state.move_history,
                     live._unconfirmed_card, getattr(live, "_shop_copies", {}),
                     getattr(live, "_desktop_ready_epoch", 0), live.observed, track,
                     getattr(live, "_shop_scan_generation", 0)))


def invalidate(live):
    """A second read invalidates even a byte-for-byte identical ledger."""
    live._shop_field_scan = None
    live._shop_scan_generation = getattr(live, "_shop_scan_generation", 0) + 1


def _settled(live):
    state = live.state
    prior = getattr(live, "_unconfirmed_card", None)
    if not prior or len(prior) != 6:
        return False
    game, rnd, _, slot, cid, _ = prior
    key = (game, rnd, slot, cid, live.observed["self"]["funds"])
    return ((game, rnd, "shop_confirmation") in getattr(live, "_recovery_attempts", ())
            and getattr(live, "_last_purchase", None) != (state.actions, key)
            and getattr(live, "_shop_refresh", None) is None and state.dirty_rack_slot is None
            and getattr(live, "_ready_attempt", None) != (game, rnd))


def arm(live, view):
    """Called only by the completed, full, same-round shop reconciliation."""
    from desktop_shop_recovery import _quote
    state = live.state
    prior = getattr(live, "_unconfirmed_card", None)
    if (not prior or prior[:3] != (state.game, state.round, state.shop_level)
            or (state.game, state.round, "shop_confirmation") not in getattr(live, "_recovery_attempts", ())
            or view is not live.observed or view["self"].get("deployCount") != 7
            or view["self"].get("deployCap") != 8 or live.req.get("mode") != "joint"):
        return
    turn = (state.game, state.round)
    used = getattr(live, "_shop_field_turns", set())
    if turn in used:
        raise RuntimeError("同回合已核对过该商店中断，禁止重复授权")
    live._shop_field_turns = used | {turn}
    row = getattr(live, "row", None) or {}
    if (not row.get("commandId") or row.get("decision") != "prep"
            or _quote(row.get("state"), prior[3]) != ("chess", prior[4], prior[5])):
        return
    live._shop_field_scan = SimpleNamespace(live=live, track=live.track, observed=view,
                                            source=row, original=deepcopy(row), backend=live.backend,
                                            withdraw=getattr(live, "_shop_withdraw", None),
                                            deadline=live.prep_deadline(), counts=dict(live.backend.counts),
                                            benched=set(live.backend.benched),
                                            fielded=set(live.backend.fielded), stamp=_stamp(live), started=perf_counter())


def _interrupted(ticket):
    from desktop_shop_recovery import _context, _quote, _same_shop, _shop_turn
    live, prev = ticket.live, ticket.withdraw
    st, row, backend = live.state, live.row, live.backend
    deadline = live.prep_deadline()
    if (not _settled(live) or not _context(live, False) or st.dirty_areas or st.end_round is not None
            or st.layout_step is not None or st.layout_before is not None
            or live.stop_event is not None and live.stop_event.is_set()
            or not all(type(v) in (int, float) and isfinite(v) for v in (deadline, ticket.deadline))
            or not perf_counter() < deadline <= ticket.deadline):
        return False
    _, _, level, slot, cid, price = live._unconfirmed_card
    if (row is not ticket.source or row != ticket.original or row.get("command") is not live.command
            or live.command != dict(name="buy", slot=slot) or row.get("round") != st.round or "result" in row
            or not _same_shop(st, row["state"], level) or _quote(row["state"], slot) != ("chess", cid, price)
            or row["state"]["self"]["funds"] != live.observed["self"]["funds"]
            or backend is not ticket.backend or backend.counts != ticket.counts
            or backend.benched != ticket.benched or backend.fielded != ticket.fielded
            or prev is not getattr(live, "_shop_withdraw", None)
            or _stamp(live) != ticket.stamp):
        return False
    # The prior hand is the authority for benched UIDs. A forced scan can
    # reassign one of two identical copies, so never infer a new cooldown.
    if backend.benched and row["state"]["self"]["hand"] != live.track.to_screen()["self"]["hand"]:
        return False
    ticket.deadline = deadline  # A fresher HUD may shorten the clock before this one inference.
    return (prev is None or
            (prev.command != row["commandId"] and prev.uid in backend.benched and prev.turn == _shop_turn(st)
             and prev.epoch == getattr(live, "_desktop_ready_epoch", 0)
             and prev.ledger == live.track.to_screen(include_overflow=True)["self"]
             and prev.actions == st.actions and prev.track is live.track
             and backend.counts == dict(prev.counts, buys=prev.counts["buys"]+1)))


@contextmanager
def decision(live):
    ticket, live._shop_field_scan = live._shop_field_scan, None
    if not _interrupted(ticket):
        raise RuntimeError("商店中断记录、冷却或待核账状态变化，已停止额外整备")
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
            and ticket.backend is live.backend and _settled(live) and ticket.deadline == live.prep_deadline()
            and ticket.withdraw is getattr(live, "_shop_withdraw", None)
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
            and not state.move_history and _base_policy(live) and live.reverse is None)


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
                               withdraw=getattr(live, "_shop_withdraw", None), counts=dict(backend.counts),
                               benched=set(backend.benched), fielded=set(backend.fielded))


def field_source(live, own, uid, dest):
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


def field_candidate(plan, own, result, alt):
    """Validate the indexed legal field from one unchanged candidate list."""
    candidate = alt["action"]
    before, after, fields, n = alt["originalIndex"], alt["selectedIndex"], alt["fields"], result["count"]
    probability, top = alt["probability"], result["probability"]
    uid, to = candidate["uid"], candidate["to"]
    row, col = to["row"], to["col"]
    if (not all(type(v) is int for v in (before, after, fields, n, uid, row, col)) or min(row, col) < 0
            or before == after or not (0 <= before < n and 0 <= after < n and 0 < fields < n)
            or fields > sum(1 for p in own["hand"] if p and p["kind"] == "chess")
            or not all(type(v) in (int, float) and isfinite(v) for v in (probability, top))
            or not 0 < probability <= top <= 1 or top + probability > 1.000000001
            or (n-fields)*top + fields*probability < 1 - 1e-9
            or candidate != dict(kind="field", uid=uid, to=dict(area="board", row=row, col=col))
            or uid < 1 or uid in plan.benched or uid in plan.fielded):
        raise RuntimeError("备选部署与原生候选不符")
    return candidate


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
        if candidate == {"kind": "end"}:
            if (not all(type(v) is int for v in (before, after, fields, n)) or fields != 0
                    or before == after or not (0 <= before < n and 0 <= after < n)
                    or not all(type(v) in (int, float) and isfinite(v) for v in (probability, top))
                    or not 0 < probability <= top <= 1 or top + probability > 1.000000001):
                raise RuntimeError("备选结束与原生候选不符")
            # Retain the actual buy prediction. Only the existing shop guard can
            # reject it and issue Ready. Never invoke the end-layout planner.
            live._shop_field_end = SimpleNamespace(plan=plan, selection=result, original=index,
                                                   evidence=deepcopy(alt))
            return result
        if live.squad10 is not None:
            return result
        candidate = field_candidate(plan, view["self"], result, alt)
        own, uid, to = view["self"], candidate["uid"], candidate["to"]
        piece = field_source(live, own, uid, to)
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


def _can_end(live, binding):
    from desktop_recovery import _ready_reserve
    from desktop_shop_recovery import _shop_turn, _quote
    plan, slot = binding.plan, binding.original
    prev = plan.withdraw
    if (not prev or prev is not getattr(live, "_shop_withdraw", None)
            or plan.ticket.live is not live or live.sc is not plan.sc or live.sc.seq != plan.seq
            or not _fresh(plan.ticket, plan.view) or live.row.get("alphaArk") is not binding.selection
            or live.row.get("decision") != "prep" or live.row.get("round") != live.state.round
            or not live.row.get("commandId") or "result" in live.row
            or live.backend.fielded != plan.fielded or live.backend.benched != plan.benched
            or prev.track is not live.track or prev.turn != _shop_turn(live.state)
            or prev.actions != live.state.actions or prev.epoch != getattr(live, "_desktop_ready_epoch", 0)
            or prev.ledger != live.track.to_screen(include_overflow=True)["self"]
            or prev.uid not in plan.benched or prev.uid in plan.fielded
            or dict(prev.counts, buys=prev.counts["buys"]+1) != plan.counts
            or getattr(live, "_shop_copies", None) or getattr(live, "_shop_refresh", None)
            or getattr(live, "_ready_attempt", None) == (live.state.game, live.state.round)):
        return False
    own = plan.view["self"]
    card = own["hand"][prev.index]
    prior = live._unconfirmed_card
    deadline, _ = live._joint_ready_bounds()
    return (slot == prior[3] and plan.slots == (slot,) and _quote(plan.view, slot) == ("chess", prior[4], prior[5])
            and sum(p is not None for p in own["hand"]) == 1 and card and card["uid"] == prev.uid
            and card["kind"] == "chess" and card["id"] == prior[4] and bool(own["deployTiles"])
            and len(own["board"]) == 7 and all(p["kind"] == "chess" for p in own["board"])
            and live.prep_deadline() == deadline and deadline - perf_counter() > _ready_reserve(live))


def no_field_ready(live):
    binding = getattr(live, "_shop_field_end", None)
    if (not binding or not _can_end(live, binding)
            or live.command != dict(name="buy", slot=binding.original)
            or live.backend.counts != dict(binding.plan.counts, buys=binding.plan.counts["buys"]+1)):
        return False
    # The repeated prediction will not be sent. Undo only that proposal's
    # counter, preserving the originally interrupted purchase and cooldown.
    live.backend.counts["buys"] -= 1
    prev = binding.plan.withdraw
    live.row["shopNoField"] = dict(binding.evidence, withdrawnUid=prev.uid, withdrawnCommandId=prev.command)
    binding.row = live.row
    return True


def bind_command(live):
    """The native decoder creates its command ID only after sidecar selection."""
    binding = live._shop_field_move or live._shop_field_end
    if binding is None or not (live._shop_field_move or hasattr(binding, "row")):
        return
    row = live.row
    if (row.get("alphaArk") is not binding.selection or not row.get("commandId")
            or row["commandId"] == binding.plan.ticket.original["commandId"]):
        raise RuntimeError("未能绑定本次商店恢复指令")
    binding.row = row
    binding.command_id = row["commandId"]
    binding.reply = deepcopy(binding.selection)


def _bound(live, binding):
    return (getattr(binding, "row", None) is live.row
            and getattr(binding, "command_id", None) == live.row.get("commandId")
            and binding.reply == binding.selection and live.backend.counts == binding.plan.counts)


def before_ready(live):
    binding, live._shop_field_end = getattr(live, "_shop_field_end", None), None
    if (not binding or not _bound(live, binding) or not _can_end(live, binding)
            or live.row.get("shopNoField") != dict(binding.evidence, withdrawnUid=binding.plan.withdraw.uid,
                                                  withdrawnCommandId=binding.plan.withdraw.command)
            or live.backend.counts != binding.plan.counts or live.row["decisionSource"] != "shop-guard"
            or live.row["proposedCommand"] != dict(name="buy", slot=binding.original)
            or live.command != {"name": "ready"} or live.row["command"] is not live.command):
        raise RuntimeError("撤下后就绪依据已变化，未提交就绪")


def before_move(live):
    """One use. Do not let a disappeared source fall through to an unguarded move."""
    from desktop_move_guard import _request
    binding, live._shop_field_move = getattr(live, "_shop_field_move", None), None
    if not binding or binding.plan.ticket.live is not live or not _bound(live, binding):
        raise RuntimeError("备选部署重扫凭据已失效")
    plan, move = binding.plan, binding.move
    uid = move["uid"]
    if (live.command != move or live.row.get("command") is not live.command
            or live.row.get("alphaArk") is not binding.selection or "result" in live.row
            or live.row.get("decision") != "prep" or live.row.get("round") != live.state.round
            or not live.row.get("commandId") or live.facts.get("moveVisits") != 0
            or live.sc is not plan.sc or plan.sc.seq != plan.seq or live.backend.benched != plan.benched
            or live.backend.fielded != plan.fielded | {uid} or not _fresh(plan.ticket, plan.view)
            or field_source(live, plan.view["self"], uid, move["to"]) is not binding.piece or not _request(live)
            or not live._joint_ready_bounds()[0] - perf_counter() > live.row.get("reserveSec", 0) >= binding.reserve):
        raise RuntimeError("备选部署手牌、落点或时间已变化，已停止输入")
