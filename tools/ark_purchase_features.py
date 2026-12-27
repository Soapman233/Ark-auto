"""Pre-action, paired paid-card descriptors for offline joint simulations.

Use audit.paired_input(pair, mode, feature, branch="buy") after binding the
allocation and version. No result, later action, old network score or seed
is read here. Pass styles and catalog explicitly for standalone use.
"""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
STYLE_PATH = ROOT / "client/data/styles.json"
CATALOG_PATH = ROOT / ".runtime/ark-full/ArkHarness/data/catalog-newsim.json"
UNKNOWN = -2.0  # Outside the signed binary [-1, 1] range and all absolute counts.
FIELDS = ("old_buy", "delta_copy", "delta_pair", "delta_merge", "delta_core",
          "delta_new_core", "delta_flex", "delta_main", "delta_active", "delta_almost",
          "delta_fielded", "core_held", "core_fielded", "hand_free", "delta_new_core_full", "board_free")


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _number(value):
    _require(type(value) is int and value >= 0, "invalid count or quote")
    return value


@lru_cache(maxsize=1)
def _styles():
    return {s["id"]: s for s in json.loads(STYLE_PATH.read_bytes())}


@lru_cache(maxsize=1)
def _catalog():
    return json.loads(CATALOG_PATH.read_bytes())["raw"]


def _any(values):
    """An observed positive is sufficient. Missing evidence cannot certify a negative."""
    if True in values:
        return True
    return None if None in values else False


def _membership(tags, panel, definitions):
    active, almost = [], []
    for tag in tags:
        threshold = definitions[tag].get("activeCount")
        row = panel.get(tag, {})
        on, count = row.get("active"), row.get("count")
        _require(on is None or type(on) is bool, "bad bond flag")
        if count is not None:
            _number(count)
        active.append(on)
        if on is True:
            almost.append(False)
        elif on is None or count is None or type(threshold) is not int or threshold <= 0:
            almost.append(None)
        else:
            almost.append(count + 1 == threshold)
    return _any(active), _any(almost)


