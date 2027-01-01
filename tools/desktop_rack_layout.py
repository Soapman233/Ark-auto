"""Joint equipment checks scoped to one desktop screen session."""
from contextlib import contextmanager
from functools import lru_cache
import json
from math import isfinite
import time

CENTERS = ((522, 402), (602, 402), (680, 402), (758, 402), (834, 402))
ERROR = "装备栏位置或内容无法核实，已停止本次操作，请手动检查"


def intercept(live, *, boss, deployed, can_ready):
    """Redirect only an optional, unsubmitted proposal into the existing Ready path."""
    if (getattr(live, "req", {}).get("mode") != "joint"
            or live.command.get("name") not in ("equip", "destroy", "g.equip", "g.destroy")):
        return False
    field = live.model_state["self"].get("deployField")
    if not boss and field == "normal":
        return False
    state = live.state
    if (type(deployed) is not int or deployed < 1 or can_ready is not True
            or live.row.get("decision") != "prep" or "result" in live.row
            or live.row.get("round") != state.round or live.row.get("command") != live.command
            or state.dirty_areas or state.holdings_round != state.round
            or any(getattr(state, key, None) is not None for key in (
                "pending_action", "pending_opening", "end_round", "pending_equipment_reward",
                "pending_mimic_recruit", "pending_upgrade_round", "layout_step", "layout_before"))
            or any(live.facts.get(k) for k in ("rewardVisible", "rewardPending", "equipmentReward", "ending"))):
        raise RuntimeError(ERROR)
    live.guard.check()
    live.row["rackGuard"] = dict(task="proposal", reason="leader" if boss else "field", field=field)
    return True


def _hand_index(reader, override):
    """Both native hover positions must refer to the same calibrated hand cell."""
    views = reader.slots["hand"]["centersByView"]
    index = None
    for node, view in (("Equip.Hover", "drag"), ("Equip.HoverExpandedHand", "shopExpanded")):
        target = override.get(node, {}).get("target")
        centers = views[view]
        if (not isinstance(target, list) or len(target) != 2 or any(type(x) is not int for x in target)
                or len(centers) != 10 or centers.count(target) != 1):
            raise RuntimeError(ERROR)
        slot = centers.index(target)
        if index is not None and slot != index:
            raise RuntimeError(ERROR)
        index = slot
    return index


def _recipient(live, probe, slot, image):
    # During a drag the cyan rack can illuminate several empty hand ROIs.
    # Check the actual recipient on the unobstructed shop before TouchDown.
    from desktop_bench import source_slot
    from desktop_shop_hand import _matches
    equip = getattr(live, "_equipment", None)
    if (equip is None or equip.rnd != live.state.round or equip.slot != probe.item_slot
            or equip.name != probe.item_name or equip.target.get("area") != "hand"
            or type(equip.target.get("idx")) is not int or equip.target["idx"] != slot):
        return False
    piece = equip.piece
    if (piece is None or equip.target.get("piece") is not piece or len(live.track.hand) != 10
            or live.track.hand[slot] is not piece or piece.kind != "chess"
            or type(piece.uid) is not int or piece.uid <= 0 or not isinstance(piece.id, str) or not piece.id):
        return False
    return _matches(source_slot(live.reader, image, slot, view="shopExpanded"), slot, piece.id)


