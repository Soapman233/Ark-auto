"""Reconcile the next preparation HUD after a direct joint hand sale.

The native receipt estimates the balance. Track._sell predicts the hand as
well. Neither the estimate nor this diagnostic proves that the card left.
"""
from contextlib import contextmanager
from dataclasses import dataclass


EVENT = "hand sale observation"
_INVALID = (AttributeError, KeyError, IndexError, TypeError, ValueError)


def _number(value):
    return type(value) is int and value >= 0


def _turn(live):
    s = live.state
    epoch = getattr(live, "_desktop_ready_epoch", 0)
    if (live.req.get("mode") != "joint" or live.a.multi is not True
            or not s.mode_id.startswith("mode_multi_") or not s.stage_id or not s.band_id
            or live.clock is None or s.reconnecting or s.end_round is not None
            or not all(_number(n) for n in (epoch, s.game, s.round, s.clock_round, s.actions))
            or not s.round or s.clock_round != s.round or not s.actions):
        return None
    return epoch, s.game, s.round, s.mode_id, s.stage_id, s.band_id, s.actions


def _same_turn(view, turn):
    _, _, rnd, mode, stage, band, _ = turn
    return (view["config"]["modeId"] == mode and view["match"]["stageId"] == stage
            and type(view["match"]["round"]) is int and view["match"]["round"] == rnd
            and view["self"].get("bandId") in (None, band))


def _read(view, key):
    unread = view.get("unread")
    value = view["self"].get(key)
    if (isinstance(unread, list) and all(isinstance(x, str) for x in unread)
            and not {"self", "self."+key, "match.round"}.intersection(unread) and _number(value)):
        return value


@dataclass(frozen=True)
class _Sale:
    turn: tuple
    state: object
    reader: object
    clock: object
    row: dict
    request: object
    command_id: str
    uid: int
    slot: int
    operator: str
    funds: int | None
    price: int | None
    expected: int | None
    count: int | None
    cap: int | None


def _submitted(live, result):
    turn = _turn(live)
    if not turn:
        return None
    row, req = live.row, live._removal
    cid, cmd, view = row["commandId"], row["command"], row["state"]
    slot, uid, rnd = result["handSlot"], cmd["uid"], live.state.round
    if (row.get("decision") != "prep" or row.get("error") or not isinstance(cid, str) or not cid.strip()
            or cmd.get("name") not in ("sell", "g.sell") or cmd != live.command
            or not _number(uid) or uid == 0 or not _number(slot) or slot >= 10
            or req.receipt is not result or getattr(req, "_hand_sale_started", False) is not True
            or req.loc.get("area") != "hand" or req.loc["piece"] is not req.piece
            or type(req.loc["idx"]) is not int or req.loc["idx"] != slot
            or type(req.piece.uid) is not int or req.piece.uid != uid or req.piece.kind != "chess"
            or not isinstance(req.piece.id, str) or not req.piece.id or not req.name or req.name != result["name"]
            or req.stage != live.state.stage_id or not _same_turn(view, turn)
            or not all(type(r) is int and r == rnd for r in
                       (row["round"], req.rnd, result["before"]["round"], result["after"]["round"]))):
        return None
    own = view["self"]
    hand = own["hand"]
    if (not isinstance(hand, list) or len(hand) != 10 or type(hand[slot]["uid"]) is not int
            or hand[slot]["uid"] != uid or hand[slot]["kind"] != "chess" or hand[slot]["id"] != req.piece.id
            or sum(p["uid"] == uid for area in ("hand", "board", "temp")
                   for p in own[area] if p is not None) != 1):
        return None
    funds, price, total = result["before"].get("funds"), result.get("price"), result["after"].get("funds")
    if not _number(funds) or funds != _read(view, "funds"):
        funds = None
    if not _number(price):
        price = None
    if funds is None or price is None or not _number(total) or total != funds + price:
        total = None
    return _Sale(turn, live.state, live.reader, live.clock, row, req, cid, uid, slot, req.piece.id,
                 funds, price, total, _read(view, "deployCount"), _read(view, "deployCap"))


