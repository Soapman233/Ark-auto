"""Read-only observer for MuMu joint 道具补给. No selection or confirmation targets."""
from time import perf_counter, time_ns
from typing import NamedTuple

from desktop_tactic_clock import seconds

STANDARD = "mode_multi_funny"
HANDOFF = "道具补给未核实本人回合，未点击，请手动接手选择并确认到账"


class _Observation(NamedTuple):
    key: tuple
    message: str
    seen_ms: int
    started: float

    def fresh(self):
        return (0 <= perf_counter() - self.started <= 8
                and 0 <= time_ns() // 1_000_000 - self.seen_ms <= 8000)


def _identity(live):
    state = live.state
    if (live.a.multi is not True or live.guard.pc or live.req.get("device") != "adb"
            or live.req.get("mode") != "joint" or live.req.get("modeId") not in (None, "", STANDARD)
            or state.mode_id != STANDARD or state.stage_id != "act3autochess_m01"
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
            or proof.key != _identity(live) or not live.report.standard_wait):
        return None
    _, _, band, session = proof.key
    doc = live.report.doc
    if (not isinstance(band, str) or not band.strip() or not session or doc.get("session") != session
            or live.req.get("start") != "jointBriefing" or live.req.get("token") != "127.0.0.1:16384"
            or doc.get("commander") != band
            or live.req.get("commander") != band or live.req.get("modeId") != STANDARD
            or doc.get("modeId") != STANDARD or doc.get("waitingBriefing") is not False
            or doc.get("start") != "jointBriefing" or not proof.fresh()):
        return None
    return proof


def handoff(live):
    """Read one diagnostic frame without entering the three-slot encoder."""
    from desktop_fastview import _supply_frame
    from desktop_mumu_supply_policy import candidates

    live._supply_observation = None
    live.guard.check()
    key = _identity(live)
    if key is None:
        raise RuntimeError(HANDOFF)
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
    # Reader.read adds this list only on equipmentSelection. It may be empty
    # even for a real six-card page. The covered HUD normally has no stage/round.
    match = data.get("match")
    if (isinstance(data.get("equipmentOffers"), list) and isinstance(match, dict)
            and match.get("stageId") in (None, live.state.stage_id)
            and (match.get("round") is None or type(match["round"]) is int and match["round"] == key[1])):
        live._supply_observation = _Observation(key, message, seen_ms, start)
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


def observe(frame, reader):
    """Return a diagnostic snapshot only while another player is deciding.

    The historical MuMu frames establish neither the local player's turn banner
    nor the confirmation geometry. Never authorize input or emit any target boxes.
    """
    image = frame.image
    if (getattr(image, "shape", None) != (720, 1280, 3) or image.dtype.name != "uint8"
            or frame.scene() != "equipmentSelection" or not frame.hit("Supply.Screen")
            or any(frame.hit(k) for k in ("Bounty.MultiTurn", "Recovery.Notice", "Result.EndPanel",
                                         "Scene.Obstruction"))
            or _header(frame, [166, 20, 183, 65]) != "道具补给"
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