def options(session, entry, override):
    """Limit navigation to this one task. Never close a panel to reach a rack."""
    slot = entry == "EquipmentRead.ScanSlot"
    if not slot and entry not in ("EquipmentRead.ScanBare", "Equip.Board", "Equip.Hand", "Equip.Destroy"):
        return override
    name, current = getattr(session, "desktop_rack_task", (None, None))
    expected = "ArkEquipmentRead" if entry.startswith("EquipmentRead.") else "ArkEquip"
    if (name != expected or current is None or current.live is not session.desktop_rack_owner
            or session._recognizers[name].active is not current or current.denied):
        raise RuntimeError(ERROR)
    if slot or not current.reading:
        prefix = "EquipmentRead" if slot else "Equip"
        target = (override or {}).get(prefix+".Pick", {}).get("target")
        lift = (override or {}).get(prefix+".Lift", {}).get("target")
        if (not isinstance(target, list) or not all(type(x) is int for x in target)
                or tuple(target) not in CENTERS or lift != [target[0]+5, target[1]+54]):
            raise RuntimeError(ERROR)
        index = CENTERS.index(tuple(target))
        expected = current.probe.bare_slot if slot else current.probe.item_slot
        if (not slot or expected is not None) and (type(expected) is not int or index != expected):
            raise RuntimeError(ERROR)
        current.index = index
        if entry == "Equip.Hand":
            current.hand_slot = _hand_index(current.live.reader, override)
    # A successful DoNothing terminal fails the native Pick/Release receipt.
    # Its only purpose is to stop polling on this frame, before any TouchDown.
    abort = "Desktop.RackBlocked"
    opts = dict(override or {})
    opts[abort] = dict(action="DoNothing", pre_delay=0, post_delay=0, next=[])
    opts["Scene.Navigate"] = dict(next=["[Anchor]Scene.Access", abort])
    opts["Scene.RackAccess"] = dict(next=["[Anchor]Scene.Command", abort])
    if slot:
        opts["EquipmentRead.Visible"] = dict(next=["EquipmentRead.BareSlot", "EquipmentRead.Pick", abort])
    return opts


@lru_cache(maxsize=1)
def _samples():
    import numpy as np
    # Four cyan gate strokes at each of two candidate offsets.
    x = np.arange(24)*2 + 350
    y = np.arange(24)*2 + 299
    left = np.rint(335.7 - (y-290)*.158).astype(int)
    gate = np.array([(x, np.full_like(x, 290)), (x-11, np.full_like(x, 354)),
                     (left, y), (left+76, y)])
    gx = gate[None, :, 0] + np.array([0, 39])[:, None, None]
    # Six perspective seams around five icons. No icon classification here.
    y = np.arange(380, 440)
    pitch = 76 + (y-378)*.060
    offsets = np.arange(6)[None, :, None] - 2 + np.array([0, .5])[:, None, None]
    edges = np.rint(639.5 + offsets*pitch).astype(int)
    return gx, gate[None, :, 1], edges[..., None]+np.arange(-5, 6), y[:, None]


def _resolve(gate, seams):
    winner = int(gate.mean(1).argmax())
    if gate[winner].min() < .70 or gate[1-winner].mean() > .48:
        return "unknown"
    import numpy as np
    scores = np.median(seams, axis=1)
    if (scores[winner] < 19 or scores[winner]-scores[1-winner] < 3.5
            or (seams[winner] >= 15).sum() < 4):
        return "unknown"
    return ("standard", "shifted")[winner]


def position(a, *, trusted=False, boss_right=False):
    """An offset is diagnostic only. Never calculate input targets from it."""
    if trusted is not True or boss_right is not False:
        return "unknown"
    import numpy as np
    if not isinstance(a, np.ndarray) or a.dtype != np.uint8 or a.shape != (720, 1280, 3):
        return "unknown"
    gx, gy, sx, sy = _samples()
    p = a[gy, gx].astype(np.int16)
    b, g, r = p[..., 0], p[..., 1], p[..., 2]
    gate = ((b >= 172) & (b-r >= 40) & (g-r >= 18)).mean(2)
    if gate.min(1).max() < .70:
        return "unknown"
    stripes = a[sy, sx, 1].astype(np.int16)
    contrast = np.abs(stripes[..., 2:]-stripes[..., :-2])
    return _resolve(gate, np.minimum(32, contrast).mean(2).max(2))


def _calibrated(centers):
    return tuple(tuple(p) for p in centers) == CENTERS


def _source(rows, slot, name):
    """Require positive evidence for the requested slot. Icons do not prove tier."""
    if (type(slot) is not int or not 0 <= slot < len(CENTERS)
            or not isinstance(name, str) or not name.strip()
            or len(rows) != len(CENTERS)
            or any(type(row.get("slot")) is not int or row["slot"] != i for i, row in enumerate(rows))):
        return "slot"
    row = rows[slot]
    if row.get("occupied") is not True:
        return "empty"
    score, empty = row.get("confidence"), row.get("p_empty")
    if (type(score) not in (int, float) or not .8 <= score <= 1
            or type(empty) not in (int, float) or not 0 <= empty <= .05
            or {c.get("name") for c in row.get("candidates", [])} != {name}):
        return "identity"
    return None


