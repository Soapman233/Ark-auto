"""Validate and optionally submit ONE post-layout squad adjustment on solo N18.

The default path never imports the device stack. The caller owns the ready
button and must propagate Stop. A submitted input is not visual verification.
"""
from copy import copy, deepcopy
from dataclasses import asdict
from time import perf_counter

from harness.core.actions import HAND, TEMP
from harness.core.checkpoint import snapshot_holdings
from harness.core.errors import Stop
from harness.core.execution import device_action
from harness.planning.layout import (DIRECTIONS, as_tile, calibrated_layout_tiles,
                                     piece_features, plan_layout, simulate, tile_key)


def _require(ok, message):
    if not ok:
        raise Stop(f"Squad layout: {message}")


def _int(n):
    _require(type(n) is int and n >= 0, "invalid integer")
    return n


def _tile(row):
    return _int(row["row"]), _int(row["col"])


def _roster(track, own, previous):
    _require(len(track.hand) == HAND and len(track.temp) >= TEMP and not any(track.temp[TEMP:]),
             "overflow or invalid slot count")
    for area in ("hand", "temp"):
        actual = [p.uid if p else None for p in getattr(track, area)]
        claimed = [_int(n) if n is not None else None for n in own[area]]
        _require(actual == claimed, f"stale {area} slot")
    active = [p for p in track.hand if p] + list(track.board.values())
    seen = [_int(p.uid) for p in active + [p for p in track.temp if p]]
    _require(len(set(seen)) == len(seen), "duplicate UID")
    pieces = {_int(p["uid"]): p for p in own["pieces"]}
    _require(len(active) == len(pieces) == len(own["pieces"]), "piece count mismatch")
    for p in active:
        claim = pieces[p.uid]
        _require((p.id, p.kind, p.owner) == (claim["id"], claim["kind"], claim.get("owner")),
                 "piece identity mismatch")
    board = sorted((p.uid, as_tile(k), p.dir) for k, p in track.board.items())
    _require(all(p.kind == "chess" and p.dir in DIRECTIONS for p in track.board.values()),
             "unresolved board or summon")
    _require(board == sorted((_int(p["uid"]), _tile(p), p["dir"]) for p in own["board"]),
             "stale tile, UID or facing")
    _require(board == sorted((_int(p["uid"]), tuple(map(_int, p["to"])), p["dir"]) for p in previous),
             "tracker differs from completed base layout")


def _context(live, st, board, state, receipts, pair):
    game, track = live.state, live.track
    stage, rnd = st["match"]["stageId"], _int(st["match"]["round"])
    _require(live.req["device"] == "adb" and live.req["mode"] == "solo"
             and game.mode_id == st["config"]["modeId"] == track.gd.mode_id == "mode_single_18",
             "requires solo N18 on ADB")
    layout = receipts["layout"]
    _require("ready" not in receipts and "squadLayout" not in receipts and "skipped" not in layout
             and rnd > 0 and rnd == game.round == game.end_round == layout["round"]
             and stage and stage == board["stageId"] == game.stage_id == layout["stageId"],
             "base layout unfinished, mismatched, repeated or already ready")
    boss = rnd in (track.gd.boss_round, track.gd.hidden_round)
    field = {"L": "bossLeft", "R": "bossRight"}[state["side"]] if boss else "normal"
    _require(board.get("deployField", "normal") == field, "wrong board calibration")
    _require(not (game.dirty_areas or track.guessed or track.unpredicted
                  or game.pending_equipment_reward or game.pending_mimic_recruit
                  or game.reconnecting or live.end.equipment or live.end.tokens)
             and game.pending_action is game.layout_before is game.layout_step is None,
             "unresolved action, equipment, token or inventory")
    own = pair["own"]
    _require(0 < track.deployed_chess_count() <= _int(own["cap"]) == _int(state["deployCap"])
             == _int(st["self"]["deployCap"]), "wrong deployment capacity")
    _require(pair["base"] == {"kind": "end"}, "base decision is not end")
    _roster(track, own, layout["board"])
    return stage, rnd


