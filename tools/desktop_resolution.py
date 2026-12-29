"""Joint command selection and chained merge timing. No device access."""
from desktop_clock import PrepClock, _MERGE_BUY, _buy_class, _COLD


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


def _removal(command, own, track, unavailable):
    """Locate a deployed chess before a withdrawal or a sale, excluding summons."""
    to = command.get("to") or {}
    uid, index = command.get("uid"), to.get("idx")
    board, hand = own.get("board"), own.get("hand")
    count, cap = own.get("deployCount"), own.get("deployCap")
    if (type(uid) is not int or uid <= 0 or type(count) is not int or type(cap) is not int
            or not 0 < count <= cap <= 12
            or own.get("canReady") is not True or not isinstance(board, list)
            or not isinstance(hand, list)):
        return None
    if command.get("name") != "sell" and (to.get("area") != "hand" or type(index) is not int
            or not 0 <= index < len(hand) or hand[index] is not None):
        return None
    if track is not None:
        deployed = getattr(track, "deployed_chess_count", None)
        if not callable(deployed) or type(actual := deployed()) is not int or actual != count:
            return None
    active = [p.get("uid") for p in board if isinstance(p, dict) and p.get("kind") == "chess"]
    if (len(active) != count or not all(type(v) is int and v > 0 for v in active)
            or len(set(active)) != count or uid not in active
            or sum(isinstance(p, dict) and p.get("uid") == uid
                   for pieces in (board, hand, own.get("temp") or ()) for p in pieces) != 1):
        return None
    spare = any(isinstance(p, dict) and p.get("kind") == "chess"
                and type(p.get("uid")) is int and p["uid"] > 0 and p["uid"] not in active
                and p["uid"] not in unavailable for p in hand)
    return next(p for p in board if isinstance(p, dict) and p.get("uid") == uid), spare


def _closing_spares(view, track, rnd, piece, unavailable):
    """Count up to two fieldable reserves after a full abyss boss removal."""
    try:
        gd, own = track.gd, view["self"]
        match, side = view["match"], own["deployField"]
        board, hand, temp = own["board"], own["hand"], own["temp"]
        if (not gd.mode_id == view["config"]["modeId"] == "mode_multi_abyss"
                or match["round"] != rnd or rnd not in (gd.boss_round, gd.hidden_round)
                or side not in ("bossLeft","bossRight") or not match["stageId"]
                or not 1 < len(board) == own["deployCount"] == own["deployCap"]
                or len(hand)!=10 or len(temp)!=5
                or any(own["shop"].get(k) for k in ("rewardPhase","rewardOffer","rewardPending","levelPreview"))):
            return 0
        ledger = track.to_screen(include_overflow=True)["self"]
        held = board + [p for p in hand if p is not None]
        ids = [p["uid"] for p in held + [p for p in temp if p is not None]]
        if (any(ledger[k]!=own[k] for k in ("board","hand","temp"))
                or any(type(uid) is not int or uid<=0 for uid in ids) or len(set(ids))!=len(ids)
                or any(p["kind"]!="chess" or not gd.chess(p["id"]) for p in held)
                or any(p and p["kind"]!="item" for p in temp)):
            return 0
        from harness.planning.layout import layout_tiles, permits, piece_features
        known, tiles = layout_tiles(gd.stage(match["stageId"]),side), own["deployTiles"]
        taken = {f"{p['row']},{p['col']}" for p in board}
        if (len(taken)!=len(board) or not taken<=tiles.keys()
                or any(k not in known or known[k]!=v for k,v in tiles.items())):
            return 0
        taken.remove(f"{piece['row']},{piece['col']}")
        free = [tuple(map(int,k.split(","))) for k in tiles if k not in taken]
        count = 0
        for p in hand:
            if p and p["uid"] not in unavailable:
                spec = piece_features(gd.chess(p["id"]))
                if any(permits(tiles,spec,loc) for loc in free):
                    count += 1
                    if count == 2:
                        break
        return count
    except (KeyError, TypeError, AttributeError, ValueError, IndexError):
        return 0


