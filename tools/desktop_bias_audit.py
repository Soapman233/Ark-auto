"""Summarize saved desktop receipts without starting an engine or a device.

Pass session directories explicitly. A permissive replay with the saved state
standing in for both snapshots can rule out opportunities, not prove safety.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(ROOT / "tools"), str(KIT)]
from desktop_policy import prefer_core
from desktop_diagnostics import purchase_summary, unavailable_core
from harness.catalog import GameData, NEWSIM_CATALOG
from harness.planning.rules import Rules


def audit(directory, data, styles):
    req = json.loads((directory / "request.json").read_text(encoding="utf-8-sig"))
    gd = data.for_mode(req["modeId"])
    rules = Rules(gd)
    chess = gd.raw["chess"]
    style = styles[req["style"]]
    receipts = buys = opportunities = visible = flex = 0
    counts, levels, prices = Counter(), Counter(), Counter()
    sales, rewards = [], []
    reward_counts = Counter()
    pools = {}
    path = directory / "live/alpha-ark/game00/decisions.jsonl"
    for number, line in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
        row = json.loads(line)
        if not row.get("state") or "result" not in row:
            continue
        state = row["state"]
        if row.get("decision") in ("recruitment reward", "pager reward"):
            offer = state["self"]["shop"].get("rewardOffer") or {}
            receipt = (row["result"] or {}).get("receipt") or {}
            if receipt.get("submitted") is True:
                reward_counts[row["decision"]] += 1
                seen = [(chess.get(p["id"]) or {}).get("name") for p in offer.get("slots", ())
                        if p and p.get("kind") == "chess" and p.get("price") == 0]
                cores = [name for name in style.get("core", ()) if name in seen]
                if cores:
                    selected = (chess.get(receipt.get("id")) or {}).get("name")
                    rewards.append(dict(line=number, round=row["round"], visibleCore=cores, selected=selected))
            continue
        if row.get("decision") != "prep":
            continue
        if row.get("pivot"):
            style = styles[row["pivot"]["target"]]
        if row.get("styleCheck"):
            style = styles[row["styleCheck"]["style"]]
        shop = state["self"]["shop"]
        disabled = state["match"].get("disabledBonds")
        key = (style["id"], tuple(sorted(disabled or ())))
        if disabled is not None and key not in pools:
            pools[key] = dict(style=key[0], disabled=key[1],
                              missing=unavailable_core(style, rules, disabled))
        summary = purchase_summary(style, row, chess)
        receipts += 1
        counts[summary["kind"]] += 1
        levels[str(shop.get("level"))] += 1
        visible += bool(summary["visibleCore"])
        flex += any((chess.get(p.get("id")) or {}).get("name") in style.get("flex", ())
                    for p in shop.get("slots") or () if p and p.get("sold") is False)
        if summary["coreSold"]:
            sales.append(dict(line=number, round=row["round"], name=summary["coreSold"]))
        command = row.get("proposedCommand") or row.get("command") or {}
        if command.get("name") == "buy":
            buys += 1
            result = row["result"] or {}
            if result.get("submitted") is True and result.get("kind") == "chess":
                prices[str(result["price"])] += 1
            if prefer_core(style, command, state, state, chess) is not None:
                opportunities += 1
    return dict(session=directory.name, receipts=receipts, buys=buys, chessPrices=prices,
                reasonCounts=counts, shopLevels=levels, pools=list(pools.values()),
                coreVisibleRows=visible, flexVisibleRows=flex, coreSales=sales,
                rewardCounts=reward_counts, rewardsWithCore=rewards,
                potentialSwitchesIgnoringLiveGuards=opportunities)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sessions", type=Path, nargs="+")
    args = parser.parse_args()
    data = GameData(NEWSIM_CATALOG)
    styles = {s["id"]: s for s in json.loads((ROOT / "client/data/styles.json").read_text("utf8"))}
    print(json.dumps([audit(path, data, styles) for path in args.sessions],
                     ensure_ascii=False, indent=2))
