"""Passive evidence for one joint preparation decision.

Never run a recognizer, infer a missing score, or supply policy input here.
Only the callback which returned this observation may provide its scores.
"""
from math import isfinite
from time import perf_counter

from desktop_sale_evidence import _clean, _observe, _single


def _unique(result, node):
    if (result is None or result.name != node or result.hit is not True
            or len(result.filtered_results) != 1 or len(result.all_results) != 1):
        return None
    return result.filtered_results[0]


def _ocr(result, node, expected):
    if (expected is None or _unique(result, node) is None or str(result.algorithm) != "OCR"):
        return None
    return _single(result.filtered_results, str(expected))


def _key(view):
    match, own = view["match"], view["self"]
    shop = own["shop"]
    if (type(match["round"]) is not int or type(shop["level"]) is not int
            or own["funds"] is not None and type(own["funds"]) is not int
            or shop.get("rewardPhase") is not False or shop.get("rewardOffer") or shop.get("rewardPending")
            or shop.get("levelPreview") or not isinstance(shop.get("slots"), list)
            or not 1 <= len(shop["slots"]) <= 6):
        return None
    for card in shop["slots"]:
        if card is not None and (not isinstance(card, dict)
                or card.get("sold") is not None and type(card["sold"]) is not bool
                or card.get("price") is not None and type(card["price"]) is not int
                or card.get("kind") is not None and card["kind"] not in ("chess", "item")
                or card.get("id") is not None and not isinstance(card["id"], str)):
            return None
    return (view["config"]["modeId"], match["round"], match["stageId"], own["funds"], shop["level"],
            tuple(tuple((s or {}).get(k) for k in ("kind", "id", "price", "sold")) for s in shop["slots"]))


def _conflict(reader, position, kind, key):
    """An item prediction in a chess position can have a very high score."""
    if kind not in ("chess", "item") or position.get("kind") != kind:
        return "positionKind"
    if not key or reader.offer_kinds.get(key) != kind:
        return "catalogKind"
    row = reader.shop_catalog.get(kind, {}).get(key)
    name = _clean(row["name"]) if row and row.get("name") else None
    choices = reader.offer_names.get(name, ()) if name else ()
    if len(choices) != 1 or choices[0] != (key, row):
        return "catalogIdentity"
    return None


def _identity(reader, card, raw, children):
    key = card.get("id")
    if not key or card.get("sold") is not False:
        return None, None
    hits = [child for child in children if child.hit is True]
    if len(hits) != 1:
        return None, None
    child = hits[0]
    hit = _unique(child, child.name)
    if hit is None:
        return None, None
    if child.name == "Shop.Face" and raw.get("source") == "model":
        ids = reader.face_keys.get(hit.label, ())
        score = raw.get("confidence")
        if (len(ids) == 1 and ids[0] == key and type(score) in (int, float)
                and isfinite(score) and 0 <= score <= 1 and score == hit.score):
            return child.name, float(score)
    if child.name == "Screen.ShopCardName" and raw.get("source") == "ocr":
        name = reader.shop_catalog[card["kind"]][key]["name"]
        score = _ocr(child, child.name, name)
        if score is not None and raw.get("text") == hit.text.strip():
            return child.name, score
    return None, None