def _preflight(track, board, state, pair):
    a, own = pair["candidate"], pair["own"]
    kind, uid, pos, direction = a["kind"], _int(a["uid"]), _tile(a), a["dir"]
    _require(kind in ("aim", "clear") and direction in DIRECTIONS, "unsupported adjustment")
    loc = track._loc_by_uid(uid)
    clear = kind == "clear"
    _require(loc and loc["area"] == ("hand" if clear else "board") and loc["piece"].kind == "chess",
             "wrong source")
    dest = tile_key(pos)
    out = _int(a["out"]) if clear else uid
    if clear:
        slot = _int(a["free"])
        _require(dest in track.board and track.board[dest].uid == out and slot < HAND
                 and track.hand[slot] is None and track.withdraw_slot(out) == slot,
                 "wrong outgoing UID, tile or withdrawal slot")
    else:
        _require(dest not in track.board or (loc["key"] == dest and loc["piece"].dir != direction),
                 "occupied destination or unchanged facing")
    profiles, targets = [], []
    for key, p in track.board.items():
        if clear and p.uid == out:
            p, key = loc["piece"], None
        rec = track.gd.chess(p.id)
        _require(rec and (not rec.get("isDiy") or rec.get("position")), "unresolved operator")
        profiles.append(dict(uid=p.uid, id=p.id, key=key, dir=p.dir if key else None, **piece_features(rec)))
        targets.append(dict(uid=p.uid, to=pos if p.uid == uid else as_tile(key),
                            dir=direction if p.uid == uid else p.dir))
    view = {**state, "pieces": profiles}
    result = {"board": targets}
    cells = calibrated_layout_tiles(board)
    shadow = copy(track)
    shadow.hand, shadow.temp, shadow.board = deepcopy((track.hand, track.temp, track.board))
    shadow.reviews = {}
    steps = plan_layout(shadow, view, result, cells)
    _require(1 <= len(steps) <= 2 and steps[-1].uid == uid and steps[-1].target == pos
             and steps[-1].direction == direction, "unexpected route or direction")
    if clear:
        _require(len(steps) == 2 and steps[0].uid == out and steps[0].target is None
                 and steps[0].hand_slot == slot and steps[1].hand_slot == loc["idx"],
                 "clear must withdraw then deploy")
    else:
        _require(all(s.uid == uid for s in steps), "unrelated displacement")

    def untouched(snap):
        return ({i: p for i, p in enumerate(snap["hand"]) if p and p["uid"] not in (uid, out)},
                {k: p for k, p in snap["board"].items() if p["uid"] not in (uid, out)},
                snap["temp"], snap["nextUidBase"])

    snapshots = [snapshot_holdings(shadow)]
    unchanged = untouched(snapshots[0])
    for step in steps:
        for tile in (step.source, step.target):
            if tile is not None:
                key = tile_key(tile)
                _require(tile in cells and state["map"][key] == own["tiles"][key], "unverified tile")
        simulated = []
        simulate(shadow, simulated, step.uid, step.target, step.direction)
        after = snapshot_holdings(shadow)
        _require(simulated == [step] and untouched(after) == unchanged, "adjustment would change extra holdings")
        snapshots.append(after)
    return view, result, steps, snapshots


def _op(step):
    return "bench" if step.target is None else "deploy" if step.source is None else "move"


def _receipt(receipt, step, stage, rnd, name):
    _require(receipt["submitted"] is True and receipt["op"] == _op(step)
             and receipt["stageId"] == stage and _tile(receipt) == (step.target or step.source)
             and receipt["name"] == "".join(name.split()).replace("：", ":"),
             "wrong placement receipt")
    if step.hand_slot is not None:
        _require(_int(receipt["handSlot"]) == step.hand_slot, "wrong hand slot receipt")
    else:
        _require((_int(receipt["fromRow"]), _int(receipt["fromCol"])) == step.source, "wrong move origin")
    if step.target is not None:
        _require(_int(receipt["round"]) == rnd and receipt["facing"] == step.direction
                 and _int(receipt["facingSwipes"]) > 0, "unconfirmed facing gesture")