def _reason(live, probe, reading, frame, *, snapshot=None, after=False):
    from harness.screen.equipment_read import equipment_recognizer, hud_status
    centers = live.reader.slots["equipment"]["centersByView"]["shopExpanded"]
    if not _calibrated(centers) or (reading and (probe.reader is not live.reader
                                                or not _calibrated(probe.centers))):
        return "calibration"
    if frame.hit("Screen.BossRight"):
        return "rightGate"
    layout = position(frame.image, trusted=True)
    if layout != "standard":
        return layout
    if (not frame.hit("Shop.Expanded") or frame.hit("Scene.Obstruction")
            or frame.hit("Screen.EnemyPanel") or frame.hit("Shop.DismissibleDetails")
            or frame.hit("Equip.DragHint")):
        return "obstructed"
    from harness.screen.read import shop_reward_phase
    phase = shop_reward_phase(frame)
    if phase is not False:
        from desktop_rack_pc import ordinary
        if phase is not None or not ordinary(live, frame):
            return "reward" if after and phase is True else "shop"
    from desktop_recovery import _own_hud
    if frame.hit("Multi.Spectating") or frame.hit("Screen.ReturnToDecision"):
        return "spectator"
    _own_hud(frame, check_ready=True)
    rnd = live.state.round
    if type(rnd) is not int or rnd <= 0:
        return "round"
    gd = getattr(live, "gd", None)
    if rnd in (getattr(gd, "boss_round", None), getattr(gd, "hidden_round", None)):
        return "leader"
    if reading:
        # Native analyze validates both HUD values against expected_hud.
        if probe.expected_hud[0] != rnd:
            return "round"
    else:
        hud = hud_status(frame)
        if after and hud is not None and (hud[0] != rnd or probe.expected_round != rnd):
            return "round"
        if hud is None or hud[0] != rnd or probe.expected_round != rnd:
            return "hud"
        model = equipment_recognizer()
        if model is None:
            return "model"
        rows = model.recognize(frame.image[:, :, ::-1], centers=centers)
        if snapshot is not None:
            from desktop_rack_receipt import badge, marker
            center = CENTERS[probe.item_slot]
            snapshot.update(hud=hud, rows=rows, badge=badge(frame.image, center),
                            marker=marker(frame.image, center, live.guard.pc))
        if after:
            return None
        reason = _source(rows, probe.item_slot, probe.item_name)
        if not reason and snapshot is not None and (snapshot["badge"] < 145 or not snapshot["marker"]):
            # A cursor crossing an empty slot scored .968 as a helmet.
            return "badge"
        return reason
    return None


def _round_key(state):
    return (getattr(state, "game", None), getattr(state, "mode_id", None),
            getattr(state, "stage_id", None), state.round)


def _deadline(live):
    state = live.state
    if (getattr(live, "clock", None) is None or type(state.round) is not int or state.round <= 0
            or type(getattr(state, "clock_round", None)) is not int or state.clock_round != state.round):
        return None
    bound = live.prep_deadline()
    return bound if type(bound) in (float, int) and isfinite(bound) else None


