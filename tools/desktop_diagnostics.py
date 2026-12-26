"""Explain desktop shopping choices without changing the purchase policy."""

def unavailable_core(style, rules, disabled):
    """Missing from normal stock only. Rewards and existing holdings still count."""
    available = {rules.gd.chess(key)["name"] for key in rules.pool_initial(list(disabled or ()))}
    return [name for name in style.get("core", ()) if name not in available]


def purchase_summary(style, row, chess):
    """Explain a receipt from the logged pre-action state, without proposing input.

    A visible card is not proof a switch was safe: the log omits the independent
    observation and the worker may have applied time/round/dirty-state guards.
    """
    own = (row.get("state") or {}).get("self") or {}
    command = row.get("command") or {}
    proposed = row.get("proposedCommand") or command
    result = row.get("result") if isinstance(row.get("result"), dict) else {}
    slots = (own.get("shop") or {}).get("slots") or []
    names = style.get("core") or ()

    def unit(card):
        return (chess.get((card or {}).get("id")) or {}).get("name")

    offers = [(unit(p), p.get("price")) for p in slots
              if p and p.get("kind") == "chess" and p.get("sold") is False]
    cores = [(name, price) for name, price in offers if name in names]
    summary = dict(style=style.get("id"), visibleCore=list(dict.fromkeys(n for n, _ in cores)),
                   kind="idle", coreSold=None)
    if command.get("name") == "sell" and result.get("name") in names:
        summary.update(kind="sold_core", coreSold=result["name"])
    if proposed.get("name") != "buy":
        return summary
    index = proposed.get("slot")
    original = (slots[index] or {}) if type(index) is int and 0 <= index < len(slots) else {}
    if row.get("decisionSource") == "style" and result.get("submitted") is True:
        summary["kind"] = "switched"
    elif original.get("kind") == "item":
        summary["kind"] = "item"
    elif original.get("kind") != "chess" or original.get("sold") is not False:
        summary["kind"] = "unknown"
    elif unit(original) in names:
        summary["kind"] = "original_core"
    elif not cores:
        summary["kind"] = "no_core"
    elif any(type(price) is not int for _, price in cores) or type(original.get("price")) is not int:
        summary["kind"] = "unknown"
    elif all(price != original["price"] for _, price in cores):
        summary["kind"] = "no_same_cost"
    else:
        summary["kind"] = "other_guard"
    return summary
