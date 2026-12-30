"""Guard a last-copy AlphaArk sale or withdrawal at the desktop command boundary.

This is a desktop rule, never a prediction. AlphaArk v0.3.0 adds END first
for every non-offer economy decision (training/econ/full/cands.mjs), and
bridge/alpha_ark.mjs retains it. Its Python plan_end keeps the deployed
roster and returns no economy operations. No device calls are made here.
"""
from collections import Counter
from functools import lru_cache
from math import isfinite
from time import perf_counter


STYLES = frozenset(("leithanien", "court"))
JOINT_STYLES = frozenset(("xiexu", "sargon", "vision", "siracusa", "kjerag",
                          "ursus", "precision", "assist", "victoria", "iberia", "yan"))
SOURCE = "core-guard"


def _name(chess, piece):
    if not piece or piece.get("kind") != "chess":
        return None
    return (chess.get(piece.get("id")) or {}).get("name")


def _variant(chess, piece):
    """Return a catalog pair and its rank. A shop tier or sale price cannot distinguish variants."""
    if not piece or piece.get("kind") != "chess":
        return None
    cid = piece.get("id")
    data = chess.get(cid) or {}
    base, elite, golden = data.get("baseId"), data.get("goldenId"), data.get("isGolden")
    if (not isinstance(base, str) or not base or not isinstance(elite, str) or not elite
            or base == elite or type(golden) is not bool or cid != (elite if golden else base)):
        return None
    return (base, elite), golden


def _downgraded(chess, old, new):
    """Only a known elite read back as its normal counterpart is a rank conflict."""
    prior = _variant(chess, old)
    return bool(prior and prior[1] and _variant(chess, new) == (prior[0], False))


def _unique_uid(piece, board, hand):
    uid = piece.get("uid")
    return (type(uid) is int and uid > 0
            and sum(p.get("uid") == uid for p in [*board.values(), *hand] if p) == 1)


@lru_cache(maxsize=1)
def _rescan_catalog():
    """Reuse the same immutable newsim data already loaded by Live."""
    from harness.catalog import NEWSIM_CATALOG, load
    return load(NEWSIM_CATALOG)


@lru_cache(maxsize=128)
def _summon_limit(cid, tid):
    from harness.core.track import Track
    gd = _rescan_catalog()
    if cid not in ((gd.token(tid) or {}).get("owners") or ()):
        return 0
    return dict(Track(gd)._placeable_tokens(cid)).get(tid, 0)


def _rescan_items_match(old, new):
    """A new tracker ID after a rank change does not inherit equipped items."""
    items = old.get("items")
    if items == new.get("items"):
        return True
    if new.get("items") != [] or not isinstance(items, list) or not 1 <= len(items) <= 2:
        return False
    from harness.core.execution import equipment_execution
    gd = _rescan_catalog()
    return all((item := gd.item(i)) and equipment_execution(item).attaches for i in items)


def _joint_downgrades(changed, board, hand, chess, style):
    """Match balanced swaps across both areas without pairing local tracker IDs."""
    lost = [a for a, _ in changed if a]
    found = [b for _, b in changed if b]
    if not lost or len(lost) != len(found):
        return {}
    def family(p):
        variant = _variant(chess, p)
        return (variant[0], _name(chess, p)) if variant else None
    counts = Counter(map(family, lost))
    if None in counts or counts != Counter(map(family, found)):
        return {}
    conflicts = {}
    for key in counts:
        _, name = key
        if name not in style["core"]:
            continue
        prior = [p for p in lost if family(p) == key]
        normal = [p for p in found if family(p) == key and not _variant(chess, p)[1]]
        # Only a net loss of elites is evidence. Unchanged slots never
        # participate, and an equal-rank swap cannot produce a conflict.
        if len(normal) <= sum(not _variant(chess, p)[1] for p in prior):
            continue
        if all(_unique_uid(q, board, hand) and all(_rescan_items_match(p, q) for p in prior)
               for q in normal):
            conflicts.update((q["uid"], name) for q in normal)
    return conflicts


def _without_moves(changed, board, hand):
    """Cancel only intact moves from this tracker, keeping unmatched ends."""
    sources = {p["uid"]: p for p, _ in changed if p}
    moved = set()
    for _, p in changed:
        if not p or not _unique_uid(p, board, hand):
            continue
        prior = sources.get(p["uid"])
        if (prior and prior["kind"] == p["kind"] and prior["id"] == p["id"]
                and prior.get("items") == p.get("items")):
            moved.add(p["uid"])
    result = []
    for a, b in changed:
        if a and a["uid"] in moved:
            a = None
        if b and b.get("uid") in moved:
            b = None
        if a or b:
            result.append((a, b))
    return result


