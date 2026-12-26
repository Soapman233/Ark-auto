"""Preflight every intervention from a frozen N20 trace. No controller is loaded.

Use the portable Python. Set ARK_DESKTOP_REPLAY_ROOT for an extracted build.
    python -I -B -X utf8 tools/squad_trace_commands.py runs/desktop-lab/squad-8 valid

The trace records proposals before each intervention. A clear and its immediate
field are a single planner request. Additional court corrections without their
own command snapshots are explicitly reported as uncovered.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import squad_commands as native
from squad_commands import require


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify_changes(changes):
    """Match the trace granularity without dropping orphan deployment records."""
    active = []
    pending = None
    prev_step = prev_round = 0
    for change in changes:
        step, rnd = change["step"], change["r"]
        require(type(step) is int and step > prev_step and type(rnd) is int and prev_round <= rnd <= 15
                and rnd > 0, "unordered changes")
        prev_step, prev_round = step, rnd
        if pending:
            require(change.get("afterClear") is True and change["kind"] == "field" and change["to"] == "field"
                    and step == pending["step"] + 1 and all(change[k] == pending[k] for k in ("uid", "name", "r")),
                    "deployment does not immediately follow withdrawal")
            pending = None
            continue
        require(not change.get("afterClear") and change["kind"] in ("aim", "clear", "protect", "buy", "offer"),
                "unpaired deployment or unsupported intervention")
        active.append(change)
        if change["kind"] == "clear":
            pending = change
    require(not pending, "missing followup deployment")
    return active


def verify_pair(change, entry):
    require(all(change[k] == entry[k] for k in ("step", "r", "kind", "name")), "trace order or identity differs")
    pair = entry["command"]
    base, action, kind = pair["base"], pair["candidate"], entry["kind"]
    if kind in ("clear", "aim"):
        require(base == {"kind": "end"} and action["kind"] == kind
                and change["to"] == ("bench" if kind == "clear" else "rotate")
                and all(change.get(k) == action.get(k) for k in ("uid", "out", "free", "row", "col", "dir")),
                "trace movement differs from learned change")
    else:
        require(base != action and change["from"] == base["kind"] and change["to"] == action["kind"]
                and (kind == "protect" or action["kind"] == kind), "trace economic change differs")


def verify_row(row, trace, original_sha, model):
    base, full, learned = (row["out"][k] for k in ("base", "full", "learned"))
    first = full["first"]
    require(first == learned["first"] and not base["changes"], "invalid observation")
    take = first is not None and model.probe(row["id"], first["x"])["take"]
    require(learned == (full if take else {**base, "first": first}), "model selection differs")
    require(take == bool(learned["changes"]) == (trace is not None), "missing or extra intervention replay")
    if not take:
        return []
    require(trace["key"] == row["key"] and trace["seed"] == row["seed"]
            and trace["originalSha256"] == original_sha, "wrong opening or original SHA")
    changes = verify_changes(learned["changes"])
    entries = trace["commands"]
    require(len(changes) == len(entries), "missing or extra trace command")
    for change, event in zip(changes, entries, strict=True):
        verify_pair(change, event)
    # A replay can fill previously unresolved DIY metadata only. The recorded
    # gate, first choice and the rest of the pre-action ledger must match.
    pair = entries[0]["command"]
    if pair != first["command"]:
        native.supplement(first, {"first": {**first, "command": pair}, "originalSha256": original_sha},
                          original_sha)
    return entries


def replay(folder, phase):
    plan = native.read(folder / (phase + ".json"))
    require(phase in ("valid", "test") and plan["phase"] == phase and plan["mode"] == "mode_single_20"
            and plan["deploy"] is False and type(plan["n"]) is int and 0 < plan["n"] <= 300, "invalid plan")
    packaged = native.PACKAGE != native.ROOT
    file = native.PACKAGE / "client/data/lab/model.json" if packaged else folder / "model.json"
    path = folder / (phase + "-trace.json")
    trace = native.read(path)
    require(digest(file) == trace["modelSha256"] == plan["model"], "model digest mismatch")
    session = native.desktop_specialist.OfflineSpecialist()
    session.select(file)
    by_key = {item["key"]: item for item in trace["rows"]}
    require(len(by_key) == len(trace["rows"]), "duplicate trace row")
    rows = folder / "rows"
    require(len(list(rows.glob(phase + "-*.json"))) == plan["n"] * 2, "wrong number of original rows")
    stats, seeds, blocked, decoded, uncovered = {}, set(), [], [], []
    for style in ("court", "leithanien"):
        counts = stats[style] = Counter()
        for i in range(plan["n"]):
            key = f"{phase}-{style}-{i}"
            source = rows / (key + ".json")
            row = native.read(source)
            require(row["key"] == key and row["phase"] == phase and row["id"] == style
                    and row["seed"] not in seeds, "invalid original row " + key)
            seeds.add(row["seed"])
            learned = row["out"]["learned"]
            try:
                entries = verify_row(row, by_key.pop(key, None), digest(source), session)
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                raise ValueError(f"{key}: {exc}") from exc
            info = {"key": key, "seed": row["seed"]}
            layouts = learned["counters"]["layout"]
            require(type(layouts) is int and layouts >= 0, "invalid layout counter")
            if layouts:
                uncovered.append({**info, "extraCourtMoves": layouts})
            counts["uncoveredLayout"] += layouts
            counts["adopted"] += int(bool(entries))
            counts["changes"] += len(learned["changes"])
            counts["proposals"] += len(entries)
            for event in entries:
                position = {**info, **{k: event[k] for k in ("r", "step", "kind", "name")}}
                pair = event["command"]
                counts[event["kind"]] += 1
                try:
                    cmd = native.command(pair["candidate"], pair["own"], learned["opening"]["stage"], event["r"])
                except (ValueError, KeyError, TypeError, IndexError, StopIteration) as exc:
                    blocked.append({**position, "reason": str(exc)})
                    counts["blocked"] += 1
                    continue
                decoded.append({**position, "candidate": pair["candidate"], "command": cmd})
                counts["decoded"] += 1
                counts["layoutSteps"] += len(cmd.get("steps", []))
    require(not by_key, "unmatched trace openings")
    return {"batch": plan["id"], "phase": phase, "deployed": False, "packaged": packaged,
            "modelSha256": plan["model"], "traceSha256": digest(path), "openings": len(seeds),
            "stats": stats, "blocked": blocked, "uncovered": uncovered,
            "complete": not blocked and not uncovered and all(c["adopted"] for c in stats.values()),
            "decisions": decoded}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("phase", nargs="?", choices=("valid", "test"), default="valid")
    args = parser.parse_args()
    report = replay(args.folder, args.phase)
    label = "-package-trace-commands.json" if report["packaged"] else "-trace-commands.json"
    (args.folder / (args.phase + label)).write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "decisions"}, ensure_ascii=False))
    sys.exit(0 if report["complete"] else 1)