class _Checked:
    def __init__(self, live, probe, reading):
        self.live, self.probe, self.reading = live, probe, reading
        self.denied = None
        self.index = None
        self.hand_slot = None
        self.before = None
        self.inspecting = False
        self.round_key = _round_key(live.state)
        self.deadline = _deadline(live)

    def in_time(self, floor):
        """Keep the original ceiling across native retries and clock corrections."""
        live = self.live
        stop = getattr(live, "stop_event", None)
        if (self.deadline is None or _round_key(live.state) != self.round_key
                or (stop is not None and stop.is_set())):
            return False
        current = _deadline(live)
        if current is None:
            return False
        self.deadline = min(self.deadline, current)
        return self.deadline - time.perf_counter() > floor

    def _may_press(self):
        # Leader rounds are excluded by _reason. Do not advance reserve()
        # or teach the clock about a second, fictitious decision.
        clock = getattr(self.live, "clock", None)
        return clock is not None and self.in_time(clock.layout_reserve(0, boss=False))

    def analyze(self, context, argv):
        from harness.screen.native import Frame
        try:
            kind = json.loads(argv.custom_recognition_param)
            if kind == "receipt" and self.inspecting and not self.reading:
                from desktop_rack_receipt import observe
                return observe(self, Frame(context, argv.image))
            # Let the native sequence finish identification, cancel and release.
            if kind in (("name", "empty") if self.reading else ("handHighlight", "expandedHandHighlight")):
                result = self.probe.analyze(context, argv)
                if kind == "empty" and result is not None:
                    # The native fallback accepts even a frozen frame. Allow
                    # cancellation and TouchUp but discard the scan afterwards.
                    self.denied = "unconfirmedLift"
                return result
            if self.denied:
                return None
            if (kind != "before" and (not self.reading or kind not in ("bare", "bareSlot"))):
                self.denied = "callback"
            elif kind == "bareSlot" and self.probe.bare_slot is None:
                return None
            else:
                self.live.guard.check()
                if kind == "before" and not self._may_press():
                    self.denied = "deadline"
                    return None
                if not self.reading and self.index is not None:
                    self.before = {}
                self.denied = _reason(self.live, self.probe, self.reading, Frame(context, argv.image),
                                      snapshot=self.before)
                if not self.denied and not self.reading:
                    from desktop_beacon import permitted
                    from desktop_coupon import permitted as coupon_permitted
                    if not permitted(self.live, self.probe, self.hand_slot):
                        self.denied = "beacon"
                    elif not coupon_permitted(self.live, self.probe):
                        self.denied = "coupon"
                if (not self.denied and self.hand_slot is not None
                        and not _recipient(self.live, self.probe, self.hand_slot, argv.image)):
                    self.denied = "recipient"
                if self.reading and kind == "before" and not self.denied:
                    from harness.screen.equipment_read import empty_rack_slots
                    if self.index is None or self.index in empty_rack_slots(argv.image, self.probe.centers):
                        self.denied = "empty"
            if not self.denied:
                result = self.probe.analyze(context, argv)
                if result is not None:
                    self.live.guard.check()
                    if kind == "before" and not self._may_press():
                        self.denied = "deadline"
                        return None
                    if kind in ("bare", "bareSlot"):
                        from desktop_rack_receipt import conflict
                        empty = result.detail["empty"] if kind == "bare" else [self.probe.bare_slot]
                        if any(conflict(argv.image, CENTERS[i], self.live.guard.pc) for i in empty):
                            self.denied = "badge"
                            return None
                return result
        except Exception:
            # Never let an exception cross a foreign callback boundary.
            self.denied = "unverified"
        return None


@contextmanager
def monitor(live):
    """Wrap only current session callbacks. Never replace a process-wide task."""
    if live.req.get("mode") != "joint":
        yield
        return
    session = live.tasker.screen_recognizers
    original = session.bind
    if getattr(original, "_rack_guard", False):
        raise RuntimeError("装备栏会话已绑定")
    prior = vars(session).get("bind")

    @contextmanager
    def bind(name, recognition):
        if name not in ("ArkEquip", "ArkEquipmentRead"):
            with original(name, recognition):
                yield
            return
        checked = _Checked(live, recognition, name == "ArkEquipmentRead")
        with original(name, checked):
            session.desktop_rack_task = (name, checked)
            try:
                yield
            finally:
                del session.desktop_rack_task
                if checked.denied and isinstance(getattr(live, "row", None), dict):
                    live.row["rackGuard"] = dict(task=name, reason=checked.denied)
        if checked.denied:
            live.guard.check()
            raise RuntimeError(ERROR + " [" + checked.denied + "]")

    bind._rack_guard = True
    session.bind = bind
    session.desktop_rack_owner = live
    try:
        yield
    finally:
        del session.desktop_rack_owner
        if prior is None:
            del session.bind
        else:
            session.bind = prior
