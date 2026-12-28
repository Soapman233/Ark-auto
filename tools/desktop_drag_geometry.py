"""Check the runtime overrides for an ordinary hand-to-empty deployment.

Called after desktop_move_guard._geometry binds the source, destination and
facing to the live calibration. No second board read or device call is needed.
"""

_ZERO = [0, 0, 0, 0]
_NUDGE = [-4, -5, 0, 0]  # DEPLOY.json, used by the PC overlay only
_LIMITS = {"repeat", "max_hit"}
_TARGET = _LIMITS | {"target", "target_offset"}
_NODES = {"Board.PickHand", "Board.NudgeHand", "Board.LiftHand", "Board.MoveToTile",
          "Board.ReleaseTarget", "Board.CancelMove", "Board.CancelDrag",
          "Board.ChooseFacing", "Board.PlacementWithoutSwipe"}


def _check(ok):
    if not ok:
        raise RuntimeError("部署拖动路径或动作次数异常，未开始拖动")


def _vector(value, length):
    _check(isinstance(value, list) and len(value) == length and all(type(v) is int for v in value))
    return value


def validate(live, p, options, deploy):
    """Reject altered waypoints, repeat counts or extra action routes before TouchDown."""
    try:
        _check(isinstance(options, dict) and options.keys() <= _NODES)
        pc = getattr(deploy, "PC", None)
        device = (getattr(live, "req", None) or {}).get("device")
        _check(pc is None or type(pc) is bool)
        if device is not None:
            _check(device in ("pc", "adb") and pc == (device == "pc"))
        index = p["sourceIndex"]
        _check(type(index) is int and index >= 0)
        source = list(live.reader.slots["hand"]["centersByView"]["normal"][index])
        x, y = _vector(source, 2)
        _check(0 <= x < 1280 and 80 <= y < 720 and (not pc or x >= 4))
        targets = {"Board.PickHand": source, "Board.NudgeHand": source,
                   "Board.LiftHand": [x, y - 80], "Board.CancelMove": source,
                   "Board.MoveToTile": None}  # Already matched to the calibrated tile by _geometry.
        # The native adapter emits even the unused ADB nudge. A minimal
        # calibration adapter without a drag path may omit all three waypoints.
        full = pc is not None or hasattr(deploy, "drag_waypoints") or any(
            name in options for name in ("Board.NudgeHand", "Board.LiftHand", "Board.CancelMove"))
        for name, expected in targets.items():
            if not full and name not in options and name not in ("Board.PickHand", "Board.MoveToTile"):
                continue
            node = options[name]
            _check(isinstance(node, dict) and node.keys() <= _TARGET)
            target = _vector(node["target"], 2)
            _check((expected is None or target == expected) and 0 <= target[0] < 1280 and 0 <= target[1] < 720)
            offset = _NUDGE if name == "Board.NudgeHand" else _ZERO
            _check(_vector(node.get("target_offset", offset), 4) == offset)

        for name, node in options.items():
            _check(isinstance(node, dict))
            if name in ("Board.ReleaseTarget", "Board.CancelDrag"):
                _check(node.keys() <= _LIMITS)
            for key in _LIMITS:
                value = node.get(key, 1)
                _check(type(value) is int and value == 1)
        facing = options["Board.ChooseFacing"]
        _check(facing == dict(deploy.facing_override(p["dir"]), next=[]))
        if full or "end_offset" in facing:
            _check(facing["begin"] is True and facing["end"] is True)
            _vector(facing["end_offset"], 4)
        _check(options["Board.PlacementWithoutSwipe"] == {"enabled": False}
               and options["Board.PlacementWithoutSwipe"]["enabled"] is False)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError("部署拖动参数不完整，未开始拖动") from exc
