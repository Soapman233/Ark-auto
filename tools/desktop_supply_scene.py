"""Read-only MuMu supply classification. Pure classify() never imports the native engine."""

BLOCKERS = (
    "Bounty.MultiTurn", "Scene.Obstruction", "Result.EndPanel", "Recovery.Notice",
    "Battle.MultiReadyWaiting", "Battle.ReadyPrompt", "Battle.CancelReadyText",
    "Battle.Active", "Battle.Settlement", "Battle.LeaderActive", "Screen.ObjectiveBanner",
    "Screen.MatchInfoPanel", "Screen.OperatorDetailsVisible", "Board.FacingCancelIcon",
    "Screen.CommandDetails", "Tactic.Screen", "Bounty.Screen", "Screen.EnemyPanel",
)
NODES = BLOCKERS + ("Supply.Screen", "Screen.PrepHud", "Screen.ReturnToDecision",
                    "Rest.Text", "Prep.ReadyText")
PEER = ("正在决策", "正在决策…", "正在决策...")


def _number(value, high):
    return value if type(value) is int and 1 <= value <= high else None


def _six(cards):
    return (type(cards) is list and len(cards) == 6
            and all(type(c) is dict and type(c.get("idx")) is int and c["idx"] == i
                    and all(type(c.get(k)) is str and c[k].strip() for k in ("id", "name"))
                    and _number(c.get("tier"), 6) and type(c.get("soldOut")) is bool
                    for i,c in enumerate(cards)))


def classify(e):
    """Consume one extract() record. No prior context, automatic role inference or output actions."""
    result = dict(state="unknown", sixGrid=False, peerPositive=False, turn="unknown",
                  round=None, roundKnown=False, returnToDecision=False, reasons=[],
                  seconds=None, prepSeconds=None, occupiedCount=None,
                  canClick=False, canReady=False, receiptVerified=False, confirmed=False)

    def finish(state, *reasons):
        return dict(result, state=state, reasons=list(reasons))

    if type(e) is not dict or e.get("client") != "mumu":
        return finish("unknown", "source")
    flags = e.get("flags")
    if type(flags) is not dict or any(type(flags.get(k)) is not bool for k in NODES):
        return finish("unknown", "incomplete_flags")
    # Round.Number may normalize unreadable question marks to round 15.
    rnd = _number(e.get("round"),14)
    back = flags["Screen.ReturnToDecision"]
    result.update(round=rnd, roundKnown=rnd is not None, returnToDecision=back)
    grid = (e.get("screen") == "equipmentSelection" and flags["Supply.Screen"]
            and e.get("title") == "道具补给" and e.get("fold") == "收起" and _six(e.get("cards")))
    if grid:
        result.update(sixGrid=True, occupiedCount=sum(c["soldOut"] for c in e["cards"]))
    blockers = [k for k in BLOCKERS if flags[k]]
    if e.get("confirmationPrompt") is not False:
        blockers.append("confirmation_or_unchecked")
    if e.get("round") is not None and rnd is None:
        blockers.append("bad_round")
    if e.get("canClick") is not False:
        blockers.append("unsafe_record")
    if back:
        return finish("return_to_decision", "Screen.ReturnToDecision", *blockers)
    if blockers:
        return finish("conflict", *blockers)
    prep = flags["Screen.PrepHud"]
    if prep and (flags["Supply.Screen"] or e.get("cards") != []
                 or any(e.get(k) is not None for k in ("peerText","title","fold","seconds"))):
        return finish("conflict", "mixed_preparation")
    if grid:
        if (flags["Rest.Text"] or flags["Prep.ReadyText"] or result["occupiedCount"] > 3
                or e.get("anchored") is not False or e.get("prepSeconds") is not None):
            return finish("conflict","incompatible_grid")
        seconds = _number(e.get("seconds"),30)
        if e.get("peerText") not in PEER or seconds is None:
            return finish("supply_unknown", "no_peer_or_timer")
        result.update(peerPositive=True, turn="other", seconds=seconds)
        return finish("peer")
    if (prep and e.get("screen") == "preparation" and flags["Rest.Text"] and flags["Prep.ReadyText"]
            and e.get("anchored") is True):
        result.update(prepSeconds=_number(e.get("prepSeconds"),215))
        return finish("preparation")
    return finish("unknown","no_complete_page")


