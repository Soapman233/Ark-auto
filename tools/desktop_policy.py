"""Conservative, visible-shop preferences for the desktop controller.

These functions have no device or model dependencies. They never open a shop,
propose a new expense, or replace a non-buy command with a buy.
"""


def blocked_main(style, bonds, disabled):
    """A disabled add-on still has carriers from other bonds in the pool."""
    key = style.get("main")
    return key in (disabled or ()) and (bonds.get(key) or {}).get("isCore") is True


def prefer_core(style, command, view, observed, chess, *, sold_bases=(), seconds=None):
    """Return the index of a same-cost, visible core replacement, or None.

    Compare both the current observation and the tracked state. ArkHarness
    verifies the chosen card, cost and round once more before the purchase.
    """
    if style.get("status") != "rules" or command.get("name") != "buy":
        return
    if seconds is not None and seconds <= 20:
        return
    current = view["match"].get("round")
    if not current or current != observed["match"].get("round"):
        return
    own, actual = view["self"], observed["self"]
    hand, funds = own.get("hand"), actual.get("funds")
    if (not isinstance(hand, list) or len(hand) > 10 or (len(hand) == 10 and all(hand))
            or type(funds) is not int or funds != own.get("funds")):
        return
    shop, seen = own["shop"], actual["shop"]
    if any(s.get("rewardPhase") is not False or s.get("rewardOffer") or s.get("rewardPending")
           for s in (shop, seen)):
        return
    slots = shop.get("slots") or []
    visible = seen.get("slots") or []
    idx = command.get("slot")
    if type(idx) is not int or not 0 <= idx < len(slots) <= 10 or len(slots) != len(visible):
        return

    def card(i):
        slot, ui = slots[i] or {}, visible[i] or {}
        if (slot.get("kind") != "chess" or not slot.get("id") or slot.get("sold") is not False
                or type(slot.get("price")) is not int or not 0 < slot["price"] <= funds
                or any(slot[k] != ui.get(k) for k in ("kind", "id", "sold", "price"))):
            return {}
        return chess.get(slot["id"]) or {}

    names = style["core"]
    original = card(idx)
    if not original or original.get("name") in names or original.get("isGolden"):
        return
    held = [(chess.get(p.get("id")) or {}) for p in hand + (own.get("board") or []) if p]
    # Leave likely upgrades and copies of deployed operators to the model.
    if any(c.get("name") == original.get("name") for c in held):
        return
    golden = {c.get("name") for c in held if c.get("isGolden")}
    choices = []
    for i, slot in enumerate(slots):
        if i == idx or not slot or slot.get("price") != slots[idx]["price"]:
            continue
        rec = card(i)
        name = rec.get("name")
        if (name in names and name not in golden and not rec.get("isGolden")
                and (rec.get("baseId") or slot["id"]) not in sold_bases):
            choices.append((names.index(name), i))
    if choices:
        return min(choices)[1]


def should_ready(command, seconds, *, deployed, can_ready, boss):
    """Prioritize ready over shopping when the joint preparation clock is low."""
    if seconds is None or not deployed or not can_ready or command["name"] == "ready":
        return False
    if command["name"] == "move" and (command.get("to") or {}).get("area") == "board" and seconds > 8:
        return False
    return seconds <= (26 if boss else 12)