def _without_summons(changed, old, board, hand, chess):
    """Ignore only ledger-backed changes of an independently owned summon."""
    def token(p):
        return p and p.get("kind") == "token"

    ids = {p.get("id") for pair in changed for p in pair if token(p)}
    if not ids:
        return changed
    previous = [p for p in [*old["board"].values(), *old["hand"]] if p]
    current = [p for p in [*board.values(), *hand] if p]
    for units in (previous, current):
        uids = [p.get("uid") for p in units]
        if any(type(i) is not int or i <= 0 for i in uids) or len(set(uids)) != len(uids):
            return []
    for tid in ids:
        if not isinstance(tid, str) or not tid:
            return []
        owner = stack = None
        for units, field in ((previous, old["board"]), (current, board)):
            # The ledger can retain an old owner even with several possible
            # owners, or rebind to a reserve. Neither proves continuity.
            possible = [p for p in units if p.get("kind") == "chess"
                        and tid in ((chess.get(p.get("id")) or {}).get("tokens") or ())]
            if len(possible) != 1 or possible[0] not in field.values():
                return []
            p = possible[0]
            identity = p["uid"], p["id"], p.get("items")
            if owner is not None and owner != identity:
                return []
            owner = identity
            matches = [q for q in units if token(q) and q.get("id") == tid]
            if not matches:
                continue
            q = matches[0]
            count, ref = q.get("count"), q.get("ownerUid")
            if (len(matches) != 1 or q.get("items") or type(ref) is not int or ref != p["uid"]
                    or type(count) is not int or not 0 < count <= _summon_limit(p["id"], tid)
                    or stack is not None and stack != (q["uid"], count)):
                return []
            stack = q["uid"], count
    # Never discard a chess endpoint of a mixed move. Only a matching
    # ledger identity elsewhere may account for that operator.
    result = []
    for a, b in changed:
        if token(a) or token(b):
            for p, other in ((a, current), (b, previous)):
                if p and not token(p) and not any(
                        q["uid"] == p["uid"] and q["kind"] == p["kind"] == "chess"
                        and q["id"] == p["id"] and q.get("items") == p.get("items") for q in other):
                    return []
            a, b = None if token(a) else a, None if token(b) else b
        if a or b:
            result.append((a, b))
    return result


def _slot_conflicts(changed, old, board, hand, chess, style):
    """Local evidence from a recovery scan on the same live Track.

    _record_conflicts brackets reconcile_holdings without an intervening
    transaction. Track._new allocates increasing UIDs. Only consider a
    newly allocated occupant of the same slot, a single lost elite or
    a balanced pair of reassigned reserve copies.
    """
    changed = _without_summons(changed, old, board, hand, chess)
    if not changed or any(not _variant(chess, p) for pair in changed for p in pair if p):
        return {}
    previous = [p.get("uid") for p in [*old["board"].values(), *old["hand"]] if p]
    if any(type(i) is not int or i <= 0 for i in previous) or len(set(previous)) != len(previous):
        return {}
    highest = max(previous)
    remaining = _without_moves(changed, board, hand)
    # Keep one-sided changes in both counts. In particular two identical
    # movers may both receive new UIDs, so neither is a proven replacement.
    lost = Counter(a["id"] for a, _ in remaining if a)
    found = Counter(b["id"] for _, b in remaining if b)
    arrivals = {}
    for a, b in remaining:
        if not a:
            arrivals.setdefault(b["id"], []).append(b)
    conflicts = {}
    for a, b in remaining:
        if not a:
            continue
        name = _name(chess, a)
        if not b:
            # With the old slot empty, either of two fresh ordinary copies
            # may be the missing elite. Never include a known stationary spare.
            (base, elite), golden = _variant(chess, a)
            candidates = arrivals.get(base, ())
            if (not golden or name not in style["core"] or found[elite]
                    or found[base] != len(candidates)
                    or len(candidates) not in (1, 2)):
                continue
            sources = [a]
            if lost[elite] + lost[base] != 1:
                # A different card can also disappear or change on a failed
                # sale scan, preventing a whole-roster match. Keep the same
                # two-for-two rank check local to vacated reserve slots.
                if (lost[elite] + lost[base] != 2 or len(candidates) != 2
                        or any(q not in hand for q in candidates)):
                    continue
                sources = [p for p, q in remaining if p and not q
                           and p["id"] in (base, elite) and p in old["hand"]]
                if len(sources) != 2:
                    continue
            if all(_unique_uid(q, board, hand) and q["uid"] > highest
                   and _downgraded(chess, a, q) and all(_rescan_items_match(p, q) for p in sources)
                   for q in candidates):
                conflicts.update((q["uid"], name) for q in candidates)
            continue
        if (name not in style["core"] or not _unique_uid(b, board, hand) or b["uid"] <= highest
                or not _rescan_items_match(a, b)):
            continue
        if _downgraded(chess, a, b):
            # An extra new ordinary copy does not clear a same-slot loss.
            # Only mark the occupant of that slot, not every namesake.
            missing = lost[a["id"]] - found[a["id"]]
            gained = found[b["id"]] - lost[b["id"]]
            if missing > 0 and (gained == missing or (gained > missing and not lost[b["id"]])):
                conflicts[b["uid"]] = name
        elif ((a.get("items") or len(remaining) == 1 < len(changed))
              and b.get("items") == [] and _name(chess, b) != name
              and not any(lost[cid] for cid in _variant(chess, b)[0])):
            # A returned item alone proves neither a sale nor a replacement.
            # Exclude an incoming move/merge and an intact equal or better copy.
            if not any(_name(chess, p) == name and not _downgraded(chess, a, p)
                       for p in [*board.values(), *hand]):
                conflicts[b["uid"]] = name
    return conflicts


def _joint_rescan_conflict(old, now, board, chess, style, mode):
    """Resolve recovery discrepancies across the two holding areas."""
    from harness.core.modes import MULTI_MODES
    prior, current = old["hand"], now["hand"]
    if (mode not in MULTI_MODES or style.get("status") != "rules"
            or len(prior) != 10 or len(current) != 10):
        return {}

    def identity(p):
        if p and p.get("kind") == "token":
            return ("token", p.get("id"), p.get("uid"), p.get("ownerUid"), p.get("count"), p.get("items"))
        return (p.get("kind"), p.get("id"), p.get("items")) if p else None

    field = [(old["board"].get(k), board.get(k)) for k in old["board"].keys() | board.keys()
             if identity(old["board"].get(k)) != identity(board.get(k))]
    reserve = [(a, b) for a, b in zip(prior, current) if identity(a) != identity(b)]
    if field or len(reserve) != 1:
        changed = field + reserve
        if len(changed) > 1 and (len(board) > 1 or board.keys() == old["board"].keys()):
            balanced = _joint_downgrades(changed, board, current, chess, style)
            if balanced:
                return balanced
        return _slot_conflicts(changed, old, board, current, chess, style)
    a, b = reserve[0]
    name, observed = _name(chess, a), _name(chess, b)
    if (not name or name not in style["core"] or not observed
            or not _unique_uid(b, board, current)):
        return {}
    # Only the new UID can be the target of the next sale.
    if observed == name:
        return {b["uid"]: name} if _downgraded(chess, a, b) and _rescan_items_match(a, b) else {}
    if a.get("items") != b.get("items"):
        return _slot_conflicts(reserve, old, board, current, chess, style)
    # An ordinary namesake cannot account for the missing elite copy.
    if any(_name(chess, p) == name and not _downgraded(chess, a, p) for p in [*board.values(), *current]):
        return {}
    return {b["uid"]: name}


