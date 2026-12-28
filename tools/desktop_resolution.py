"""Joint command selection and chained merge timing. No device access."""
from desktop_clock import PrepClock, _MERGE_BUY, _buy_class


def merge_window(index, view, track, category):
    if category not in (_MERGE_BUY, "buy+bonus") or not isinstance(view, dict):
        return None
    own = view.get("self") or {}
    if own.get("bandId") != "band_bonus" or type(index) is not int:
        return None
    shop = own.get("shop") or {}
    slots, level = shop.get("slots"), shop.get("level")
    if (type(level) is not int or level < 1 or not isinstance(slots, list)
            or not 0 <= index < len(slots)):
        return None
    slot = slots[index]
    if (not isinstance(slot, dict) or slot.get("sold") is not False
            or slot.get("kind") != "chess" or not slot.get("id")):
        return None
    gd = track.gd
    rule = getattr(gd, "raw", {}).get("config", {}).get("economy", {}).get("rewardOffer", {})
    tier = min(level + rule.get("tierOffset", 1), rule.get("maxTier", 6))
    if category == _MERGE_BUY:
        # Two bonus offers can form the two-copy operator even with no
        # matching pieces on the board before purchase.
        disabled = (view.get("match") or {}).get("disabledBonds") or ()
        if tier != 2 or "miraShip" in disabled or "miraShip" in (getattr(gd, "mode_inactive_bonds", None) or ()):
            return None
        reason, base, cost = "twoCopies", 27, 32.9
    else:
        main = gd.base_id_of(slot["id"])
        ready = set()
        for area in ("board", "hand", "temp"):
            for piece in own.get(area) or ():
                if not isinstance(piece, dict) or piece.get("kind") != "chess":
                    continue
                cid = piece.get("id")
                if not cid or gd.tier_of(cid) != tier:
                    continue
                other = gd.base_id_of(cid)
                if other != main and other not in ready and track._completes_chess_merge(cid):
                    ready.add(other)
            if len(ready) >= 2:
                break
        if len(ready) < 2:
            return None
        reason, base, cost = "twoPairs", 38.8, 44.7
    return dict(slot=index, reason=reason, tier=tier, base=base, price=cost)


def _full_board_with_substitute(command, own, track):
    """Check only what is visible before withdrawal. The next choice is unknown."""
    to = command.get("to") or {}
    uid, index = command.get("uid"), to.get("idx")
    board, hand = own.get("board"), own.get("hand")
    count, cap = own.get("deployCount"), own.get("deployCap")
    if (to.get("area") != "hand" or type(uid) is not int or type(index) is not int
            or type(count) is not int or type(cap) is not int or count != cap or count <= 0
            or own.get("canReady") is not True or not isinstance(board, list)
            or not isinstance(hand, list) or not 0 <= index < len(hand) or hand[index] is not None):
        return False
    if track is not None:
        deployed = getattr(track, "deployed_chess_count", None)
        if not callable(deployed) or type(actual := deployed()) is not int or actual != count:
            return False
    active = [p.get("uid") for p in board if isinstance(p, dict) and p.get("kind") == "chess"]
    if (len(active) != count or not all(type(v) is int for v in active)
            or len(set(active)) != count or uid not in active
            or any(isinstance(p, dict) and p.get("uid") == uid for p in hand)):
        return False
    return any(isinstance(p, dict) and p.get("kind") == "chess"
               and type(p.get("uid")) is int and p["uid"] not in active for p in hand)