class JointClock(PrepClock):
    def __init__(self, *, pc=False):
        super().__init__()
        self.pc = pc
        self.last_window = self.last_sale = self.last_roster = self.last_replacement = None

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

    def _funded_purchase(self, piece, view, track, boss):
        """Budget for an extra buy only if selling opens a new shop choice.

        A hand substitute is not a promise that the next inference will use
        it. Price each newly affordable chess from this snapshot without
        inventing future funds or advancing the clock a second time.
        """
        own = view["self"]
        funds, shop = own.get("funds"), own.get("shop") or {}
        slots = shop.get("slots")
        quote = getattr(getattr(track, "gd", None), "sell_price", None)
        if (own["deployCount"] != own["deployCap"] or type(funds) is not int or funds < 0
                or not isinstance(slots, list) or not callable(quote) or not piece.get("id")
                or any(shop.get(k) for k in ("rewardPhase","rewardPending","rewardOffer","levelPreview"))):
            return None
        offers = [(i,p) for i,p in enumerate(slots) if isinstance(p,dict) and p.get("id")
                  and p.get("kind") == "chess" and p.get("sold") is False
                  and type(p.get("price")) is int and funds < p["price"]]
        if not offers:
            return None
        credit = quote(piece["id"])
        if credit is not None and (type(credit) is not int or credit <= 0):
            return None
        result = None
        for i,p in offers:
            # A variable payout is unknown until the sell dialog is open.
            # Never assume an unknown quote makes the offer unaffordable.
            if credit is not None and funds+credit < p["price"]:
                continue
            limit = self.buy_reserve(i, view, boss=boss, track=track) or self._reserve_for("buy", boss)
            if result is None or limit > result["reserveSec"]:
                result = dict(slot=i, id=p["id"], price=p["price"], funds=funds,
                              credit=credit, reserveSec=limit)
        return result

    def _closing_leg(self, view, track, piece, unavailable, selling, first, move, previous):
        # One partial board/hand check (archived 4.111s PC / 4.344s MuMu).
        # These are stress allowances, not measured withdrawal durations.
        rnd, _, left = self._pending
        scan = 4.2 if self.pc else 4.4
        cold = (7.6 if self.pc else 6.2) if selling else (4.2 if self.pc else 3.5)
        if (first >= cold + scan or left <= round(26 + first + move, 1)
                or left > round(26 + cold + scan + (move if selling else cold + scan), 1)):
            return first, None
        spares = _closing_spares(view,track,rnd,piece,unavailable)
        if not spares:
            return first, None
        if spares==1:
            extra, source = scan, "onlySpare"
        else:
            # The parent clock bounds the sample by BOTH monotonic time and
            # the HUD decrease. Never treat a HUD correction as elapsed work.
            if not previous or previous[0]!=rnd or previous[2]<=left:
                return first, None
            source = previous[1]
            normal = {"move":4.2 if self.pc else 3.5,"sell":6.2,"sell.board":7.6,
                      "refresh":_COLD["refresh"],"buy":_COLD["buy"]}.get(source)
            if normal is None:
                return first, None
            extra = min(scan, self._last_cost.get(source,0)-normal)
        # A slow withdrawal also reprices the next FIELD as a slow move.
        # The first sale and the deployment are separate timing classes.
        bound = round(cold+extra,1)
        if bound<=first or left>round(26+bound+(move if selling else bound),1):
            return first, None
        return bound, dict(source=source,baseSec=first,extraSec=round(bound-first,1))

    def _replacement(self, command, view, track, base, boss, unavailable, previous=None):
        own = (view or {}).get("self") or {}
        found = _removal(command, own, track, unavailable)
        if not found:
            return base
        piece, spare = found
        selling = command["name"] == "sell"
        if not spare and not selling:
            return base
        floor = 26 if boss else 12
        tick = 0 if boss else 1
        cold = (4.2 if self.pc else 3.5) + tick
        move = round(max(self._reserve_for("move", boss) - floor, cold), 1)
        first = round(base - floor, 1)
        buy, purchase = 0, None
        if selling:
            # A rack rescan is already included in ordinary PC board sales.
            award = self._pending[1] == "sell+award"
            if piece.get("items") and (award or not self.pc):
                first = max(first, round((27 if award else 6.2) + 13.2, 1))
            if not award:
                purchase = self._funded_purchase(piece, view, track, boss)
            if purchase:
                buy = round(purchase["reserveSec"] - floor, 1)
            elif not spare and not award:
                # With an empty bench, allow for acquiring one card as well.
                buy = round(self._reserve_for("buy", boss) - floor, 1)
        else:
            # Both legs use the same measured move history.
            first = move = max(move, first)
        closing = None
        if boss and spare and not buy and (not selling or (not award and piece.get("items")==[])):
            first, closing = self._closing_leg(view,track,piece,unavailable,selling,first,move,previous)
            if not selling:
                move = first
        after = round(floor + buy + move + tick, 1)
        total = round(first + after, 1)
        if not selling:
            self.last_roster = dict(uid=command["uid"], count=own["deployCount"],
                                    legSec=move, hudSec=tick, reserveSec=total)
        self.last_replacement = dict(uid=command["uid"], count=own["deployCount"], cap=own["deployCap"],
                                     source="sell" if selling else "bench", spare=spare,
                                     firstSec=first, buySec=buy, moveSec=move, hudSec=tick,
                                     readySec=floor, afterSec=after, reserveSec=total)
        if purchase:
            self.last_replacement["fundedPurchase"] = purchase
        if closing:
            self.last_replacement["closing"] = closing
        return total

    def reserve(self, command, seconds, *, rnd, boss, view=None, track=None, unavailable=()):
        self.last_window = self.last_sale = self.last_roster = self.last_replacement = None
        previous = self._pending
        base = super().reserve(command, seconds, rnd=rnd, boss=boss, view=view, track=track)
        if self._pending and command.get("name") in ("move","g.move"):
            # Largest measured intervals through the next command were 3.28 s
            # on MuMu and 4.16 s on PC. Only ordinary hand-to-empty deployments
            # add two bounded observations. Never reduce the learned allowance.
            own = (view or {}).get("self") or {}
            to = command.get("to") or {}
            floor = 26 if boss else 12
            cold = 4.2 if self.pc else 3.5
            if to.get("area") == "hand":
                return self._replacement(command, view, track, base, boss, unavailable, previous)
            elif (to.get("area") == "board" and type(command.get("uid")) is int
                    and any(p and p.get("kind") == "chess" and p.get("uid") == command["uid"]
                            for p in own.get("hand") or ())):
                empty = not any((v.get("row"),v.get("col")) == (to.get("row"),to.get("col"))
                                for v in own.get("board") or ())
                if not boss and empty:
                    cold += 1
                base = max(base,round(floor+cold,1))
        if command.get("name") == "sell" and self._pending:
            if self.pc and self._pending[1] == "sell":
                base = self._sale(command, view, base, boss)
            return self._replacement(command, view, track, base, boss, unavailable, previous)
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
