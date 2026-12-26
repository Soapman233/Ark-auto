"""Offline N20 first-disagreement command replay; never instantiate a controller.

Run with the portable Python and optionally ARK_DESKTOP_REPLAY_ROOT set to
the extracted package. A package must contain the exact frozen model.
    python -I -B -X utf8 tools/squad_commands.py runs/desktop-lab/squad-6 valid

Uses recorded actions and the recorded input vector. Tests command selection,
decoding, and calibrated planning, not recognition, receipts or later steps.
"""
import argparse
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from functools import cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", ROOT)).resolve()
KIT = PACKAGE / ".runtime/ark-full/ArkHarness"
sys.path[:0] = [str(PACKAGE / "tools"), str(KIT)]
import desktop_specialist
from harness.adapters.alpha import decode
from harness.catalog import GameData, NEWSIM_CATALOG, NEWSIM_VERSION
from harness.core.actions import HAND, TEMP, SHOP, REWARDS
from harness.core.track import Piece, Track
from harness.planning.layout import (DIRECTIONS, as_tile, calibrated_layout_tiles,
                                     permits, piece_features, plan_layout, tile_key)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(file):
    return json.loads(file.read_text(encoding="utf-8-sig"))


@cache
def catalog():
    gd = GameData(NEWSIM_CATALOG)
    require(gd.raw["config"]["version"]["id"] == NEWSIM_VERSION and gd.mode_id == "mode_single_20",
            "wrong desktop catalog")
    return gd


@cache
def geometry(filename):
    # The harness screen reader imports the actual device stack. Resolve only
    # the geometry references locally instead, then use the native intersection.
    board = read(KIT / "calib" / filename)
    parent = board.get("groundGeometry")
    if parent:
        allowed = {"board.json", filename.split(".boss")[0] + ".json"}
        # Several stages reuse the measured right-hand boss geometry from
        # map 02. This is an explicit local reference in those calibrations.
        if filename.endswith(".bossRight.json"):
            allowed.add("board.m02.bossRight.json")
        require(parent in allowed and parent != filename,
                "unexpected calibration reference")
        common = geometry(parent)
        for view in ("normal", "drag"):
            board["views"][view].setdefault("groundCenters", common["views"][view]["groundCenters"])
    return board


@cache
def calibrated(stage, rnd):
    require(re.fullmatch(r"act3autochess_m\d\d", stage), "unknown calibration stage")
    gd = catalog()
    sides = ["bossLeft", "bossRight"] if rnd in (gd.boss_round, gd.hidden_round) else ["normal"]
    cells = []
    for side in sides:
        filename = "board." + stage.split("_")[-1] + ("" if side == "normal" else "." + side) + ".json"
        board = geometry(filename)
        require(board["stageId"] == stage and board.get("deployField", "normal") == side, "calibration mismatch")
        cells.append(calibrated_layout_tiles(board))
    return set.intersection(*cells)


def tile(p):
    t = (p["row"], p["col"])
    require(all(type(v) is int for v in t), "invalid coordinates")
    return t


def uid(n):
    require(type(n) is int and n >= 0, "invalid UID")
    return n


def ledger(own):
    require(len(own["hand"]) == HAND and len(own["temp"]) >= TEMP, "invalid slot counts")
    require(type(own["cap"]) is int and own["cap"] > 0, "invalid deployment cap")
    pieces, records = {}, {}
    gd = catalog()
    for p in own["pieces"]:
        n = uid(p["uid"])
        require(n not in pieces and p["kind"] in ("chess", "token", "item"), "duplicate or unknown piece")
        pieces[n] = Piece(n, p["kind"], p["id"], owner=p.get("owner"))
        if p.get("resolved"):
            rec, resolved = gd.chess(p["id"]), p["resolved"]
            require(rec and rec.get("isDiy") and isinstance(resolved, dict) and resolved.get("name")
                    and resolved.get("position") in ("MELEE", "RANGED", "ALL"), "invalid DIY slot")
            record = {**rec, **{k: resolved[k] for k in ("name", "position", "placeOnRanged", "rangedTilesOnly")
                               if k in resolved}}
            require(records.setdefault(p["id"], record) == record, "conflicting DIY records")
    track = Track(gd.with_squad(records))
    track.hand = [None if n is None else pieces[uid(n)] for n in own["hand"]]
    track.temp = [None if n is None else Piece(uid(n), "item", "") for n in own["temp"]]
    for p in own["board"]:
        key = tile_key(tile(p))
        piece = pieces[uid(p["uid"])]
        require(p["dir"] in DIRECTIONS and key not in track.board, "invalid board snapshot")
        piece.dir = p["dir"]
        track.board[key] = piece
    seen = [p.uid for p in track.hand + list(track.board.values()) if p]
    require(len(seen) == len(set(seen)) and set(seen) == set(pieces), "piece inventory mismatch")
    seen.extend(p.uid for p in track.temp if p)
    require(len(seen) == len(set(seen)), "duplicate temp UID")
    require(track.deployed_chess_count() <= own["cap"], "over deployment capacity")
    track._uid = max(seen, default=0)
    return track