def submitted(live, result):
    """Call after a successful native _receipt. Supersede any earlier observation."""
    if getattr(live, "_pending_hand_sale", None) is not None:
        live._pending_hand_sale = None
    if (not isinstance(result, dict) or "handSlot" not in result or result.get("estimated") is not True
            or result.get("submitted", True) is not True or "row" in result or "col" in result):
        return
    try:
        pending = _submitted(live, result)
    except _INVALID:
        return
    if pending is not None:
        live._pending_hand_sale = pending


def _observation(live, sale, previous, previous_frame):
    view = live.observed
    bound, frame = live.reader.preparation_frame
    if (live.state is not sale.state or live.reader is not sale.reader or live.clock is not sale.clock
            or _turn(live) != sale.turn or live.row is not sale.row or live._removal is not sale.request
            or live.row["commandId"] != sale.command_id or live.command != live.row["command"]
            or type(live.command["uid"]) is not int or live.command["uid"] != sale.uid
            or live.command["name"] not in ("sell", "g.sell")
            or view is previous or bound is not view or frame is None or frame is previous_frame
            or not _same_turn(view, sale.turn) or live.facts.get("screen") != "preparation"):
        return None
    cash, count, cap = (_read(view, key) for key in ("funds", "deployCount", "deployCap"))
    money_ok = cash == sale.expected if cash is not None and sale.expected is not None else None
    count_ok = None
    if (sale.count is not None and count is not None and cap is not None and 0 < cap == sale.cap <= 12
            and count <= cap and sale.count <= cap):
        count_ok = count == sale.count
    checks = (money_ok, count_ok)
    status = "conflict" if False in checks else "unknown" if None in checks else "consistent"
    return dict(sourceCommandId=sale.command_id, uid=sale.uid, handSlot=sale.slot, id=sale.operator,
                estimated=True, removalVerified=False, status=status, fundsBefore=sale.funds,
                price=sale.price, estimatedFunds=sale.expected, observedFunds=cash, fundsMatch=money_ok,
                deployedBefore=sale.count, observedDeployed=count, deployedMatch=count_ok)


def _review(live, sale, result):
    # Use the normal dirty-inventory route, including its existing deadline
    # and full-field Ready checks. Never re-dispatch the original sale.
    if live.state is not sale.state or live.state.game != sale.turn[1]:
        return
    areas = ("hand","board") if result and result["deployedMatch"] is False else ("hand",)
    live._sale_recheck = (live.state.game, areas)
    live.mark_holdings_dirty(*areas)
    live.save()


def require_clear(live):
    check = getattr(live,"_sale_recheck",None)
    if check is not None and check[0] == live.state.game:
        raise RuntimeError("售后手牌尚未核实，已阻止继续操作，请核对余额和手牌")


def reconciled(live, view, result):
    check = getattr(live,"_sale_recheck",None)
    if check is None:
        return
    game,areas = check
    s = live.state
    if game != s.game:
        live._sale_recheck = None
        return
    if (view is live.observed and view["match"]["round"] == s.round == s.holdings_round
            and live.facts.get("holdingsApplied") is True and not s.dirty_areas
            and result.get("applied",True) is True and isinstance(result.get("reads"),dict)
            and set(areas).issubset(result["reads"])):
        live._sale_recheck = None


@contextmanager
def observe(live, entry):
    """Consume the ticket even on interrupted reads. Do not issue or retry a read."""
    sale = getattr(live, "_pending_hand_sale", None)
    if sale is None:
        yield
        return
    live._pending_hand_sale = None
    previous = getattr(live, "observed", None)
    pair = getattr(sale.reader, "preparation_frame", None)
    previous_frame = pair[1] if isinstance(pair, tuple) and len(pair) == 2 else None
    try:
        yield
    except Exception:
        _review(live,sale,None)
        raise
    if entry != "Screen.ReadPreparation":
        _review(live,sale,None)
        return
    try:
        result = _observation(live, sale, previous, previous_frame)
    except _INVALID:
        result = None
    if result is None or result["status"]!="consistent":
        _review(live,sale,result)
    if result is not None:
        live.log(dict(screen="preparation", round=sale.turn[2], decision=EVENT, result=result))
