"""Replay fixed, closed AlphaArk log fragments without importing the worker.

Run with python -B tools/preset-replay.py. Only aggregate counts are exported.
"""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from desktop_policy import blocked_main, prefer_core

KIT = ROOT / ".runtime/ark-full/ArkHarness"
OUT = ROOT / "runs/desktop-lab/preset-replay.json"
# Keep the benchmark fixed even when new sessions appear under logs/live.
# Size and digest identify the six archived fragments, not six distinct games.
ARCHIVE = {
    "game00": (288908, "f637755e41b79257f37e853928e47625277b0cc99f42d7489bc2d50109578167"),
    "game01": (1198, "d9bfc1ccfe63a91182cdf956382eb50a659ae77a761f5f7702b3f1ac03eea652"),
    "game02": (75994, "e9fe1c729a3c85e61136d778ee3ef1cc92022b48f28d11ae44db83c470528bde"),
    "game03": (74145, "4b89e73814a7980283674103c7469b6030edae0c91b438bf6f4244fb1e2845aa"),
    "game04": (185179, "a749256007c8e417355ba2f38f6caa33f1ddf3c64bc38583b8c4b439d6bf55ac"),
    "game05": (83767, "aeb07fd4250c6e7c9da3adacaa0aa53b3dcffa46b6466d38ec59ac4c3f69a1fa"),
}


def archived_rows(fragment):
    path = KIT / "logs/live/alpha-ark" / fragment / "decisions.jsonl"
    size, digest = ARCHIVE[fragment]
    data = path.read_bytes() if path.stat().st_size == size else b""
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"{fragment} 已改变，停止回放以免混入新记录")
    rows = [json.loads(line) for line in data.splitlines()]
    if rows[-1].get("decision") != "stop":
        raise ValueError("只允许回放已停止的历史片段")
    return rows


def replay(styles, raw, modes):
    chess = raw["chess"]
    totals = dict(fragments=0, fragmentsWithBuys=0, buys=0, chessBuys=0, jointBuys=0,
                  missingJointTimer=0, buysWithAnyMatch=0, matchedBuysMissingJointTimer=0,
                  buysWithAnyGuardedOpportunity=0)
    counts = {s["id"]: dict(mainAllowed=0, visibleCore=0, originallyChosenCore=0,
                            ruleMatches=0, guardedOpportunities=0) for s in styles}
    for fragment in ARCHIVE:
        totals["fragments"] += 1
        before = totals["buys"]
        sold, used = defaultdict(set), defaultdict(set)
        for row in archived_rows(fragment):
            state = row.get("state")
            if row.get("decision") != "prep" or not state:
                continue
            own, match = state["self"], state["match"]
            rnd = match["round"]
            actual = row.get("command") or {}
            if actual.get("name") == "sell":
                # Resolve the prior sale against the pre-action hand or board.
                piece = next(p for area in ("hand", "board") for p in own[area]
                             if p and p.get("uid") == actual["uid"])
                sold[rnd].add(chess[piece["id"]]["baseId"])
            proposed = row.get("proposedCommand") or actual
            if proposed.get("name") != "buy":
                continue
            mode = state["config"]["modeId"]
            disabled = set(match["disabledBonds"]) | set(modes.get(mode, []))
            joint = mode.startswith("mode_multi_")
            seconds = row.get("timeLeftSec")
            slots = own["shop"]["slots"]
            chosen = slots[proposed["slot"]]
            names = {chess[s["id"]]["name"] for s in slots if s and s.get("kind") == "chess"
                     and s.get("sold") is False and s.get("id") in chess}
            totals["buys"] += 1
            totals["chessBuys"] += chosen["kind"] == "chess"
            totals["jointBuys"] += joint
            totals["missingJointTimer"] += joint and seconds is None
            matched = guarded = False
            for style in styles:
                key = style["id"]
                stats = counts[key]
                allowed = not blocked_main(style, raw["bonds"], disabled)
                stats["mainAllowed"] += allowed
                stats["visibleCore"] += bool(names.intersection(style["core"]))
                stats["originallyChosenCore"] += chess.get(chosen.get("id"), {}).get("name") in style["core"]
                # Only one state is archived. Comparison to itself assumes perfect observation.
                if prefer_core(style, proposed, state, state, chess, sold_bases=sold[rnd]) is None:
                    continue
                matched = True
                stats["ruleMatches"] += 1
                if not allowed or key in used[rnd] or (joint and seconds is None):
                    continue
                if prefer_core(style, proposed, state, state, chess,
                               seconds=seconds, sold_bases=sold[rnd]) is not None:
                    used[rnd].add(key)
                    guarded = True
                    stats["guardedOpportunities"] += 1
            totals["buysWithAnyMatch"] += matched
            totals["matchedBuysMissingJointTimer"] += matched and joint and seconds is None
            totals["buysWithAnyGuardedOpportunity"] += guarded
        totals["fragmentsWithBuys"] += totals["buys"] > before
    return {
        "scope": "同场景离线改购机会，不能推断胜率、成型率或实际执行次数。",
        "assumptions": [
            "历史片段不一定来自独立对局。每个可用预选分别重放全部带状态的整备购卡提议，含道具。未做转阵或后续推演。",
            "以唯一留存状态同时代替跟踪值和画面观测，假设商店已打开且识别稳定。仅从片段内同轮更早的出售记录还原禁回购。",
            "visibleCore 和 originallyChosenCore 分别统计商店有未售核心、原提议选择核心的次数。",
            "ruleMatches 仅统计同价规则命中，暂不检查倒计时、主盟约限制和每轮次数。多个流派可能命中同一提议。",
            "guardedOpportunities 另检查主盟约、每片段每轮每流派至多一次及剩余时间。联合缺少倒计时则排除。未复原就绪预留时间和实机复核。",
        ],
        "totals": totals,
        "byStyle": counts,
    }


def main():
    data = ROOT / "client/data"
    styles = json.loads((data / "styles.json").read_text("utf-8-sig"))
    modes = json.loads((data / "pool.json").read_text("utf-8-sig"))["modes"]
    raw = json.loads((KIT / "data/catalog-newsim.json").read_text("utf-8-sig"))["raw"]
    report = replay([s for s in styles if s["status"] == "rules"], raw, modes)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report["totals"]))


if __name__ == "__main__":
    main()