def _prompt(frame):
    return any("确认选择" in row.text for i in range(6)
               for row in frame.rows("Bounty.MultiName0",
                   roi=[173+(i%3)*342,307+(i//3)*297,289,62]))


def review_phase(frame, snapshot):
    """Return only a conclusive display label, never turn or action evidence.

    Return-to-decision wins over any conflict. A hard blocker precludes
    even a confirmation hint, whereas a turn banner may coexist with one.
    """
    if frame.hit("Screen.ReturnToDecision"):
        return "return_to_decision"
    if snapshot.get("round") is not None and _number(snapshot["round"],14) is None:
        return "conflict"
    # Inspect the expensive obstruction group last. Its direct children
    # populate the same Frame cache used by the subsequent individual reads.
    for k in BLOCKERS:
        if k not in ("Scene.Obstruction","Screen.OperatorDetailsVisible","Bounty.MultiTurn") and frame.hit(k):
            return "conflict"
    frame.first_hit("Scene.Obstruction")
    if frame.hit("Scene.Obstruction") or frame.hit("Screen.OperatorDetailsVisible"):
        return "conflict"
    if not frame.hit("Supply.Screen") and not frame.hit("Screen.PrepHud"):
        return "conflict" if frame.hit("Bounty.MultiTurn") or _prompt(frame) else "unknown"
    return None


def extract(frame, reader, *, client, snapshot=None):
    """Use only a caller-provided offline Frame and Reader. Never request a screenshot."""
    img = frame.image
    if (client != "mumu" or getattr(img,"shape",None) != (720,1280,3)
            or getattr(getattr(img,"dtype",None),"name",None) != "uint8"):
        return {}
    import desktop_mumu_supply_view as mu
    from harness.screen.state import screen_snapshot
    from harness.screen.read import integer
    snap = screen_snapshot(frame) if snapshot is None else snapshot
    flags = {key:frame.hit(key) for key in NODES}
    # OCR on a recognition-only name node with a local override. Never run an action node.
    def text(roi):
        return mu._header(frame, roi)
    title = text([166,20,183,65])
    peer = text([975,42,107,31])
    fold = text([1207,366,63,34])
    cards, seconds, prep_seconds = [], None, None
    if flags["Supply.Screen"] and title == "道具补给":
        cards = [mu._card(frame,reader,i) for i in range(6)]
        seconds = mu.seconds(frame)
    if flags["Screen.PrepHud"]:
        prep_seconds = integer(frame.text("Screen.PrepSeconds",min_score=.95))
    check_prompt = _prompt(frame)
    return dict(client=client,screen=snap["screen"],round=snap.get("round"),anchored=snap["canReady"],
                flags=flags,title=title if title in ("道具补给","战术决策","机密商店") else None,
                fold=fold if fold=="收起" else None, peerText=peer if peer in PEER else None,
                seconds=seconds, prepSeconds=prep_seconds, cards=cards,
                confirmationPrompt=check_prompt,canClick=False)


def decode_png(data):
    """Return one normalized BGR array, matching the 062 and 063 archive pipeline."""
    from io import BytesIO
    from PIL import Image
    import numpy as np
    if type(data) is not bytes or not 0 < len(data) <= 12 * 1024 * 1024:
        raise ValueError("PNG size")
    with Image.open(BytesIO(data), formats=("PNG",)) as im:
        if (im.width*9 != im.height*16 or not 640 <= im.width <= 3840 or im.is_animated
                or im.mode not in ("RGB","RGBA") or "transparency" in im.info):
            raise ValueError("unsupported frame")
        im.verify()
    with Image.open(BytesIO(data), formats=("PNG",)) as im:
        if im.mode == "RGBA" and im.getchannel("A").getextrema() != (255,255):
            raise ValueError("non-opaque image")
        return np.array(im.convert("RGB").resize((1280,720),Image.Resampling.BILINEAR))[:,:,::-1].copy()


def infer_png(data, read_bgr, *, client):
    """read_bgr is a synchronous offline function on an in-memory image, returning extract() fields."""
    if client != "mumu":
        return classify(None)
    image = decode_png(data)
    return classify(read_bgr(image))
