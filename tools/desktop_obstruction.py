"""Short-circuit two native And nodes inside one joint deployment read."""
from threading import get_ident

import desktop_shop_gate as gate
from ladder_vision import _prep_labels

_VISIBLE = "Scene.BoardVisible"
_DIRECTION = "Scene.DirectionPicker"
_ICON = "Board.FacingCancelIcon"
_REST = "Rest.Text"


def _scope(live, p):
    state = live.state
    return (live.a.multi is True and live.clock is not None and not live.guard.pc
            and live.req["mode"] == "joint" and live.req["device"] == "adb"
            and state.mode_id == live.reader.mode_id_hint == p["modeId"] == "mode_multi_funny"
            and state.stage_id == p["stage"] == "act3autochess_m01"
            and state.round == p["round"] and not state.reconnecting
            and live.row.get("moveProof") is p and live.command["uid"] == p["uid"])


def _visible(board, config):
    if board.name != _VISIBLE or board.hit is not True or str(board.algorithm) != "And":
        return False
    expand, hud = gate.children(board)
    labels = _prep_labels(hud, "Screen.PrepHud")
    return (expand.name == "Shop.ExpandText" and expand.hit is True and len(labels) == 2
            and labels[0].name == _REST and gate.complete(labels[0], _REST, config))


def _probe(ctx, image, config):
    clone = ctx.clone()
    if clone is ctx or gate.active(clone) != config:
        return None
    # Preserve all eight Or alternatives. Both And nodes originally used
    # their first child's box, which is now the second child's box.
    direction = dict(all_of=[_ICON, _REST], box_index=1)
    confirm = dict(all_of=[gate.C, gate.E], box_index=1)
    rules = {_DIRECTION: direction,
             gate.O: dict(any_of=[*gate.PREFIX, dict(recognition="And", **confirm)])}
    result = clone.run_recognition(gate.O, image, rules)
    if result is None:
        return None
    if result.hit is True:
        return True
    shape = dict(recognition=dict(type="And", param=confirm), sub_name="And")
    changed = {**config, _DIRECTION: dict(recognition=dict(type="And", param=direction)),
               gate.O: dict(recognition=dict(type="Or", param=dict(any_of=[*gate.PREFIX, shape])))}
    if result.hit is False and gate.complete(result, gate.O, changed):
        # A positive icon followed by a negative Rest.Text conflicts with
        # the visible prep HUD. Ask the original recognizer in that case.
        icon = gate.children(gate.children(result)[4])[0]
        if icon.name == _ICON and icon.hit is False:
            return False
    return None


def obstruction(live, frame, p):
    """Called after BoardVisible and matching round, never for navigation."""
    try:
        eligible = _scope(live, p) and gate.O not in frame.results
    except gate.ERRORS:
        eligible = False
    if not eligible:
        return frame.hit(gate.O)
    try:
        ctx, image, results = frame.context, frame.image, frame.results
        memo, board = frame._ladder_vision, results[_VISIBLE]
        row, command = live.row, live.command

        def token():
            return (get_ident(), ctx.get_task_job().job_id, ctx.tasker.resource.hash,
                    live.state.game, live.state.round, row.get("commandId"), command["uid"])

        key = token()
        config = gate.active(ctx)
        supported = (type(key[1]) is int and key[1] > 0 and key[2]
                     and image.shape == (720, 1280, 3) and image.dtype.name == "uint8"
                     and image.flags.c_contiguous and config and _visible(board, config))
    except gate.ERRORS:
        supported = False
    if not supported:
        return frame.hit(gate.O)

    def validate():
        live.guard.check()
        if (frame.context is not ctx or frame.image is not image or frame.results is not results
                or frame._ladder_vision is not memo or not memo.matches(frame)
                or results.get(_VISIBLE) is not board or gate.O in results
                or live.row is not row or live.command is not command
                or not _scope(live, p) or token() != key):
            raise RuntimeError("部署遮挡复核时画面或任务已变化")

    validate()
    try:
        blocked = _probe(ctx, image, config)
        if blocked is False and gate.active(ctx) != config:
            blocked = None
    except gate.ERRORS:
        blocked = None
    validate()
    return frame.hit(gate.O) if blocked is None else blocked