def _submit(live, board, st, view, result, **callbacks):
    from harness.screen.board.layout import execute_layout
    return execute_layout(live.tasker, live.reader, board, live.track, st, view, result, **callbacks)


def apply_squad_layout(live, st, board, state, receipts, command_pair, *, execute=False):
    """After the base layout, before ready. Dry runs leave live and receipts untouched."""
    attempted = False
    try:
        _require(type(execute) is bool, "explicit Boolean required")
        stage, rnd = _context(live, st, board, state, receipts, command_pair)
        view, result, steps, snapshots = _preflight(live.track, board, state, command_pair)
        report = dict(stageId=stage, round=rnd, candidate=deepcopy(command_pair["candidate"]),
                      steps=[asdict(s) for s in steps], executed=False, visualConfirmed=False)
        if not execute:
            return report
        game = live.state
        names = {s.uid: live.name(live.track._loc_by_uid(s.uid)["piece"].id) for s in steps}
        completed = 0
        placements = report["placements"] = []

        def guard():
            live.guard.check()
            game.check_prep_time("squad layout")
            deadline = live.prep_deadline()
            _require(deadline is None or deadline - perf_counter() >= 8 + 3.1 * (len(steps) - completed),
                     "insufficient preparation time")
            _require(game.round == game.end_round == rnd and game.stage_id == stage
                     and game.mode_id == "mode_single_18" and not game.reconnecting
                     and not game.dirty_areas and "ready" not in receipts
                     and snapshot_holdings(live.track) == snapshots[completed], "stale layout before step")

        def before(step):
            guard()
            _require(game.layout_step is None and step == steps[completed], "unexpected step")
            game.layout_step = dict(stageId=stage, round=rnd, uid=step.uid,
                                    id=live.track._loc_by_uid(step.uid)["piece"].id,
                                    source=step.source, target=step.target, handSlot=step.hand_slot)
            live.save()

        def placed(receipt):
            _require(game.layout_step and len(placements) == completed, "out-of-order receipt")
            _receipt(receipt, steps[completed], stage, rnd, names[steps[completed].uid])
            placements.append(dict(receipt, uid=steps[completed].uid))
            live.log_placement(receipt)

        def commit():
            nonlocal completed
            _require(len(placements) == completed + 1 and snapshot_holdings(live.track) == snapshots[completed + 1],
                     "missing placement or unexpected tracker change")
            completed += 1
            game.layout_step = None
            live._shop_open = False
            live.save()

        guard()
        receipts["squadLayout"] = report
        attempted = True
        with device_action(game, live.save, "layout", ("board", "hand")):
            game.layout_before = dict(stageId=stage, round=rnd, holdings=snapshots[0])
            submitted = report["layout"] = _submit(
                live, board, st, view, result, operator_names=names, before_step=before,
                on_placement=placed, on_step=commit)
            _require(completed == len(steps) and submitted["round"] == rnd and submitted["stageId"] == stage
                     and submitted["board"] == result["board"]
                     and [(_int(row["uid"]), row["op"]) for row in submitted["actions"]] ==
                     [(s.uid, _op(s)) for s in steps] and snapshot_holdings(live.track) == snapshots[-1],
                     "incomplete or inconsistent final receipt")
            game.layout_before = None
        report["executed"] = True
        guard()
        field = report["fieldCheck"] = live.field_check(rnd)
        _require(field.get("diffs", 0) == 0, "visual contradiction")
        report["visualConfirmed"] = (not field.get("skipped") and field.get("tiles") == len(live.track.board)
                                     and field.get("diffs") == field.get("unsure") == 0)
        return report
    except Exception as error:
        if attempted:
            report["error"] = str(error)
            live.mark_holdings_dirty("board", "hand")
            live.save()
        if isinstance(error, Stop):
            raise
        raise Stop(f"Squad layout: {error}") from error