def reconnect_conflicts(checkpoint, view, chess, style):
    """Map new UIDs to possibly lost cores after a verified same-game attach.

    The caller owns match provenance. Numeric UIDs are local to each tracker.
    Compare the same round. Joint rescans may also isolate a single elite
    read back as its normal variant in a previously empty slot.
    Never rewrite a piece or a command.
    """
    state, old = checkpoint["state"], checkpoint["track"]
    now, match = view["self"], view["match"]
    if style.get("id") not in STYLES:
        # The additional presets have a removal guard only in joint games.
        # Do not infer a supported mode from a prefix or from the new view.
        from harness.core.modes import MULTI_MODES
        if (style.get("id") not in JOINT_STYLES or style.get("status") != "rules"
                or state.get("mode_id") not in MULTI_MODES):
            return {}
    if (state.get("round") != match.get("round")
            or not state.get("stage_id") or state["stage_id"] != match.get("stageId")
            or state.get("mode_id") != view["config"].get("modeId")
            or state.get("band_id") != now.get("bandId")):
        return {}
    def hand(cards):
        return Counter(p["id"] for p in cards if p)
    board = {f"{p['row']},{p['col']}": p for p in now["board"] if p}
    if not board or len(board) != len(now["board"]):
        return {}
    if len(board) != len(old["board"]):
        # The HUD count excludes summons. Never relax the operator count.
        deployed = sum(p.get("kind") == "chess" for p in board.values())
        if not deployed or deployed != sum(p.get("kind") == "chess" for p in old["board"].values()):
            return {}
    if len(board) == 1 or board.keys() != old["board"].keys() or hand(old["hand"]) != hand(now["hand"]):
        return _joint_rescan_conflict(old, now, board, chess, style, state.get("mode_id"))
    changed = [(old["board"][key], p) for key, p in board.items()
               if old["board"][key]["id"] != p["id"]]
    if len(changed) != 1:
        return _joint_rescan_conflict(old, now, board, chess, style, state.get("mode_id")) if changed else {}
    prior, current = changed[0]
    name = _name(chess, prior)
    if (name in style["core"] and name == _name(chess, current)
            and _downgraded(chess, prior, current) and _rescan_items_match(prior, current)
            and _unique_uid(current, board, now["hand"])):
        return {current["uid"]: name}
    if (name in style["core"] and current.get("kind") == "chess"
            and name != _name(chess, current) and type(current.get("uid")) is int):
        return {current["uid"]: name}
    return {}


def _joint_skillful_pair(live, own, uid, active, available_hand):
    """One or two Court cores can carry an enhanced, two-operator aura.

    Require a golden core, visible layers, and no way to keep the aura with
    the current hand. The ordinary full-board/command checks still apply.
    """
    from harness.core.bond_derive import derive_bonds
    state, gd = live.state, live.gd
    bond = "skillfulShip"
    if (not live.a.multi or live.req.get("mode") != "joint" or live.style.get("id") != "court"
            or live.style.get("main") != bond or not state.mode_id.startswith("mode_multi_")
            or gd.mode_id != state.mode_id or state.band_id != live.style["commander"]
            or own.get("bandId") != state.band_id or live.req.get("modeId") not in (None, "", state.mode_id)
            or live.req.get("commander") not in (None, "", state.band_id)
            or state.holdings_round != state.round or state.clock_round != state.round
            or live.row["state"] != live.model_state or live.req.get("finishLayoutOnly")
            or getattr(live, "_ready_attempt", None) == (state.game, state.round)
            or any(live.facts.get(k) for k in ("rewardVisible", "rewardPending", "equipmentReward",
                                                "levelPreview", "ending", "upgradePending", "mimic"))):
        return False
    target = next(p for p in own["board"] if p["uid"] == uid)
    spec = gd.bond(bond)
    layers, threshold = active.get("layers"), spec["bb"]["power_bond_stack_cnt"]
    if (gd.is_golden(target["id"]) is not True or bond not in gd.chess(target["id"])["bonds"]
            or spec.get("thresholds") != [2] or type(threshold) is not int or threshold <= 0
            or type(layers) is not int or layers < threshold or active.get("layerReadFailed")
            or type(active.get("count")) is not int or active["count"] != 2
            or type(active.get("tier")) is not int or active["tier"] != 1):
        return False
    hud = live.observed["self"]
    visible = [b for b in hud["bonds"] or [] if b and b.get("bondId") == bond]
    if (len(visible) != 1 or visible[0].get("layerReadFailed")
            or type(visible[0].get("layers")) is not int or visible[0]["layers"] != layers
            or (visible[0].get("active") is not None and visible[0]["active"] is not True)
            or hud.get("bandId") not in (None, state.band_id)
            or hud.get("canReady") is not True or hud["shop"].get("levelPreview")
            or own["shop"].get("levelPreview")):
        return False
    for key in ("count", "tier"):
        if visible[0].get(key) is not None and (type(visible[0][key]) is not int or visible[0][key] != active[key]):
            return False
    # Even if every available operator were fielded instead, the remaining distinct
    # bond members must be insufficient. This also includes item-granted bonds.
    available = [p for p in own["board"] + available_hand if p and p["uid"] != uid]
    return not any(b["bondId"] == bond and b["active"] for b in derive_bonds(available, gd))


