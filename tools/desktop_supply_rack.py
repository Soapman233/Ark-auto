"""Verify one supply grant against a full native scan before the ledger can infer IDs."""
from functools import wraps
from threading import Lock, get_ident


_observer = Lock()


def _strict(fn):
    @wraps(fn)
    def checked(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            # Even a native Retry must not re-enter the selection or holdings flow.
            if type(exc) is RuntimeError:
                raise
            raise RuntimeError(f"机密商店装备核对失败，停止接管（{exc}）") from exc
    return checked


def _rack(track):
    if len(track.temp) != 5:
        raise RuntimeError("装备栏缺格或已有隐藏物品")
    result = []
    for piece in track.temp:
        if piece is not None and (piece.kind != "item" or not isinstance(piece.id, str)
                                  or not track.gd.item(piece.id)):
            raise RuntimeError("装备栏包含无法核实的物品")
        result.append(None if piece is None else piece.id)
    return result


def _ledger(live, last, dirty):
    s, t = live.state, live.track
    if (type(last) is not int or last < 1 or s.holdings_round != last or s.dirty_areas != dirty
            or s.dirty_rack_slot is not None or s.pending_action is not None or s.reconnecting
            or s.pending_equipment_reward is not None or s.pending_mimic_recruit is not None
            or s.layout_step is not None or s.layout_before is not None or s.prep_round is not None
            or t.guessed or t.unpredicted or t.gift_rack_slots):
        raise RuntimeError("装备栏盘点过期或存在尚未核实的操作")
    return _rack(t)


@_strict
def before(live):
    from harness.runtime.prep_holdings import prep_read_details

    s, t = live.state, live.track
    items = _ledger(live, s.round, [])
    if s.preview_round != s.round or None not in items:
        raise RuntimeError("机密商店缺少上一轮记录或装备栏已满")
    plan, _ = prep_read_details(t, s.band_id, s.round + 1, s.round, t.deployed_chess_count())
    if "temp" in plan:
        raise RuntimeError("本轮另有装备变化，无法单独核实商店到账")
    return items


@_strict
def expected(live, prior, card_id):
    """Predict only the visible slot. Never acquire anything on the real tracker."""
    t = live.track
    items = _rack(t)
    if items != prior or None not in items:
        raise RuntimeError("装备栏已变化或无空位")
    item = t.gd.item(card_id) if isinstance(card_id, str) else None
    slot = 4 - items[::-1].index(None)
    if (not item or item.get("itemType") != "EQUIP" or item.get("isGolden") is not False
            or t._handslot("item") != slot or t._completes_item_merge(card_id)
            or t._item_fusion_partner(card_id) is not None):
        raise RuntimeError("所选装备不明确或将触发合成，不能核实单件到账")
    items[slot] = card_id
    return items


def _observed(scan, planned):
    rows = scan["temp"]
    if (not isinstance(rows, list) or len(rows) != 5 or scan.get("rackSlots") is not None
            or scan.get("boardSource") != "screen" or scan["unreadTiles"] != []
            or not isinstance(scan["board"], list) or not isinstance(scan["hand"], list)):
        raise RuntimeError("未取得完整装备栏、备战区和棋盘盘点")
    for i, (row, item) in enumerate(zip(rows, planned)):
        if (type(row["screenSlot"]) is not int or row["screenSlot"] != i
                or row.get("status") != ("empty" if item is None else "occupied")
                or row.get("id") != item or row.get("kind", "item") != "item"
                or row.get("candidateIds", []) != ([] if item is None else [item])):
            raise RuntimeError(f"装备栏第 {i+1} 格未直接确认预期物品，未写入账本")
    return [row.get("id") for row in rows]


@_strict
def reconcile(live, prior, card_id, rnd, callback):
    """Call io_holdings once. Chain the worker's diagnostics at its pre-commit boundary."""
    from harness.screen import holdings

    s, track, scene = live.state, live.track, live.observed
    key = s.game, s.mode_id, s.stage_id
    funds, cap = scene["self"]["funds"], scene["self"]["deployCap"]
    original = list(prior)
    planned = expected(live, prior, card_id)
    slot = next(i for i, (a, b) in enumerate(zip(original, planned)) if a != b)
    owner = get_ident()
    calls, observed = 0, None

    def verify(applied):
        live.guard.check()
        shop = scene["self"]["shop"]
        if (live.state is not s or live.track is not track or live.observed is not scene
                or key != (s.game, s.mode_id, s.stage_id) or type(rnd) is not int
                or s.round != rnd or s.clock_round != rnd or s.preview_round != rnd - 1
                or scene["match"]["round"] != rnd or scene["match"]["stageId"] != s.stage_id
                or type(funds) is not int or type(cap) is not int
                or scene["self"]["funds"] != funds or scene["self"]["deployCap"] != cap
                or live.facts.get("screen") != "preparation" or live.facts.get("rewardPending")
                or live.facts.get("rewardVisible") or shop.get("rewardOffer") or shop.get("rewardPending")
                or shop.get("rewardPhase") or shop.get("levelPreview") or original != prior):
            raise RuntimeError("装备盘点期间回合、整备或奖励状态发生变化")
        if applied:
            if _ledger(live, rnd, []) != planned:
                raise RuntimeError("盘点后装备栏与预期不符")
        elif _ledger(live, rnd - 1, ["temp"]) != original or live._read_plan[0] != rnd - 1:
            raise RuntimeError("装备到账前账本已变化")

    def check(target, scan, **kwargs):
        nonlocal calls, observed
        if target is not track and get_ident() != owner:
            return previous(target, scan, **kwargs)
        calls += 1
        if calls != 1 or target is not track or get_ident() != owner:
            raise RuntimeError("装备盘点重复或目标变化")
        verify(False)
        if (scan["round"] != rnd or scan["stageId"] != key[2] or scan["funds"] != funds
                or kwargs.get("deploy_cap") != cap):
            raise RuntimeError("装备盘点与本轮整备不一致")
        items = _observed(scan, planned)
        result = previous(target, scan, **kwargs)
        if (result["applied"] is True and f"temp:{slot}" in result["newPiecesAt"]
                and not any(k.startswith("temp:") for k in result["reusedIdentityAt"])):
            observed = items
        return result

    verify(False)
    if not _observer.acquire(blocking=False):
        raise RuntimeError("装备栏盘点尚未结束")
    try:
        previous = holdings.reconcile_holdings
        holdings.reconcile_holdings = check
        try:
            result = callback()
        finally:
            holdings.reconcile_holdings = previous
    finally:
        _observer.release()
    verify(True)
    if (calls != 1 or observed != planned or live.facts.get("holdingsApplied") is not True
            or live._holdings.get("boardSource") != "screen" or live._holdings.get("rackSlots") is not None
            or set(live._holdings["reads"]) != {"temp", "board", "hand"}):
        raise RuntimeError("未核实单次完整盘点及商店装备到账")
    return result, observed
