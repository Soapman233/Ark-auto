"""Read-only analysis of a six-item MuMu supply page. No device or controller imports."""

from itertools import combinations


def candidates(view, previous=None):
    """Preserve screen indices and duplicate items. Never infer a free slot."""
    if (not isinstance(view, dict) or view.get("title") != "道具补给"
            or view.get("turn") != "other" or view.get("canClick") is not False
            or type(view.get("seconds")) is not int or not 0 < view["seconds"] <= 30
            or not isinstance(view.get("cards"), list) or len(view["cards"]) != 6):
        raise ValueError("缺少完整的道具补给旁观记录")
    cards = _cards(view["cards"])
    if previous is not None:
        prior = candidates(previous)
        if view["seconds"] > previous["seconds"] or any(
                dict(a,soldOut=b["soldOut"]) != b or a["soldOut"] and not b["soldOut"]
                for a,b in zip(prior,cards)):
            raise ValueError("道具列表、占用顺序或倒计时发生冲突")
    return cards


def _cards(items):
    if not isinstance(items,list) or len(items) != 6:
        raise ValueError("道具列表不完整")
    cards = []
    for i, c in enumerate(items):
        if (not isinstance(c,dict) or type(c.get("idx")) is not int or c["idx"] != i
                or not all(isinstance(c.get(k),str) and c[k].strip() for k in ("id","name"))
                or type(c.get("tier")) is not int or not 1 <= c["tier"] <= 6
                or type(c.get("soldOut")) is not bool):
            raise ValueError("道具身份、位置或占用状态不明确")
        cards.append(dict(idx=i, id=c["id"], name=c["name"], tier=c["tier"], kind="item",
                          price=0, soldOut=c["soldOut"]))
    if sum(c["soldOut"] for c in cards) > 3:
        raise ValueError("四人选择前至多有三格被占用")
    return cards


def variants(view):
    """Enumerate simulated ownerships separately from a real observation."""
    cards = candidates(view)
    for count in range(4):
        for slots in combinations(range(6), count):
            yield [dict(c, soldOut=c["idx"] in slots) for c in cards]


def evaluate(cards, prediction):
    """Audit one offline prediction. The result is never a submission request."""
    if not isinstance(prediction,dict) or not isinstance(prediction.get("action"),dict):
        raise ValueError("缺少选卡结果")
    valid = _cards(cards)
    action = prediction["action"]
    n = sum(not c["soldOut"] for c in valid)
    slot = action.get("idx")
    if (cards != valid or prediction.get("ok") is not True or type(prediction.get("count")) is not int
            or prediction["count"] != n or action.get("kind") != "card"
            or type(slot) is not int or not 0 <= slot < 6 or valid[slot]["soldOut"]):
        raise ValueError("推荐数量或格位与可选道具不一致")
    return dict(slot=slot, id=valid[slot]["id"], available=n,
                occupied=[i for i, c in enumerate(valid) if c["soldOut"]], canClick=False)