def _formed(style, board, chess, bonds):
    # Mirror the 11 non-layout predicates in preset-formation.mjs. The
    # caller includes the hand in the membership list for vision.
    def on(bond, count=0):
        b = bonds.get(bond)
        return b and b["active"] is True and b["count"] >= count
    if not on(style["main"]):
        return False
    names = {_name(chess, p) for p in board}
    cores = len(names.intersection(style["core"]))
    sid = style["id"]
    if sid == "xiexu":
        return on("kjeragShip") and "角峰" in names and cores >= 2
    if sid == "sargon":
        return on("swiftShip") and cores >= 2 and bool({"鸿雪","佩佩"} & names)
    if sid in ("vision", "yan"):
        return cores >= 2
    if sid == "siracusa":
        return len(names & {"拉普兰德","复奏","奥斯塔"}) >= 2
    if sid == "kjerag":
        return cores >= 2 and bool(names & {"角峰","雪猎"})
    if sid == "ursus":
        return on("kjeragShip") and cores >= 2
    if sid == "precision":
        return on("siracusaShip") and "伺夜" in names
    if sid == "assist":
        return on("skillfulShip") and "帕拉斯" in names
    if sid == "victoria":
        return (on("victoriaShip",6) and "涤火杰西卡" in names and on("steadShip",2)
                and on("skillfulShip",2) and (on("swiftShip",2) or on("arcaneShip",2)))
    if sid == "iberia":
        return on("arcaneShip") and "棘刺" in names
    return False


def _locked_twin(live, own, uid, name, withdrawn):
    """A just-benched exact copy cannot refill its namesake this turn."""
    if (live.style["id"]!="xiexu" or live.state.mode_id!="mode_multi_abyss"
            or own.get("bandId")!="band_bond" or name!="角峰"
            or live.command!=dict(name="sell",uid=uid)
            or len(own["board"])!=own["deployCount"] or own["deployCount"]!=own["deployCap"]):
        return False
    window=live.row.get("replacementWindow") or {}
    if (window.get("source")!="sell" or window.get("spare") is not False
            or not all(type(window.get(k)) is int and window[k]==v for k,v in (
                ("uid",uid),("count",own["deployCount"]),("cap",own["deployCap"])))):
        return False
    copies=[p for p in own["hand"] if p is not None]
    target=[p for p in own["board"] if p.get("uid")==uid]
    if len(copies)!=1 or len(target)!=1:
        return False
    q=copies[0]
    if (q.get("kind")!="chess" or q.get("items")!=[] or q["id"]!=target[0]["id"]
            or type(q.get("uid")) is not int or q["uid"]<=0
            or any(p["uid"]==q["uid"] for p in own["board"])
            or not _variant(live.gd.raw["chess"],q)):
        return False
    if withdrawn is None:
        if live.backend.turn!=(live.state.game,live.state.round):
            return False
        withdrawn=live.backend.benched
    if not isinstance(withdrawn,set) or q["uid"] not in withdrawn:
        return False
    from harness.core.bond_derive import can_derive_bonds, derive_bonds
    hand=own["hand"]
    for board in (own["board"],[p for p in own["board"] if p["uid"]!=uid]):
        if (not can_derive_bonds(board,hand,live.gd)
                or derive_bonds(board,live.gd,hand)!=derive_bonds(board,live.gd,[None]*len(hand))):
            return False
    return True


def _joint_loss(live, own, uid, name, conflicts, *, withdrawn=None):
    """Only stop a late, otherwise irreversible removal from a formed roster.

    No spare pieces, open slots or inferred alternatives. AlphaArk excludes
    the withdrawn UID from fielding for the rest of this preparation.
    The common end/ready checks and receipt path are still mandatory.
    """
    from harness.core.bond_derive import can_derive_bonds, derive_bonds
    bench = live.command.get("name") == "move"
    if (not live.a.multi or conflicts
            or (bench and live.command != dict(name="move",uid=uid,dir="RIGHT",to=dict(area="hand",idx=0)))
            or (not bench and live.command != dict(name="sell",uid=uid))
            or live.gd.mode_id!=live.state.mode_id or not 10<=live.state.round<=15
            or type(own["funds"]) is not int or not 0<=own["funds"]<=2
            or any(own["temp"]) or not name
            or (any(own["hand"]) and not _locked_twin(live,own,uid,name,withdrawn))):
        return
    board, chess = own["board"], live.gd.raw["chess"]
    if (not can_derive_bonds(board, own["hand"], live.gd)
            or any(p.get("items") for p in board)
            or sum(_name(chess,p)==name for p in board)!=1
            or not any(p.get("uid")==uid and _name(chess,p)==name for p in board)):
        return
    def active(cards, hand):
        return {b["bondId"]: b for b in derive_bonds(cards, live.gd, hand) if b["active"]}
    before=active(board,own["hand"])
    seen=[b for b in own["bonds"] if b and b.get("active")]
    if (len(seen)!=len(before) or any(b.get("layerReadFailed") or b.get("active") is not True
            or type(b.get("count")) is not int or type(b.get("tier")) is not int for b in seen)
            or {b["bondId"]:(b.get("tier"),b.get("count")) for b in seen}
            != {k:(b["tier"],b["count"]) for k,b in before.items()}):
        return
    main=next((b for b in seen if b["bondId"]==live.style["main"]),None)
    if (not main or type(main.get("layers")) is not int or main["layers"]<=0
            or not _formed(live.style,board,chess,before)):
        return
    rest=[p for p in board if p["uid"]!=uid]
    reserve = [p for p in board if p["uid"] == uid] if bench else []
    members = rest + reserve if live.style["id"] == "vision" else rest
    if not _formed(live.style,members,chess,active(rest,reserve)):
        # A required bond may depend on a member outside the named core.
        # Apply exactly the same no-spares and unchanged-roster checks.
        return "jointFormationLoss" if name in live.style["core"] else "jointBondLoss"