def profile(track, piece, key=None):
    rec = track.gd.chess(piece.id)
    require(rec and (not rec.get("isDiy") or rec.get("position")), f"unresolved operator {piece.id}")
    return {"uid": piece.uid, "id": piece.id, "key": key, "dir": piece.dir if key else None,
            **piece_features(rec)}


def layout(action, own, track, cells):
    kind, n = action["kind"], uid(action["uid"])
    pos, direction = tile(action), action["dir"]
    require(direction in DIRECTIONS, "invalid direction")
    replace = kind == "clear"
    source = track._loc_by_uid(n)
    require(source and source["area"] == ("hand" if replace else "board")
            and source["piece"].kind == "chess", "wrong layout source")
    if replace:
        old = uid(action["out"])
        occupant = track.board.get(tile_key(pos))
        require(occupant and occupant.uid == old and occupant.kind == "chess", "wrong outgoing operator")
        free = action["free"]
        require(type(free) is int and 0 <= free < HAND and track.hand[free] is None
                and track.withdraw_slot(old) == free, "withdrawal slot differs from native tracker")
    else:
        require(source["key"] != tile_key(pos) or source["piece"].dir != direction, "unchanged orientation")
    require(not any(track.temp[TEMP:]), "unresolved temp overflow")
    profiles, targets = [], []
    for key, p in track.board.items():
        if p.kind != "chess":
            continue
        if replace and p.uid == old:
            profiles.append(profile(track, source["piece"]))
            target = n
        else:
            profiles.append(profile(track, p, key))
            target = p.uid
        targets.append({"uid": target, "to": pos if n == target else as_tile(key),
                        "dir": direction if n == target else p.dir})
    state = {"map": own["tiles"], "pieces": profiles, "deployCap": own["cap"]}
    steps = plan_layout(track, state, {"board": targets}, cells)
    require(steps and steps[-1].uid == n and steps[-1].target == pos
            and steps[-1].direction == direction, "layout missed destination")
    if replace:
        require(len(steps) == 2 and steps[0].uid == old and steps[0].target is None
                and steps[0].hand_slot == free and steps[1].hand_slot == source["idx"],
                "withdrawal and deployment must be consecutive")
    else:
        require(all(step.uid == n for step in steps), "unrelated layout displacement")
    return {"name": kind, "steps": [asdict(step) for step in steps]}


def command(action, own, stage, rnd):
    track = ledger(own)
    kind = action["kind"]
    if kind in ("aim", "clear"):
        return layout(action, own, track, calibrated(stage, rnd))
    require(kind in ("buy", "offer", "field", "bench", "sell", "freeze", "level", "refresh", "end", "equip"),
            f"no native adapter for {kind}")
    if kind in ("offer", "buy"):
        require(type(action["idx"]) is int and 0 <= action["idx"] < (REWARDS if kind == "offer" else SHOP),
                "slot outside native action space")
    if kind in ("field", "bench", "sell"):
        loc = track._loc_by_uid(uid(action["uid"]))
        require(loc and loc["piece"].kind == "chess" and loc["area"] in ("hand", "board"), "missing operator")
        if kind == "bench":
            require(loc["area"] == "board" and None in track.hand, "no bench destination")
            action = {**action, "to": {"area": "hand", "idx": track.withdraw_slot(action["uid"])}}
        elif kind == "field":
            dest = action.get("to")
            require(loc["area"] == "hand" and track.deployed_chess_count() < own["cap"] and dest
                    and dest.get("area") == "board", "missing field destination or capacity")
            pos = tile(dest)
            require(tile_key(pos) not in track.board and pos in calibrated(stage, rnd)
                    and permits(own["tiles"], profile(track, loc["piece"]), pos), "illegal field destination")
    if kind == "equip":
        item = track._loc_by_uid(uid(action["item"]))
        target = track._loc_by_uid(uid(action["target"]))
        require(item and item["area"] == "temp" and target and target["piece"].kind == "chess",
                "invalid equipment command")
    visible = {key: [None if n is None else {"uid": n} for n in own[key]] for key in ("hand", "temp")}
    # The simulator Map is in insertion order. The native ledger exposes
    # descending rows and ascending columns to SELL's slot-based action ID.
    visible["board"] = [{"uid": p.uid} for _, _, _, p in track._board_sorted()]
    action_id, decoded = decode(action, visible)
    return {"actionId": action_id, **decoded}


def supplement(original, row, digest):
    # Older immutable snapshots can be accompanied by a deterministic
    # replay of the same opening, differing only in resolved DIY records.
    require(row["originalSha256"] == digest, "wrong original replay digest")
    first = deepcopy(row["first"])
    old = original["command"]["own"]["pieces"]
    count = 0
    for piece, before in zip(first["command"]["own"]["pieces"], old, strict=True):
        if "resolved" not in before and "resolved" in piece:
            require((catalog().chess(before["id"]) or {}).get("isDiy") and piece.pop("resolved"),
                    "unexpected resolved slot")
            count += 1
    require(count and first == original, "supplement changes recorded decision")
    return row["first"]["command"]["own"]


