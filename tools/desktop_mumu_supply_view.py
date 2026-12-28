"""Read-only observer for MuMu joint 道具补给. No selection or confirmation targets."""
from time import perf_counter, time_ns
from typing import NamedTuple

from desktop_tactic_clock import seconds

STANDARD = "mode_multi_funny"
STAGE = "act3autochess_m01"
HANDOFF = "道具补给未核实本人回合，未点击，请手动接手选择并确认到账"


class _Attachment(NamedTuple):
    game: int
    session: str
    first: int
    band: str
    style: str
    squad: bool


def _attached_identity(live):
    """Only the desktop's ordinary, verified MuMu 0 attach request."""
    req, st, doc = live.req, live.state, live.report.doc
    first, band, style = req.get("round"), req.get("commander"), req.get("style")
    squad = req.get("squad10", False)
    if ("start" in req or req.get("device") != "adb" or req.get("token") != "127.0.0.1:16384"
            or req.get("mode") != "joint" or req.get("modeId") != STANDARD or req.get("stageId") != STAGE
            or any(req.get(k, False) is not False for k in ("replay", "alliance13", "reverse", "allowPivot",
                                                           "preferReward", "finishLayoutOnly"))
            or any(k in req for k in ("source", "guidance", "captureAfterSupply"))
            or type(first) is not int or not 1 <= first <= 8 or type(squad) is not bool
            or not all(isinstance(v, str) and v.strip() for v in (band, style, req.get("session")))
            or type(st.game) is not int or st.game < 0 or st.mode_id != STANDARD or st.stage_id != STAGE
            or st.band_id != band or getattr(live, "_verified_band", None) != band
            or type(st.round) is not int or not first <= st.round <= 8 or st.reconnecting is not False
            or st.pending_action is not None or getattr(live,"style",{}).get("id") != style
            or live.facts.get("start") != "current" or live.facts.get("multi") is not True
            or live.a.multi is not True or live.guard.pc or live.report.standard_wait
            or any(doc.get(k) != req[k] for k in ("session", "style", "mode", "device"))
            or any(k in doc and doc[k] != req[k] for k in ("stageId", "modeId", "commander"))
            or any(k in doc for k in ("start", "waitingBriefing", "attachedRound", "equipmentAfterRound"))):
        return None
    if squad:
        from desktop_squad import HASH
        if (band != "band_jesica" or style != "leithanien" or doc.get("squad10Enabled") is not True
                or doc.get("squad10Sha256") != HASH or getattr(live, "squad10", None) is None):
            return None
    elif "squad10Enabled" in doc or "squad10Sha256" in doc or getattr(live, "squad10", None) is not None:
        return None
    return _Attachment(st.game, req["session"], first, band, style, squad)


def bind_attachment(live):
    """Call only after native Attach.Finish. This is evidence, never capture consent."""
    live._supply_attached = None
    value = _attached_identity(live)
    if value and live.state.round == value.first and live.facts.get("screen") == "preparation":
        live._supply_attached = value


def _ready_key(live):
    """Both standard starts must have a live Ready receipt for the preceding round."""
    game, rnd = live.state.game, live.state.round
    mode = getattr(getattr(live, "gd", None), "mode", None)
    if (type(game) is not int or type(rnd) is not int or rnd not in (2, 8)
            or not isinstance(mode, dict) or rnd+1 not in (mode.get("spRounds") or ())
            or getattr(live, "_ready_attempt", None) != (game, rnd)
            or getattr(live, "_desktop_verified_ready", None) != (game, STANDARD, rnd)):
        return None
    return game, rnd, getattr(live, "_desktop_ready_epoch", 0)


def _after_ready(live):
    bound = getattr(live, "_supply_attached", None)
    if bound is not None and bound == _attached_identity(live) and _ready_key(live) is not None:
        return bound


def _briefing(live):
    report = getattr(live, "report", None)
    if getattr(report, "standard_wait", None) is not True:
        return False
    req, doc = live.req, report.doc
    band, session = live.state.band_id, req.get("session")
    return (isinstance(band, str) and bool(band.strip()) and isinstance(session, str) and bool(session)
            and req.get("start") == "jointBriefing" and req.get("token") == "127.0.0.1:16384"
            and req.get("commander") == band and req.get("modeId") == STANDARD
            and req.get("stageId", STAGE) == STAGE and req.get("replay", False) is False
            and not any(k in req for k in ("source", "guidance", "captureAfterSupply"))
            and all(doc.get(k) == req.get(k) for k in ("device", "mode", "session", "start", "commander", "modeId"))
            and doc.get("waitingBriefing") is False)