def _loss(live, own, uid, name, conflicts):
    """Protect a complete set or a verified main-bond tier, never a transit card."""
    from harness.core.bond_derive import can_derive_bonds, derive_bonds
    if live.style["id"] in JOINT_STYLES:
        return _joint_loss(live, own, uid, name, conflicts)
    core, main = set(live.style["core"]), live.style["main"]
    board, hand, chess = own["board"], own["hand"], live.gd.raw["chess"]
    target = next((p for p in board if p["uid"] == uid), None)
    if len(core) != 4 or name not in core or target is None:
        return
    members = {_name(chess, p) for p in board if p["uid"] not in conflicts} & core
    original = _variant(chess, target)
    available_hand = hand
    benched = getattr(getattr(live, "backend", None), "benched", None)
    if (isinstance(benched, set) and benched and live.a.multi and live.req.get("mode") == "joint"
            and live.backend.turn == (live.state.game, live.state.round)):
        # FIELD excludes this UID for the turn. Keep other copies and the actual
        # hand intact for bond derivation, including any item-granted bonds.
        excluded = {i for i in benched if type(i) is int and i > 0}
        available_hand = [p for p in hand if not p or p["uid"] not in excluded or _name(chess, p) != name]
    for piece in board + available_hand:
        if (not piece or piece["uid"] == uid or piece["uid"] in conflicts
                or _name(chess, piece) != name):
            continue
        spare = _variant(chess, piece)
        if original and spare and original[0] == spare[0] and (not original[1] or spare[1]):
            return
    active = [b for b in own["bonds"] if b and b.get("bondId") == main]
    if len(active) != 1 or active[0].get("active") is not True:
        return
    if not can_derive_bonds(board, hand, live.gd):
        return
    if len(members) < 3 and (conflicts or not _joint_skillful_pair(live, own, uid, active[0], available_hand)):
        return

    def tier(cards):
        return next((b["tier"] for b in derive_bonds(cards, live.gd, hand)
                     if b["bondId"] == main), 0)

    before = tier(board)
    if before < 1 or before != active[0].get("tier"):
        return
    if tier([p for p in board if p["uid"] != uid]) < before:
        return "mainTierLoss"
    # The recorded N18 R11 sale would split a complete four-core roster,
    # even though the main bond would remain active with three members.
    if members == core:
        return "completeCoreLoss"


class _Ineligible(Exception):
    pass


def _require(condition, reason):
    if not condition:
        raise _Ineligible(reason)


def _verify_summons(live, board, summons):
    """A tracked reserve summon is neither a spare operator nor an empty slot."""
    _require(live.a.multi and live.gd.mode_id == live.state.mode_id
             and getattr(live.state, "pending_upgrade_round", None) is None
             and getattr(live.state, "pending_opening", None) is None, "未确认联合模拟整备状态")
    owners = {p["uid"]: p for p in board}
    seen = set()
    for token in summons:
        owner, tid, count = token.get("ownerUid"), token.get("id"), token.get("count")
        _require(type(owner) is int and owner in owners and type(count) is int and count > 0
                 and not token.get("items") and (owner, tid) not in seen, "召唤物归属或数量不明")
        # Use the tracker's variant-specific talent/skill and placement limits.
        allowed = dict(live.track._placeable_tokens(owners[owner]["id"]))
        _require(count <= allowed.get(tid, 0), "召唤物与场上干员不符")
        seen.add((owner, tid))


def _checked_roster(live, view):
    """Require the full current field, the HUD and the overflow-inclusive ledger to agree."""
    state, row = live.state, live.row
    rnd, own, observed = state.round, view["self"], live.observed
    mode, stage = state.mode_id, state.stage_id
    _require(type(rnd) is int and rnd >= 1 and state.prep_round == rnd
             and row.get("round") == rnd and stage and mode
             and mode.startswith("mode_multi_" if live.a.multi else "mode_single_")
             and live.facts.get("screen") == "preparation"
             and not any(getattr(state, key, None) for key in (
                 "dirty_areas", "pending_action", "pending_equipment_reward", "pending_mimic_recruit",
                 "pending_upgrade_round", "pending_opening", "reconnecting", "shop_level_uncertain",
                 "layout_before", "layout_step", "end_round")),
             "整备阶段或追踪状态不可靠")
    cap = own.get("deployCap")
    _require(type(cap) is int and 0 < cap <= 12 and len(own["board"]) == cap
             and cap == live.track.deployed_chess_count()
             and type(own.get("funds")) is int and own["funds"] >= 0
             and own.get("canReady") is True, "未满编或无法就绪")
    for snapshot in (view, observed):
        public, seat = snapshot["match"], snapshot["self"]
        shop = seat["shop"]
        _require(public.get("round") == rnd and public.get("stageId") == stage
                 and snapshot["config"].get("modeId") == mode and seat.get("funds") == own["funds"]
                 and seat.get("canReady") is not False and seat.get("deployCount") == cap
                 and seat.get("deployCap") == cap and shop.get("level") == own["shop"]["level"]
                 and not (shop.get("rewardPhase") or shop.get("rewardPending") or shop.get("rewardOffer")),
                 "画面与当前对局不一致或仍有招募")
    ledger = live.track.to_screen(include_overflow=True)["self"]
    _require(len(own["hand"]) == 10 and len(own["temp"]) == 5
             and all(not p or p["kind"] == "item" for p in own["temp"])
             and all(ledger[k] == own[k] for k in ("board", "hand", "temp")),
             "存在溢出或账本不同步")
    held = [p for p in own["board"] + own["hand"] if p]
    ids = [p["uid"] for p in held + [p for p in own["temp"] if p]]
    summons = [p for p in own["hand"] if p and p.get("kind") == "token"]
    _require(all(p.get("kind") == "chess" for p in own["board"])
             and all(p.get("kind") in ("chess", "token") and p.get("id") for p in held)
             and all(type(i) is int and i > 0 for i in ids) and len(ids) == len(set(ids)),
             "干员身份或 UID 不确定")
    if summons:
        _verify_summons(live, own["board"], summons)
    tiles = {f"{p['row']},{p['col']}" for p in own["board"]}
    _require(len(tiles) == cap, "场上格位冲突")
    return tiles, cap, summons, set(ids)


