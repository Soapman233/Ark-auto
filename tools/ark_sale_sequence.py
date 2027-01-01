"""Read-only sale history review. Never authorizes input or confirms removal.

Each event has session, game, seq (a positive contiguous log line), and row.
Include device ("pc" or "adb") to check the final press evidence.
An optional independent replay repeats the three keys and adds stateHash and
pair. It cannot supply a receipt or change the historical command. A caller
may provide cores[style][exact_card_id] = family_id, including both ranks.
"""
from collections import Counter
import hashlib
import json
import math


def _obj(value):
    return value if isinstance(value, dict) else {}


def _id(value):
    return type(value) is int and value > 0


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _seconds(value):
    return _id(value) or type(value) is float and math.isfinite(value) and value > 0


def _sale(action):
    return action.get("name") in ("sell", "g.sell") or action.get("kind") == "sell"


def _replay(event, state):
    replay = event.get("replay")
    if replay is None:
        return {}
    if not isinstance(replay, dict) or any(
            type(replay.get(k)) is not type(event[k]) or replay[k] != event[k] for k in ("session", "game", "seq")):
        raise ValueError("Independent replay attached to the wrong step")
    raw = json.dumps(state, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if replay.get("stateHash") != hashlib.sha256(raw.encode()).hexdigest():
        raise ValueError("Independent replay state mismatch")
    first = _obj(_obj(_obj(replay.get("pair")).get("first")).get("action"))
    if not _text(first.get("kind")):
        raise ValueError("Independent replay missing first action")
    return first


def _inventory(state):
    own = _obj(state.get("self"))
    seen, unique = set(), {}
    complete = True
    room = None
    for area in ("hand", "board", "temp"):
        cards = own.get(area)
        if (not isinstance(cards, list) or (area == "hand" and len(cards) != 10)
                or (area == "temp" and len(cards) != 5)):
            complete = False
            continue
        if area == "hand":
            room = sum(card is None for card in cards)
        for i, card in enumerate(cards):
            if card is None:
                continue
            uid = _obj(card).get("uid")
            if not _id(uid) or uid in seen:
                complete = False
                if _id(uid):
                    unique.pop(uid, None)
                continue
            seen.add(uid)
            if card.get("kind") == "chess" and _text(card.get("id")):
                unique[uid] = (area, i, card)
            elif card.get("kind") not in ("item", "token"):
                complete = False
    unread = state.get("unread")
    visible = isinstance(unread, list) and all(
        isinstance(k, str) and k != "self" and not k.startswith(("self.hand", "self.board", "self.temp"))
        for k in unread)
    return unique, complete, visible, room


def _command_flags(row, target, device):
    flags = ["removal-unverified"]
    reserve = row.get("reserveSec")
    if not _seconds(row.get("timeLeftSec")) or not _seconds(reserve):
        flags.append("missing-budget")
    elif row["timeLeftSec"] <= row["reserveSec"]:
        flags.append("insufficient-budget")
    result = _obj(row.get("result"))
    area, slot, card = target or ("", None, {})
    rnd = row.get("round")
    hand = area == "hand"
    ev = _obj(row.get("handSaleEvidence" if hand else "removalClock"))
    bound = (target and _text(row.get("commandId")) and _id(rnd) and _id(ev.get("round"))
             and ev["round"] == rnd and all(_id(ev.get(k)) for k in ("taskId", "actionId", "recognitionId"))
             and device in ("pc", "adb") and ev.get("pcPressChecked", False) is (device == "pc")
             and ev.get("node") == ("HandSale.Click" if hand else "Board.ClickSell")
             and (not hand or (ev.get("commandId") == row["commandId"] and _id(ev.get("uid"))
                               and ev["uid"] == card["uid"] and type(ev.get("slot")) is int and ev["slot"] == slot)))
    if not bound or not hand or ev.get("identityVerified") is not True:
        flags.append("missing-bound-identity")
    scores = _obj(ev.get("scores"))
    if not bound or not hand or not all(_seconds(scores.get(k)) and .95 <= scores[k] <= 1 for k in (
            "titleScore", "catalogNameScore", "levelScore", "buttonScore", "roundScore", "timerScore")):
        flags.append("unverified-ocr")
    if (not bound or ev.get("localOnly") is not False or not _id(ev.get("hudSec"))
            or not _id(ev.get("leftMs")) or not _id(ev.get("requiredMs")) or not _seconds(reserve)
            or not _seconds(ev.get("afterSec")) or type(ev.get("spentMs")) is not int
            or ev["spentMs"] < 0):
        flags.append("missing-final-clock")
    elif (reserve < ev["afterSec"] or
          ev["requiredMs"] + 1 < max(ev["afterSec"] * 1000, reserve * 1000 - ev["spentMs"])):
        flags.append("inconsistent-final-clock")
    elif min(ev["leftMs"], ev["hudSec"] * 1000) <= ev["requiredMs"]:
        flags.append("insufficient-final-clock")
    if not result:
        flags.append("missing-receipt")
        return flags
    if result.get("estimated") is True:
        flags.append("estimated-receipt")
    if hand:
        location = (type(result.get("handSlot")) is int and result["handSlot"] == slot
                    and not {"row", "col"} & result.keys())
    else:
        location = (area == "board" and "handSlot" not in result and all(
            type(result.get(k)) is type(card.get(k)) is int and result[k] == card[k] for k in ("row", "col"))
            and result.get("stageId") == row["state"]["match"]["stageId"])
    before, after, price = _obj(result.get("before")), _obj(result.get("after")), result.get("price")
    if (not location or row.get("error") or result.get("submitted", True) is not True
            or not all(_id(p.get("round")) and p["round"] == rnd for p in (before, after))
            or not all(type(v) is int and v >= 0 for v in (before.get("funds"), after.get("funds"), price))
            or before["funds"] + price != after["funds"]):
        flags.append("receipt-conflict")
    return flags


class _Game:
    def __init__(self, index):
        self.index = index
        self.seq = 0
        self.first = {}
        self.commands = set()
        self.context = self.rnd = None
        self.reset()

    def reset(self):
        self.tracks = {}
        self.style = self.previous_sale = self.full = None

    def scan(self, event, cores):
        seq, row = event["seq"], event["row"]
        if not _id(seq) or seq <= self.seq:
            raise ValueError("Duplicate or out-of-order event")
        gap = self.seq and seq != self.seq + 1
        self.seq = seq
        if gap or row.get("decision") in ("match attached", "match start", "reconnect", "stop"):
            self.reset()
        if row.get("decision") != "prep":
            return []
        state = _obj(row.get("state"))
        own = _obj(state.get("self"))
        match = _obj(state.get("match"))
        rnd = row.get("round")
        context = (_obj(state.get("config")).get("modeId"), match.get("stageId"), own.get("bandId"))
        if (not all(map(_text, context)) or not context[0].startswith("mode_multi_")
                or not _id(rnd) or not _id(match.get("round")) or rnd != match["round"]):
            raise ValueError("Missing or inconsistent joint turn")
        context += (event.get("device"),)
        if self.context and (self.context != context or rnd < self.rnd):
            raise ValueError("Turn rollover requires a separate game")
        self.context, self.rnd = context, rnd
        command_id = row.get("commandId")
        if _text(command_id):
            if command_id in self.commands:
                raise ValueError("Repeated command identifier")
            self.commands.add(command_id)
        cards, complete, visible, room = _inventory(state)
        style = _obj(row.get("styleCheck")).get("style")
        families = _obj(cores.get(style)) if _text(style) else {}
        counts = Counter(families.get(p["id"]) for _, _, p in cards.values())
        tracks = {}
        for uid, (_, _, card) in cards.items():
            prior = self.tracks.get(uid, {}) if complete else {}
            same = prior.get("id") == card["id"]
            track = prior if same else dict(id=card["id"])
            if prior and not same:
                track["identityChange"] = seq
            if families.get(card["id"]):
                track.setdefault("core", seq)
            tracks[uid] = track
        self.tracks = tracks if complete else {}
        flags = []
        if gap:
            flags.append("history-gap")
        if not complete:
            flags.append("inventory-conflict")
        if not visible:
            flags.append("unread-inventory")
        if room == 0:
            flags.append("full-hand")
            self.full = seq
        prior_full = self.full
        if room != 0:
            if prior_full and room is not None:
                flags.append("full-hand-cleared")
            self.full = None
        if row.get("pivot") or (_text(style) and self.style and style != self.style):
            flags.append("pivot")
        if _text(style):
            self.style = style
        command = _obj(row.get("command"))
        alpha = _obj(row.get("alphaArk"))
        direct = command if _sale(command) else {}
        proposals = [_obj(row.get("proposedCommand")), _obj(alpha.get("action")),
                     _obj(_obj(_obj(alpha.get("pairEvidence")).get("first")).get("action"))]
        replay = _replay(event, state)
        choices = []
        changed = set()
        final_known = (_id(direct.get("uid")) if direct else _text(command.get("name")))
        for act in proposals:
            if not _sale(act):
                continue
            uid = act.get("uid")
            if not _id(uid) or (uid not in changed and not (_id(direct.get("uid")) and direct["uid"] == uid)):
                choices.append(("overridden" if final_known else "unresolved", act))
                if _id(uid):
                    changed.add(uid)
        if direct:
            choices.append(("command", command))
        if not choices and {"full-hand", "full-hand-cleared", "pivot"}.intersection(flags):
            choices.append(("transition", {}))
        if _sale(replay):
            choices.append(("replay", replay))
        findings = []
        for source, action in choices:
            issues = flags.copy()
            prior = {}
            uid = action.get("uid")
            target = cards.get(uid) if _id(uid) else None
            if source != "transition":
                if not target:
                    issues.append("ambiguous-target")
                else:
                    area, _, card = target
                    track = tracks[uid]
                    family = families.get(card["id"])
                    if area not in ("hand", "board"):
                        issues.append("invalid-area")
                    if card.get("items"):
                        issues.append("equipped")
                    if sum(p["id"] == card["id"] for _, _, p in cards.values()) > 1:
                        issues.append("duplicate-card")
                    if not families:
                        issues.append("unknown-style")
                    if family:
                        issues.append("core")
                        if complete and counts[family] == 1:
                            issues.append("single-ledger-copy")
                        if any(p["id"] != card["id"] and families.get(p["id"]) == family
                               for _, _, p in cards.values()):
                            issues.append("variant-in-family")
                    elif "core" in track:
                        issues.append("previous-core")
                    # Never pass a replay-only suggestion to the historical path.
                    keys = ("replay",) if source == "replay" else ("overridden", "command", "unresolved")
                    for key in (*keys, "core", "identityChange"):
                        if key in track and track[key] < seq:
                            prior[key] = track[key]
                    if track.get("identityChange") == seq:
                        issues.append("uid-identity-changed")
                    if source == "command" and "command" in prior:
                        issues.append("repeat-unverified-target")
                    if source == "command" and "overridden" in prior:
                        issues.append("sale-after-override")
                    if source == "command" and "unresolved" in prior:
                        issues.append("sale-after-unresolved-proposal")
                    if source == "replay" and "replay" in prior:
                        issues.append("repeat-replay-proposal")
                    if source != "command" or _obj(row.get("result")).get("submitted") is not False:
                        track[source] = seq
            if source == "command":
                issues += _command_flags(row, target, event.get("device"))
                if self.previous_sale:
                    issues.append("sale-after-unverified-order")
                    prior["unverifiedOrder"] = self.previous_sale
                    self.first.setdefault("nextUnverifiedOrder", seq)
                if _obj(row.get("result")).get("submitted") is False:
                    issues.append("reported-not-sent")
                else:
                    self.previous_sale = seq
            elif source == "replay":
                issues.append("independent-replay")
            elif source == "overridden":
                issues.append("overridden-sale")
            elif source == "unresolved":
                issues.append("unknown-final-command")
            if prior_full and prior_full < seq:
                prior["fullHand"] = prior_full
            self.first.setdefault(source, seq)
            if {"core", "previous-core"}.intersection(issues):
                self.first.setdefault(source + "Core", seq)
            findings.append(dict(group=self.index, seq=seq, round=rnd, source=source,
                                 flags=issues, prior=prior))
        return findings


def review_sequence(events, *, cores=None):
    """Consume ordered, interleavable session/game envelopes. Do not log raw identifiers."""
    games, risks = {}, []
    for event in events:
        if (not isinstance(event, dict) or not _text(event.get("session"))
                or type(event.get("game")) is not int or event["game"] < 0
                or not isinstance(event.get("row"), dict) or "seq" not in event):
            raise ValueError("Missing event identity")
        key = event["session"], event["game"]
        if key not in games:
            games[key] = _Game(len(games))
        risks.extend(games[key].scan(event, cores or {}))
    return dict(offline=True, deviceInputs=0, authorized=False, removalVerified=False,
                firstByGame=[g.first for g in games.values()], counts=dict(Counter(r["source"] for r in risks)),
                findings=risks)