class Capture:
    """Local to one read_screen invocation. Native objects never enter a row."""

    def __init__(self, live):
        self.live = live
        self.reader = live.reader
        self.device = live.req.get("device")
        self.calls = 0
        self.sample = None

    def read(self, original, frame, seconds):
        self.calls += 1
        self.sample = None
        image = getattr(frame, "image", None)
        context = getattr(frame, "context", None)
        if self.calls != 1 or image is None or context is None:
            return original(frame)
        started = perf_counter()
        cells = {}
        fixed = []
        identity_roi = None

        def record(result, name, pixels, override=None, **kw):
            nonlocal identity_roi
            if name == "Shop.CardIdentity":
                identity_roi = None
            if pixels is not image or not isinstance(override, dict):
                return
            if name == "Shop.CardIdentity":
                roi = override["Screen.ShopCardName"]["roi"]
                value = result.best_result.sub_results
                identity_roi = tuple(roi)
            elif name in ("Screen.ShopSold", "Screen.ShopCardPrice"):
                roi = override[name]["roi"]
                value = result
            else:
                return
            cells.setdefault((name, tuple(roi)), []).append(value)

        # A paid slot can bypass price OCR entirely. Only record a rule result
        # actually returned between this card's identity and slot callbacks.
        def rule(result, kind, key, mode):
            fixed.append((identity_roi, kind, key, mode, result))

        def finish(card, current, position, *, paid_mode=None, **kw):
            nonlocal identity_roi
            try:
                if (current is not frame or not paid_mode or len(fixed) != 1
                        or not isinstance(card, dict) or card.get("sold") is not False):
                    return
                roi, kind, key, mode, price = fixed[0]
                if (roi is None or roi != identity_roi or roi != tuple(position["nameROI"])
                        or mode is not paid_mode or type(price) is not int or price < 0
                        or (kind, key, price) != (card["kind"], card["id"], card["price"])):
                    return
                cells.setdefault(("Reader.fixed_shop_price", roi), []).append(
                    (mode, position["engineIndex"], tuple(position["priceROI"]), kind, key, price))
            finally:
                fixed.clear()
                identity_roi = None

        with (_observe(context, "run_recognition", record),
              _observe(self.reader, "fixed_shop_price", rule),
              _observe(self.reader, "read_shop_slot", finish)):
            state = original(frame)
        try:
            key = _key(state)
            if key and frame.image is image and frame.context is context:
                self.sample = (key, image, started, self._summary(frame, key, seconds, cells))
        except Exception:
            self.sample = None
        return state

    def _summary(self, frame, key, seconds, cells):
        def one(name, roi):
            hits = cells.get((name, tuple(roi)), ())
            return hits[0] if len(hits) == 1 else None

        mode, rnd, stage, funds, level, cards = key
        if (type(rnd) is not int or not 1 <= rnd <= 15 or type(level) is not int
                or not isinstance(stage, str) or not stage or not mode.startswith("mode_multi_")
                or funds is not None and (type(funds) is not int or funds < 0)):
            return None
        positions = self.reader.shop_positions(self.reader.mode_records[mode], level)
        if len(positions) != len(cards) or {p["engineIndex"] for p in positions} != set(range(len(cards))):
            return None
        slots = [None] * len(cards)
        for pos in positions:
            i = pos["engineIndex"]
            kind, ident, price, sold = cards[i]
            raw = frame.shop_evidence.get(str(i), {})
            source = score = conflict = None
            if sold is False:
                conflict = _conflict(self.reader, pos, kind, ident)
                if not conflict:
                    source, score = _identity(self.reader, dict(kind=kind, id=ident, sold=sold), raw,
                                              one("Shop.CardIdentity", pos["nameROI"]) or ())
                    if source is None:
                        conflict = "identityUnverified"
            if sold is True:
                result = one("Screen.ShopSold", pos["soldROI"])
                if _unique(result, "Screen.ShopSold") is not None:
                    source = "Screen.ShopSold"
                    score = _single(result.filtered_results, result.filtered_results[0].text)
            price_source = price_score = None
            if sold is False and score is not None and type(price) is int and price >= 0:
                roi = tuple(pos["priceROI"])
                fixed = one("Reader.fixed_shop_price", pos["nameROI"])
                if ("Reader.fixed_shop_price", tuple(pos["nameROI"])) in cells:
                    if (fixed and fixed[0] is self.reader.mode_records[mode]
                            and fixed[1:] == (i, roi, kind, ident, price)
                            and ("Screen.ShopCardPrice", roi) not in cells):
                        price_source = "Reader.fixed_shop_price"
                else:
                    price_score = _ocr(one("Screen.ShopCardPrice", roi), "Screen.ShopCardPrice", price)
                    if price_score is not None:
                        price_source = "Screen.ShopCardPrice"
            slots[i] = dict(slot=i, screenIndex=pos["screenIndex"], kind=kind, id=ident, price=price,
                            sold=sold, source=source, score=score, priceScore=price_score, priceSource=price_source)
            if conflict:
                slots[i].update(identityConflict=conflict, positionKind=pos.get("kind"))
        if type(seconds) is not int or not 0 <= seconds <= 215:
            seconds = None
        timer = _ocr(frame.results.get("Screen.PrepSeconds"), "Screen.PrepSeconds", seconds)
        if timer is not None and timer < .95:
            timer = None
        return dict(version=1, source="Screen.ReadPreparation", modeId=mode, round=rnd, stageId=stage,
                    roundScore=_ocr(frame.results.get("Round.Number"), "Round.Number", f"回合{rnd}"),
                    seconds=seconds, secondsScore=timer, funds=funds,
                    fundsScore=_ocr(frame.results.get("Screen.Funds"), "Screen.Funds", funds),
                    level=level, slots=slots)

    def bind(self, observed):
        try:
            if self.sample is None or self.calls != 1:
                return
            key, image, started, row = self.sample
            pair = self.reader.preparation_frame
            if (not row or pair[0] is not observed or self.reader is not self.live.reader
                    or key != _key(observed) or image.shape != (720, 1280, 3)):
                return
            import numpy as np
            if image.dtype != np.uint8 or pair[1].dtype != image.dtype or not np.array_equal(image, pair[1]):
                return
            live = self.live
            live._prep_evidence = (self.reader, pair, key, started, row, live.state.game, live.state.actions, self.device)
        except Exception:
            pass
        finally:
            self.sample = None


def attach(live):
    """Consume once, even if a later stage reused a view or changed the shop."""
    try:
        item = getattr(live, "_prep_evidence", None)
        if live.req.get("mode") == "joint" and live.row.get("decision") == "prep":
            live.row.pop("prepEvidence", None)
        if not item:
            return
        live._prep_evidence = None
        reader, pair, key, started, evidence, game, actions, device = item
        row, state = live.row, live.state
        if (reader is not live.reader or reader.preparation_frame is not pair or pair[0] is not live.observed
                or live.req.get("mode") != "joint" or device not in ("adb", "pc") or live.req.get("device") != device
                or (game, actions) != (state.game, state.actions)
                or key[:3] != (state.mode_id, state.round, state.stage_id)
                or row.get("decision") != "prep" or row.get("round") != state.round
                or not isinstance(row.get("commandId"), str) or not row["commandId"]
                or any(_key(v) != key for v in (live.observed, live.model_state, row["state"]))):
            return
        row["prepEvidence"] = dict(evidence, device=device, game=game,
                                   commandId=row["commandId"], readAgeMs=round((perf_counter()-started)*1000, 2))
    except Exception:
        pass