def _tracked_mover(piece, roster):
    if not piece:
        return True
    other = roster.get(piece["uid"])
    return other is not None and all(piece.get(k) == other.get(k)
                                     for k in ("kind", "id", "items", "ownerUid", "count"))


def _follow_reserve_sale(live):
    """A failed sale or purchase can trigger a second recovery scan.

    Bind the old reserve to that one unsubmitted request. Reconciliation
    assigns fresh IDs when two matching pieces move at once.
    """
    pending = getattr(live, "_core_sale_scan", None)
    if pending:
        live._core_sale_scan = None
    origins = getattr(live, "_reserve_origins", None)
    if (not origins or not getattr(live, "core_conflicts", None)
            or live.req.get("mode") != "joint" or not live.a.multi
            or live.row.get("decision") != "prep" or "result" in live.row):
        return
    state = live.state
    turn = state.game, state.round
    key = (*turn, state.stage_id, state.mode_id, state.band_id, getattr(state, "actions", None))
    sale = getattr(live, "_desktop_recovery", None) == turn
    shop = (*turn, "shop_confirmation") in getattr(live, "_recovery_attempts", ())
    cmd = live.command.get("name")
    arm = (cmd == "sell" and not sale) or (cmd == "buy" and not shop)
    if not pending and not arm:
        return
    own = live.track.to_screen(include_overflow=True)["self"]
    hand = own["hand"]
    if len(hand) != 10:
        return
    held = {p["uid"]: p for p in own["board"] + hand if p}
    verified = False
    if pending:
        tracker, previous, operation, uid, before, known = pending
        if operation == "sell" and sale:
            request = getattr(live, "_removal", None)
            verified = (request and not hasattr(request, "receipt")
                        and request.rnd == state.round and request.stage == state.stage_id
                        and request.piece.uid == uid and request.loc.get("area") == "hand"
                        and request.loc.get("piece") is request.piece)
        elif operation == "buy" and shop:
            selected = getattr(live, "_unconfirmed_card", None)
            verified = (selected and selected[:2] == turn and selected[3] == uid
                        and not getattr(live, "_shop_rescan", None))
    if (verified and tracker is live.track and key == previous
            and live.facts.get("holdingsApplied") is True and not state.dirty_areas
            and state.holdings_round == state.round):
        for i, old in enumerate(before):
            if not old or old["uid"] in held:
                continue
            name = live.core_conflicts.get(old["uid"])
            origin = (tracker, state.game, state.mode_id, state.band_id, name)
            if name not in live.style["core"] or origins.get(old["uid"]) != origin:
                continue
            for j, piece in enumerate(hand):
                if (not piece or piece["kind"] != "chess" or piece["uid"] in known
                        or piece["uid"] in live.core_conflicts):
                    continue
                # A new identity in the disputed slot remains disputed.
                # A known mover (including an owned summon) can occupy the
                # old slot or vacate the new one. Do not follow a fresh elite.
                if i != j:
                    chess = live.gd.raw["chess"]
                    variant = _variant(chess, piece)
                    if (not _tracked_mover(hand[i], known) or not _tracked_mover(before[j], held)
                            or not variant or variant[1] or _name(chess, piece) != name
                            or piece["uid"] <= max(known) or not _rescan_items_match(old, piece)):
                        continue
                live.core_conflicts[piece["uid"]] = name
                origins[piece["uid"]] = origin
    if arm:
        uid = live.command.get("uid" if cmd == "sell" else "slot")
        if type(uid) is int and (cmd == "buy" or any(p and p["uid"] == uid for p in hand)):
            live._core_sale_scan = (live.track, key, cmd, uid, hand, held)


def _current_conflicts(live, view, conflicts):
    """A vanished UID cannot veto protection of an unrelated, newly verified formation."""
    state = live.state
    origins = getattr(live, "_reserve_origins", None)
    if (not origins or not live.a.multi or live.req.get("mode") != "joint" or view != live.model_state
            or live.gd.mode_id != state.mode_id or live.row.get("clockUnverified")
            or getattr(state, "holdings_round", None) != state.round or state.clock_round != state.round
            or not state.band_id or view["self"].get("bandId") != state.band_id
            or live.observed["self"].get("bandId") not in (None, state.band_id)
            or live.backend.turn != (state.game, state.round) or live.facts.get("holdingsApplied") is False
            or any(live.facts.get(k) for k in ("rewardVisible", "rewardPending", "equipmentReward",
                                               "levelPreview", "ending", "upgradePending", "mimic"))):
        return conflicts
    _, _, _, present = _checked_roster(live, view)
    own = view["self"]
    if (any(not _name(live.gd.raw["chess"], p) for p in own["board"] + own["hand"]
            if p and p["kind"] == "chess") or any(p and not p.get("id") for p in own["temp"])):
        return conflicts
    # An unresolved identity can move from hand to field. Never expire it by
    # elapsed rounds, slot index or name, only by absence from the whole roster.
    expired = {uid for uid, name in conflicts.items() if uid not in present and uid in origins
               and origins[uid][0] is live.track
               and origins[uid][1:] == (state.game, state.mode_id, state.band_id, name)}
    if not expired:
        return conflicts
    live._reserve_origins = {k:v for k,v in origins.items() if k not in expired}
    live.core_conflicts = {k:v for k,v in conflicts.items() if k not in expired}
    return live.core_conflicts