class JointClock(PrepClock):
    def __init__(self, *, pc=False):
        super().__init__()
        self.pc = pc
        self.last_window = self.last_sale = self.last_roster = None

    def _sale(self, command, view, reserve, boss):
        # Cold limits include the next decision, not just the sale animation.
        # Seven archived PC hand sales (one with an unexpected fresh scan)
        # and three board sales. Keep the bridge's larger reward budget.
        own = (view or {}).get("self") or {}
        uid = command.get("uid")
        sources = [(k,p) for k in ("hand","board") for p in own.get(k) or ()
                   if isinstance(p,dict) and p.get("uid")==uid]
        if len(sources)!=1 or type(uid) is not int or sources[0][1].get("kind")!="chess":
            return reserve
        area, piece = sources[0]
        equipped = bool(piece.get("items"))
        cost = 12.9 if area == "hand" else 7.6
        if equipped:
            # Returning items to the rack marks it dirty. Reserve the observed
            # 13.137 s p95 for a refresh separately from ordinary sale timing.
            cost = round((8.2 if area=="hand" else 7.6)+13.2,1)
        key = "sell."+area+(".rack" if equipped else "")
        rnd, _, seconds = self._pending
        self._pending = (rnd, key, seconds)
        reserve = max(reserve,self._reserve_for(key,boss),round(cost+(26 if boss else 12),1))
        self.last_sale = dict(uid=uid, area=area, rack=equipped, costSec=cost, reserveSec=reserve)
        return reserve

    def reserve(self, command, seconds, *, rnd, boss, view=None, track=None):
        self.last_window = self.last_sale = self.last_roster = None
        base = super().reserve(command, seconds, rnd=rnd, boss=boss, view=view, track=track)
        if self._pending and command.get("name") in ("move","g.move"):
            # Largest measured intervals through the next command were 3.28 s
            # on MuMu and 4.16 s on PC. Only ordinary hand-to-empty deployments
            # add two bounded observations. Never reduce the learned allowance.
            own = (view or {}).get("self") or {}
            to = command.get("to") or {}
            floor = 26 if boss else 12
            cold = 4.2 if self.pc else 3.5
            if _full_board_with_substitute(command, own, track):
                # Both legs feed the same move history. Budget the slower leg
                # twice and leave one HUD tick for the ordinary deployment check.
                leg = round(max(base - floor, cold if boss else cold + 1), 1)
                tick = 0 if boss else 1
                base = round(floor + 2 * leg + tick, 1)
                self.last_roster = dict(uid=command["uid"], count=own["deployCount"],
                                        legSec=leg, hudSec=tick, reserveSec=base)
            elif (to.get("area") == "board" and type(command.get("uid")) is int
                    and any(p and p.get("kind") == "chess" and p.get("uid") == command["uid"]
                            for p in own.get("hand") or ())):
                empty = not any((v.get("row"),v.get("col")) == (to.get("row"),to.get("col"))
                                for v in own.get("board") or ())
                if not boss and empty:
                    cold += 1
                base = max(base,round(floor+cold,1))
        if self.pc and self._pending and self._pending[1]=="sell":
            return self._sale(command, view, base, boss)
        if command.get("name") == "buy" and self._pending and track is not None:
            window = merge_window(command.get("slot"), view, track, self._pending[1])
            if window:
                base = max(base, round(window["price"] + (26 if boss else 12), 1))
                self.last_window = dict(window, reserveSec=base)
        return base

    def buy_reserve(self, index, view, *, boss, track):
        category = _buy_class(index, view, track)
        if not category:
            return None
        base = self._reserve_for(category, boss)
        window = merge_window(index, view, track, category)
        return max(base, round(window["price"] + (26 if boss else 12), 1)) if window else base


PENDING_MESSAGE = "指令选择尚未确认，请手动完成后重新读取本局"


def has_draft(view, rnd, mode):
    if not isinstance(view, dict) or type(rnd) is not int or rnd < 1:
        return False
    match = view.get("match") or {}
    config = view.get("config") or {}
    if type(match.get("round")) is not int or match.get("round") != rnd or (mode and config.get("modeId") != mode):
        return False
    own = view.get("self") or {}
    return bool(own.get("commandDrafts") or own.get("commandDraft"))


def ensure_clear(session):
    state = getattr(session, "state", None)
    pending = getattr(state, "pending_equipment_reward", None)
    facts = getattr(session, "facts", None)
    if ((isinstance(pending, dict) and pending.get("kind") == "command")
            or (isinstance(facts, dict) and facts.get("rewardKind") == "command")
            or any(has_draft(getattr(session, attr, None), getattr(state, "round", None),
                             getattr(state, "mode_id", None)) for attr in ("observed", "model_state"))):
        raise RuntimeError(PENDING_MESSAGE)
