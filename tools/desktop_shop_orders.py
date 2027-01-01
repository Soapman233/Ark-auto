"""Suppress a second purchase of the same visible listing, scoped to one live joint turn."""
from contextlib import contextmanager
from contextvars import ContextVar

_owner = ContextVar("shop_order_owner",default=None)


def _key(live):
    st = getattr(live,"state",None)
    if not (getattr(st,"mode_id","") or "").startswith("mode_multi_"):
        return None
    return (st.game,st.round)


def _spent(live):
    saved = getattr(live,"_spent_listings",None)
    if saved and saved[0] == _key(live):
        return saved[1]
    return ()


def _listing(view, index):
    shop = (view or {}).get("self",{}).get("shop") or {}
    slots = shop.get("slots")
    if (type(index) is not int or not isinstance(slots,list) or not 0<=index<len(slots)
            or shop.get("rewardPhase") or shop.get("rewardOffer") or shop.get("rewardPending")):
        return None
    card = slots[index]
    if (isinstance(card,dict) and isinstance(card.get("id"),str) and card["id"]
            and card.get("kind") in ("chess","item")):
        return (index,card["id"])


def check(live):
    """Last check before device_action opens, including commands outside the model path."""
    spent = _spent(live)
    if not spent:
        return
    index = live.command.get("slot")
    if any(i==index for i,_ in spent):
        views = (live.observed,live.model_state,live.row.get("state"))
        offers = [_listing(view,index) for view in views]
        if (not offers[0] or offers[0] in spent or any(v!=offers[0] for v in offers)):
            raise RuntimeError("本回合已处理该货格，未核实新货，已阻止重复购买")


def order(live,view,index):
    turn = _key(live)
    if turn is None or (getattr(live,"command",None) or {}).get("name") not in ("buy","g.buy"):
        return None
    listing = _listing(view,index)
    if listing is not None:
        return (turn,listing)


def record(live,ticket,receipt):
    """Submitted and already-sold both consume an offer. Neither implies inventory receipt."""
    if not ticket or not isinstance(receipt,dict):
        return
    turn,listing = ticket
    submitted = receipt.get("submitted")
    if turn==_key(live) and (submitted is True or (submitted is False and receipt.get("reason")=="sold")):
        live._spent_listings = (turn,frozenset((*_spent(live),listing)))


def active(live):
    return bool(_spent(live))


@contextmanager
def decision(live):
    token = _owner.set(live)
    try:
        yield
    finally:
        _owner.reset(token)


def exclude(sc,view):
    live = _owner.get()
    if live is None or getattr(live,"sc",None) is not sc or not active(live):
        return []
    st = live.state
    match = view.get("match") or {}
    if ((view.get("config") or {}).get("modeId")!=st.mode_id
            or match.get("stageId")!=st.stage_id or match.get("round")!=st.round):
        return []
    return sorted(i for i,cid in _spent(live) if _listing(view,i)==(i,cid))


def beacon_policy(sc, view):
    from desktop_beacon import protected_sales, targets
    live = _owner.get()
    if live is None or getattr(live, "sc", None) is not sc:
        return [], []
    return targets(live, view), protected_sales(live, view)