def _finish(live, view, uid, *, bench, force_ready):
    state, row = live.state, live.row
    rnd, own, observed = state.round, view["self"], live.observed
    tiles, cap, summons, _ = _checked_roster(live, view)
    model = row["alphaArk"]
    _require(model.get("ok") is True and type(model["action"]["uid"]) is int
             and type(model.get("count")) is int and model["count"] >= 2
             and row.get("commandId") and row.get("command") == live.command
             and live.backend.capabilities.adapter == "alpha-ark"
             and live.backend.turn == (state.game, rnd),
             "原始候选或底模计数不匹配")
    if bench:
        # AlphaArk sets benched during inference, so an actual withdrawal
        # prevents this operator from returning for the rest of the round.
        target = model["action"]["to"]
        _require(None in own["hand"] and type(target["idx"]) is int
                 and model["action"] == dict(kind="bench", uid=uid, to=dict(area="hand", idx=own["hand"].index(None)))
                 and isinstance(live.backend.benched, set) and uid in live.backend.benched
                 and uid not in live.backend.fielded, "撤下目标或手牌位置已变化")
    else:
        _require(model["action"] == dict(kind="sell", uid=uid)
                 and type(live.backend.counts.get("sells")) is int and live.backend.counts["sells"] > 0,
                 "出售目标或底模计数不匹配")
    from harness.adapters.alpha import decode
    code, command = decode(model["action"], own)
    _require(code == live.action == row.get("actionId") and command == live.command, "核心卡操作已变化")
    # sidecar.mjs tail can sell a piece to free a full hand. Direct ready
    # bypasses that path, as does the existing joint clock override.
    # A reserve summon can be redeployed by the end-layout planner. Keep the
    # verified board untouched and use only the native direct-ready command.
    layout = (not force_ready and not summons and None in own["hand"] and tiles <= (own.get("deployTiles") or {}).keys()
              and all(p.get("dir") in ("LEFT", "RIGHT", "UP", "DOWN") for p in own["board"]))
    if live.a.multi:
        clock, deadline = getattr(live, "clock", None), live.prep_deadline()
        _require(clock is not None and not row.get("clockUnverified")
                 and type(deadline) in (float, int) and isfinite(deadline), "联合剩余时间不明")
        seconds = deadline - perf_counter()
        boss = rnd in (live.gd.boss_round, live.gd.hidden_round)
        _require(seconds > 0, "整备时间已到")
        layout = layout and seconds > max(clock.layout_reserve(cap, boss=boss), row.get("reserveSec", 0))
    if not layout:
        _require(observed["self"].get("canReady") is True, "未直接确认就绪条件")
        return None, {"name": "ready"}
    return decode({"kind": "end"}, own)


def _prior_guard(live, rnd):
    """Never replay a layout or a Ready input after a missing receipt."""
    prior = getattr(live, "_core_guard", None)
    if not prior:
        return False
    _require(prior["game"] == live.state.game and prior["mode"] == live.state.mode_id
             and type(prior["round"]) is int and prior["round"] <= rnd, "保护记录无法复核")
    if prior["id"] == live.row["commandId"]:
        raise ValueError("已保护指令不可重复执行")
    if prior["round"] == rnd:
        if (prior["status"] != "rescanned" or prior["stage"] != live.state.stage_id
                or getattr(live, "_ready_attempt", None) == (live.state.game, rnd)):
            raise ValueError("本回合已保护核心，未重复执行就绪或移除操作")
        return True
    # A previous round's missing confirmation is not a permanent opt-out.
    # A new, independently verified full board may go straight to Ready.
    return prior["status"] != "confirmed"