class _Observation(NamedTuple):
    key: tuple
    message: str
    seen_ms: int
    started: float
    attached: _Attachment | None = None

    def fresh(self):
        return (0 <= perf_counter() - self.started <= 8
                and 0 <= time_ns() // 1_000_000 - self.seen_ms <= 8000)


def _identity(live):
    state = live.state
    if (live.a.multi is not True or live.guard.pc or live.req.get("device") != "adb"
            or live.req.get("mode") != "joint" or live.req.get("modeId") not in (None, "", STANDARD)
            or state.mode_id != STANDARD or state.stage_id != STAGE
            or live.facts.get("screen") != "equipmentSelection" or live.facts.get("multi") is not True
            or type(state.game) is not int or state.game < 0
            or type(state.round) is not int or not 1 <= state.round < 14 or state.reconnecting is not False
            or state.pending_action is not None or getattr(live, "_draft_binding", None) is not None):
        return None
    return state.game, state.round, getattr(state, "band_id", None), live.req.get("session")


def take_observation(live, row):
    """Only the next matching stop can consume the in-memory diagnostic frame."""
    proof, live._supply_observation = getattr(live, "_supply_observation", None), None
    if (proof is None or row.get("decision") != "stop" or row.get("screen") != "equipmentSelection"
            or row.get("error") != proof.message or "commandId" in row or "action" in row
            or proof.key != _identity(live) or not proof.fresh()):
        return None
    if proof.attached is not None:
        # Logging the stop invalidates the ready signal. It was checked on
        # both sides of the diagnostic read, before this final log entry.
        if (proof.attached is not getattr(live, "_supply_attached", None)
                or proof.attached != _attached_identity(live)):
            return None
        return proof
    # The stop log also invalidated Ready on a briefing start.
    return proof if _briefing(live) else None


def handoff(live):
    """Read one diagnostic frame without entering the three-slot encoder."""
    from desktop_fastview import _supply_frame
    from desktop_mumu_supply_policy import candidates

    live._supply_observation = None
    live.guard.check()
    key = _identity(live)
    if key is None:
        raise RuntimeError(HANDOFF)
    ready = _ready_key(live)
    attached = _after_ready(live)
    briefing = _briefing(live)
    # The engine may save a checkpoint and diagnostic image before emitting stop.
    # Time spent on those writes must consume, not renew, the handoff window.
    start = perf_counter()
    seen_ms = time_ns() // 1_000_000
    try:
        result = _supply_frame(live)
    except Exception as exc:
        live.guard.check()
        raise RuntimeError(HANDOFF) from exc
    live.guard.check()
    data = result.get("state") if isinstance(result, dict) else None
    if (_identity(live) != key or not 0 <= perf_counter()-start < 2 or not isinstance(data, dict)
            or result.get("mumuSupplyTitle") != "道具补给"
            or not isinstance(data.get("config"), dict) or data["config"].get("modeId") != STANDARD):
        raise RuntimeError(HANDOFF)
    message = HANDOFF
    peer = result.get("peerSupply")
    if peer is not None:
        try:
            cards = candidates(peer)
        except ValueError as exc:
            raise RuntimeError(HANDOFF) from exc
        occupied = [c["idx"] for c in cards if c["soldOut"]]
        live.log(dict(screen="equipmentSelection",decision="supply observed",
                      result=dict(seconds=peer["seconds"],occupied=occupied,canClick=False,
                                  ids=[c["id"] for c in cards])))
        message = f"道具补给由队友决策中，已占 {len(occupied)} 格，余 {peer['seconds']} 秒。尚未验证本人确认页，请接手"
    # The list is often empty on a real six-card page. Reader hints and the
    # shared Supply.Screen node alone cannot distinguish the two shop titles.
    match = data.get("match")
    if (ready is not None and ready == _ready_key(live)
            and isinstance(data.get("equipmentOffers"), list) and isinstance(match, dict)
            and match.get("stageId") in (None, live.state.stage_id)
            and (match.get("round") is None or type(match["round"]) is int and match["round"] == key[1])):
        if ((attached is not None and attached is _after_ready(live))
                or (briefing and _briefing(live))):
            live._supply_observation = _Observation(key, message, seen_ms, start, attached)
    raise RuntimeError(message)


def _label(rows, roi):
    if len(rows) != 1:
        return None
    row = rows[0]
    if not .95 <= row.score <= 1 or not isinstance(row.text, str):
        return None
    x, y, w, h = roi
    a, b, width, height = row.box
    if not (x <= a < a + width <= x + w and y <= b < b + height <= y + h):
        return None
    return row.text.strip()


def _header(frame, roi):
    return _label(frame.rows("Bounty.MultiName0", roi=roi), roi)


def _matches_surface(cell, claimed):
    # A missed native ColorMatch on an inverted card cannot reopen its slot.
    # Require independent evidence from the blank band, frame and icon.
    if cell.shape != (242, 288, 3) or cell[16:100, 11:97].std() < 20:
        return False
    band = cell[92:109, 108:256]
    if band.std() > 16:
        return False
    white = cell.min(axis=2) > 155
    edges = (white[:5].any(axis=0).mean(), white[-5:].any(axis=0).mean(),
             white[:, :5].any(axis=1).mean(), white[:, -5:].any(axis=1).mean())
    body = cell[122:205, 10:270]
    dark = (body.max(axis=2) < 95).mean()
    if claimed:
        return 105 <= band.mean() <= 175 and max(edges) < .25 and .01 <= dark < .35
    return (8 <= band.mean() <= 65 and min(edges) >= .80 and .60 <= dark < .997
            and (cell[172:229, 55:250].min(axis=2) > 180).mean() < .10)


def _card(frame, reader, slot):
    x, y = 173 + slot % 3 * 342, 93 + slot // 3 * 297
    name, taken = f"Bounty.MultiName{slot}", f"Bounty.MultiTaken{slot}"
    box = [x+104, y+34, 180, 56]
    if frame.roi(name) != box or frame.roi(taken) != [x+108, y+92, 148, 17]:
        return None
    claimed = frame.hit(taken)
    if type(claimed) is not bool or not _matches_surface(frame.image[y:y+242, x:x+288], claimed):
        return None
    label = _label(frame.rows(name), box)
    if not label:
        return None
    items = [(key, item) for kind, key, item in reader.shop_names.get(label, ())
             if kind == "item" and not item.get("isGolden")]
    if len(items) != 1:
        return None
    key, item = items[0]
    tier = item.get("tier")
    if not isinstance(key, str) or not key.strip() or type(tier) is not int or not 1 <= tier <= 6:
        return None
    return dict(idx=slot, id=key, name=label, kind=item.get("kind"), tier=tier, soldOut=claimed)


def _standard_page(frame):
    image = frame.image
    return (getattr(image, "shape", None) == (720, 1280, 3) and image.dtype.name == "uint8"
            and frame.scene() == "equipmentSelection" and frame.hit("Supply.Screen")
            and _header(frame, [166, 20, 183, 65]) == "道具补给"
            and not any(frame.hit(k) for k in ("Recovery.Notice", "Result.EndPanel", "Scene.Obstruction",
                                               "Bounty.Screen", "Tactic.Screen", "Screen.ReturnToDecision",
                                               "Screen.PrepHud")))


def frame_result(frame, reader, state):
    """Recognize title and optional peer details on the same native frame."""
    page = _standard_page(frame)
    return dict(state=state, grid={}, mumuSupplyTitle="道具补给" if page else None,
                peerSupply=_peer(frame, reader) if page else None)


def observe(frame, reader):
    """Return a diagnostic snapshot only while another player is deciding.

    The historical MuMu frames establish neither the local player's turn banner
    nor the confirmation geometry. Never authorize input or emit any target boxes.
    """
    return _peer(frame, reader) if _standard_page(frame) else None


def _peer(frame, reader):
    if (frame.hit("Bounty.MultiTurn")
            or _header(frame, [975, 42, 107, 31]) not in ("正在决策", "正在决策…", "正在决策...")
            or _header(frame, [1207, 366, 63, 34]) != "收起"):
        return None
    remaining = seconds(frame)
    if type(remaining) is not int or not 0 < remaining <= 30:
        return None
    cards = []
    for i in range(6):
        card = _card(frame, reader, i)
        if card is None:
            return None
        cards.append(card)
    if sum(c["soldOut"] for c in cards) > 3:
        return None
    return dict(title="道具补给", turn="other", seconds=remaining, canClick=False, cards=cards)