def review(row, model, extra=None, digest=None):
    full, learned, baseline = (row["out"][k] for k in ("full", "learned", "base"))
    first = full["first"]
    require(first == learned["first"], "different first observations")
    if first is None:
        require(not extra and learned == baseline == full, "changed despite no disagreement")
        return None
    require("command" in first, "batch lacks first.command")
    proposal = first["command"]
    base, candidate = proposal["base"], proposal["candidate"]
    first_kind, rnd = first["kind"], first["r"]
    vec = dict(zip(desktop_specialist.SQUAD_FEATURES, first["x"], strict=True))
    require(vec["round"] == rnd and vec["cap"] == proposal["own"]["cap"]
            and vec["empty"] == proposal["own"]["hand"].count(None)
            and all(vec[k] == int(k == first_kind) for k in ("protect", "buy", "offer", "aim", "clear")),
            "inconsistent vector")
    result = model.probe(row["id"], first["x"])
    take = result["take"]
    require(result["score"] is not None and learned == (full if take else {**baseline, "first": first}),
            "selected path differs from model")
    change = full["changes"][0]
    require(change["kind"] == first_kind and change["r"] == rnd and change["name"] == first["name"],
            "change does not match first observation")
    if first_kind in ("aim", "clear"):
        require(base == {"kind": "end"} and candidate["kind"] == first_kind and
                all(candidate.get(k) == change.get(k) for k in ("uid", "out", "free", "row", "col", "dir")),
                "layout differs from proposed action")
        if first_kind == "clear":
            after = full["changes"][1]
            require(after["kind"] == "field" and after["afterClear"] is True and after["uid"] == candidate["uid"]
                    and after["step"] == change["step"] + 1 and after["r"] == rnd, "wrong followup")
    else:
        require(base != candidate and change["from"] == base["kind"] and change["to"] == candidate["kind"],
                "economic action mismatch")
    selected = candidate if take else base
    own = supplement(first, extra, digest) if extra else proposal["own"]
    decoded = command(selected, own, baseline["opening"]["stage"], rnd)
    return {"id": row["id"], "seed": row["seed"], "round": rnd, **result, "proposal": first_kind,
            "selected": selected, "command": decoded}


def replay(folder, phase):
    plan = read(folder / (phase + ".json"))
    require(plan["phase"] == phase and plan["mode"] == "mode_single_20" and plan["deploy"] is False
            and 0 < plan["n"] <= 300, "wrong holdout plan")
    file = folder / "model.json" if PACKAGE == ROOT else PACKAGE / "client/data/lab/model.json"
    require(sha256(file.read_bytes()).hexdigest() == plan["model"], "wrong frozen model")
    session = desktop_specialist.OfflineSpecialist()
    session.select(file)
    path = folder / (phase + "-resolved.json")
    extra, supplement_sha = {}, None
    if path.exists():
        bundle = read(path)
        require(bundle["modelSha256"] == plan["model"], "supplement model differs")
        supplement_sha = sha256(path.read_bytes()).hexdigest()
        for info in bundle["rows"]:
            require(info["key"] not in extra, "duplicate supplement")
            extra[info["key"]] = info
    decisions, blocked, stats, seeds = [], [], {}, set()
    for style in ("court", "leithanien"):
        counts = Counter()
        stats[style] = counts
        for i in range(plan["n"]):
            key = f"{phase}-{style}-{i}"
            source = folder / "rows" / (key + ".json")
            row = read(source)
            require(row["key"] == key and row["id"] == style and row["phase"] == phase
                    and row["seed"] not in seeds, "invalid holdout record")
            seeds.add(row["seed"])
            info = extra.pop(key, None)
            require(not info or info["seed"] == row["seed"], "supplement seed differs")
            try:
                event = review(row, session, info, sha256(source.read_bytes()).hexdigest() if info else None)
            except (ValueError, KeyError, IndexError, TypeError, StopIteration) as exc:
                blocked.append({"key": key, "seed": row["seed"], "reason": str(exc)})
                counts["blocked"] += 1
                continue
            if event is None:
                counts["noProposal"] += 1
                continue
            decisions.append(event)
            counts["adopted" if event["take"] else "base"] += 1
            counts["layoutSteps"] += len(event["command"].get("steps", []))
    require(not extra, "unused supplement")
    return {"batch": plan["id"], "phase": phase, "deployed": False, "modelSha256": plan["model"],
            "packaged": PACKAGE != ROOT, "supplementSha256": supplement_sha,
            "openings": len(seeds), "stats": stats, "blocked": blocked,
            "complete": not blocked and all(c["adopted"] for c in stats.values()),
            "decisions": decisions}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("phase", choices=["valid", "test"], default="valid", nargs="?")
    args = parser.parse_args()
    report = replay(args.folder, args.phase)
    dest = args.folder / (args.phase + ("-package-commands.json" if PACKAGE != ROOT else "-commands.json"))
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "decisions"}, ensure_ascii=False))
    sys.exit(0 if report["complete"] else 1)