def protect_core(live, *, conflicts=None):
    """Call once after all command selection, before execution.

    False leaves the original decision untouched. Conflicts and attempts
    to resubmit a protected action in the same round stop before input.
    """
    row, cmd = live.row, live.command
    if conflicts is None:
        _follow_reserve_sale(live)
    bench = cmd.get("name") == "move" and isinstance(cmd.get("to"), dict) and cmd["to"].get("area") == "hand"
    if ((cmd.get("name") != "sell" and not bench) or row.get("decision") != "prep" or "result" in row
            or row.get("decisionSource") or getattr(live, "pending_trial", None)
            or live.req.get("mode") not in ("solo", "joint")
            or (live.style.get("id") not in STYLES and
                (live.req.get("mode")!="joint" or live.style.get("id") not in JOINT_STYLES))
            or live.style.get("status") != "rules"):
        return False
    uid = cmd.get("uid")
    local = conflicts is None
    if conflicts is None:
        conflicts = getattr(live, "core_conflicts", None) or {}
    if type(uid) is int and conflicts.get(uid) in live.style.get("core", ()):
        raise ValueError("重接前后干员身份冲突，已拦截移除，请核对" + conflicts[uid])
    try:
        rnd, view = live.state.round, row["state"]
        own = view["self"]
        cards = [p for p in own["board"] + own["hand"] if p]
        target = [p for p in cards if p.get("uid") == uid]
        _require(type(uid) is int and len(target) == 1, "出售目标不唯一")
        if local and conflicts:
            conflicts = _current_conflicts(live, view, conflicts)
        name = _name(live.gd.raw["chess"], target[0])
        reason = _loss(live, own, uid, name, conflicts)
        direct = False
        if not reason and rnd == 15 and live.req["mode"] == "joint":
            from desktop_final_guard import loss, ready_only
            direct = ready_only(row)
            if loss(live, view, uid, name, conflicts, direct=direct):
                reason = "finalFormationLoss"
        if not reason:
            return False
        _require(live.a.multi == (live.req["mode"] == "joint"), "对局模式变化")
        force_ready = _prior_guard(live, rnd) or direct or getattr(live, "facing_pending", False)
        code, replacement = _finish(live, view, uid, bench=bench, force_ready=force_ready)
    except (_Ineligible, KeyError, IndexError, AttributeError, TypeError, StopIteration):
        return False
    live.guard.check()
    action = "ready" if code is None else live.policy_action_name(code)
    live.replace_command(SOURCE, replacement, code, action)
    live.model_state = view
    # Undo only the prediction that was replaced, even if Ready times out.
    if bench:
        live.backend.benched.remove(uid)
    else:
        live.backend.counts["sells"] -= 1
    if getattr(live, "clock", None) is not None:
        live.clock.clear_pending()
    live._core_guard = dict(game=live.state.game, mode=live.state.mode_id, stage=live.state.stage_id,
                            round=rnd, id=row["commandId"], uid=uid, name=name, reason=reason, action=action,
                            board=sorted(p["uid"] for p in own["board"]), status="pending")
    row["coreGuard"] = dict(uid=uid, name=name, reason=reason, status="pending")
    if reason == "finalFormationLoss":
        row["priorFormationId"] = live._formed_last[3]
    return True


def _ready_proof(ready, guard):
    if (not isinstance(ready, dict) or ready.get("submitted") is not True or ready.get("alreadyTracked")
            or type(ready.get("startedRound")) is not int or ready["startedRound"] != guard["round"]):
        return False
    if not guard["mode"].startswith("mode_multi_"):
        return True
    from desktop_ready import SIGNALS
    proof = ready.get("readyProof")
    if (not isinstance(proof, dict) or type(proof.get("round")) is not int or proof["round"] != guard["round"]
            or proof.get("signal") not in SIGNALS or type(proof.get("clicks")) is not int or proof["clicks"] != 1
            or type(proof.get("confirmedPrompt")) is not bool):
        return False
    if "roundSource" not in proof:
        return True
    return (proof["roundSource"] == "leaderTransition" and proof["signal"] == "Battle.LeaderActive"
            and proof["round"] in (14, 15) and type(proof.get("leaderSeconds")) is int
            and 0 < proof["leaderSeconds"] <= 180 and type(proof.get("transitionMs")) is int
            and 0 < proof["transitionMs"] <= 2500)


def _roster_proof(result, guard):
    roster, sidecar = result.get("rosterUids"), result.get("sidecar")
    if (not isinstance(sidecar, dict) or sidecar.get("ops") != [] or result.get("rosterSource") != "alpha-ark"
            or not isinstance(roster, list) or not all(type(i) is int for i in roster)
            or sorted(roster) != guard["board"]):
        return False
    layout = result.get("layout")
    if not isinstance(layout, dict):
        return False
    if layout.get("skipped") == "clock":
        return layout.get("actions") == [] and "board" not in layout
    board = layout.get("board")
    return (layout.get("stageId") == guard["stage"] and type(layout.get("round")) is int
            and layout["round"] == guard["round"] and isinstance(board, list)
            and all(isinstance(p, dict) and type(p.get("uid")) is int for p in board)
            and sorted(p["uid"] for p in board) == guard["board"])


def observe_core_guard(live, row):
    """Only the matching ready receipt can confirm the replacement once."""
    guard = getattr(live, "_core_guard", None)
    if not guard or guard["status"] != "pending":
        return False
    if row.get("decision") in ("stop", "match end", "prep recovery", "ready unverified"):
        guard["status"] = "interrupted"
        report = row.get("result")
        # Only the confirmed, input-free redecision path permits another
        # proposal this round. A failed Ready is never retried here.
        if (row["decision"] == "prep recovery" and row.get("round") == guard["round"]
                and guard["action"] == "end" and isinstance(report, dict)
                and report.get("reason") == "layout_picker_missing" and report.get("inputReplayed") is False
                and report.get("continuation") == "redecide" and "ready" not in report
                and getattr(live, "_desktop_recovery", None) == (guard["game"], guard["round"])):
            scan = report.get("scan")
            if (isinstance(scan, dict) and scan.get("boardSource") == "screen"
                    and isinstance(scan.get("reads"), (dict, list, tuple))
                    and len(scan["reads"]) == 3 and all(area in scan["reads"] for area in ("board", "hand", "temp"))):
                guard["status"] = "rescanned"
        return False
    if row.get("commandId") != guard["id"] or "result" not in row:
        return False
    result = row.get("result")
    valid = False
    if isinstance(result, dict):
        direct = guard["action"] == "ready"
        ready = result if direct else result.get("ready")
        valid = (row.get("decision") == "prep" and row.get("decisionSource") == SOURCE
                 and row.get("command") == {"name": guard["action"]} and type(row.get("round")) is int
                 and row["round"] == guard["round"] and _ready_proof(ready, guard)
                 and (not any(k in result for k in ("sidecar", "rosterUids", "layout", "ready")) if direct
                      else _roster_proof(result, guard))
                 and not any(result.get(k) for k in ("makeRoom", "tail", "overflow", "removed")))
    guard["status"] = "confirmed" if valid else "unverified"
    row["coreGuard"] = dict(uid=guard["uid"], name=guard["name"], reason=guard["reason"], status=guard["status"])
    return valid