def _extract(plan, event, raw):
    state = event["fixture"]["state"]
    me, match = state["self"], state["match"]
    shop = me["shop"]
    cfg = raw["config"]
    mode = state["config"]["modeId"]
    _require(cfg["version"]["id"] == "act3autochess@V3_1_1" and mode in ("mode_multi_abyss", "mode_multi_funny"),
             "unsupported catalog or mode")
    disabled = set(cfg["modes"][mode]["inactiveBondIds"])  # Drawn secondary tags can still count.
    _require(plan["status"] == "rules" and plan["main"] not in disabled, "inactive style")
    cores = set(plan["core"])
    _require(cores and len(cores) == len(plan["core"]), "invalid core roster")
    _require(1 <= _number(event["round"]) == _number(match["round"]) <= (15 if mode == "mode_multi_abyss" else 14)
             and event["proposal"] == event["action"]["kind"] == "buy"
             and shop["rewardPhase"] is False and shop["rewardOffer"] is None, "wrong turn or phase")
    _require(isinstance(shop["slots"], list), "invalid shop")
    cap, count = _number(me["deployCap"]), _number(me["deployCount"])
    _require(count <= cap <= 12 and cap > 0, "invalid deployment count")
    funds = _number(me["funds"])
    pieces = raw["chess"]
    panel = {}
    for row in me["bonds"]:
        key = row["bondId"]
        _require(key not in panel and not row.get("layerReadFailed"), "unreliable bond panel")
        panel[key] = row

    # Merge counts use normal copies across all three areas. Formation uses
    # distinct names on board and hand, never the temporary storage queue.
    names, unresolved = {"board": set(), "hand": set()}, set()
    copies, uids = Counter(), set()
    board_count = 0
    for area in ("hand", "board", "temp"):
        slots = me[area]
        _require(isinstance(slots, list) and (area == "board" or len(slots) == (10 if area == "hand" else 5)),
                 "incomplete inventory")
        for p in slots:
            if p is None:
                continue
            _require(p["kind"] in ("chess", "token", "item"), "unknown inventory item")
            if p["kind"] != "chess":
                continue
            uid = _number(p["uid"])
            _require(uid not in uids, "duplicate operator uid")
            uids.add(uid)
            c = pieces[p["id"]]
            board_count += int(area == "board")
            if not c["isGolden"]:
                copies[c["baseId"]] += 1
            if area != "temp":
                if c["isDiy"]:
                    unresolved.add(area)
                else:
                    names[area].add(c["name"])
    _require(board_count == count, "board disagrees with deployment counter")
    board = names["board"]
    roster = board | names["hand"]

    def describe(action):
        i = _number(action["idx"])
        _require(i < len(shop["slots"]), "missing card")
        sl = shop["slots"][i]
        _require(sl and sl["kind"] == "chess" and sl["sold"] is False
                 and _number(sl["price"]) <= funds, "unavailable or unaffordable card")
        c = pieces[sl["id"]]
        _require(not c["isDiy"] and not c["isGolden"] and c["visible"] and not c["isHidden"],
                 "unsupported candidate identity")
        tags = set(c["bonds"])
        mains = {t for t in tags if raw["bonds"][t]["isCore"]}
        relevant = mains or tags
        _require(not relevant or not relevant <= (disabled | set(match["disabledBonds"])), "excluded card")
        active, almost = _membership(tags - disabled, panel, raw["bonds"])
        economy = cfg["economy"]
        need = c.get("upgradeNum")
        if type(need) is not int or need <= 0:
            need = economy.get("mergeCountOverrides", {}).get(sl["id"], economy["mergeCount"])
        _number(need)
        n = copies[c["baseId"]]
        mergeable = bool(c["goldenId"]) and need > 1
        name = c["name"]
        # This concerns preset identity only. An unresolved custom slot has
        # its own base id and must not be treated as a copy of a preset card.
        new = name in cores and name not in roster
        return name, dict(copy=n > 0, pair=mergeable and need > 2 and n == 1,
                          merge=mergeable and n + 1 >= need, core=name in cores, new_core=new,
                          flex=name in plan["flex"], main=plan["main"] in tags, active=active,
                          almost=almost, fielded=name in board, new_core_full=new and count == cap)

    name, new = describe(event["action"])
    _require(name == event["name"] and shop["slots"][event["action"]["idx"]]["price"] > 0,
             "mismatched or unpaid proposal")
    old = event["original"]
    if old["kind"] == "buy":
        _require(old["idx"] != event["action"]["idx"], "identical slot")
        _, prior = describe(old)
    else:
        _require(old["kind"] in ("refresh", "end", "level"), "unknown original action")
        if old["kind"] != "end":
            price_key = "refreshPrice" if old["kind"] == "refresh" else "upgradePrice"
            _require(_number(shop[price_key]) <= funds, "unaffordable original action")
        prior = dict.fromkeys(new, False)
    result = {"old_buy": float(old["kind"] == "buy"),
              "core_held": UNKNOWN if unresolved else len(cores & roster) / len(cores),
              "core_fielded": UNKNOWN if "board" in unresolved else len(cores & board) / len(cores),
              "hand_free": float(me["hand"].count(None)), "board_free": float(cap - count)}
    for k, value in new.items():
        result["delta_" + k] = UNKNOWN if value is None or prior[k] is None else float(value - prior[k])
    return {key: result[key] for key in FIELDS}


def feature(style, event, *, styles=None, catalog=None):
    """Return candidate-minus-original deltas and pre-action inventory context.

    styles maps style IDs to rules; catalog is the raw game data or its wrapper.
    Missing bond evidence or unresolved roster ratios yield UNKNOWN, never zero.
    Unknown identities of action cards, timing mismatches or malformed inputs
    raise ValueError. No output certifies a tile, future refresh or gain.
    """
    try:
        book = _styles() if styles is None else styles
        data = _catalog() if catalog is None else catalog
        return _extract(book[style], event, data.get("raw", data))
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("incomplete purchase pre-state") from exc
