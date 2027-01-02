"""Read-only audit of desktop joint sessions. No device or screen services.

Usage: python tools/desktop_joint_audit.py SESSION_DIR [SESSION_DIR ...]
An archived game directory or decisions.jsonl is diagnostic only. Sessions
are never concatenated into a complete game, even when map and band match.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import json
import math
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import zlib

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # portable Python uses ._pth
from desktop_clock import PrepClock
from desktop_core_guard import _roster_proof
import desktop_economy as economy
import desktop_hand_guard as hand_guard
import desktop_sale_evidence
import desktop_first_field
from desktop_resolution import has_draft
from desktop_joint import scan_window
from desktop_shop_window import EQUIP_CLOCK, valid_equipment_window, valid_window


MODES = {"mode_multi_" + key for key in ("funny", "normal", "hard", "abyss")}
READY_SIGNALS = ("Battle.MultiReadyWaiting", "Battle.InProgress", "Battle.LeaderActive", "Battle.JointDefense")
ENTRY = {"match start", "match attached"}
MANUAL_ROSTER = "operator observed roster"
FAILURES = {"stop", "prep cutoff", "ready unverified", "match resumed", "manual takeover",
            "disconnect", "unresolved mimic recruit",
            "prep interrupted", "reconnect", "match reattached", "interrupted action", "deployment unverified"}
BREAK_SCREENS = {"disconnect", "leaveConfirm", "abandonConfirm"}
BREAK_INPUTS = {"Recovery.Acknowledge", "Recovery.Resume", "Recovery.ResumeAgain",
                "Interrupt.ConfirmLeave", "Interrupt.ConfirmLeaveToAbandon", "Interrupt.ConfirmAbandon"}
# LIVE.json invokes ArkLive ["recover"] on these nodes. Recovery.Returned
# can finish without an input. Live.Reconnect itself only selects a branch.
LIVE_RECOVERY_ACTIONS = {"Live.Disconnected", "Live.ResumeSaved", "Live.Interrupted"}
# These are selected terminal actions, not recognizer attempts. In particular
# ReadyAborted and ResumeReady finish without clicking on the desktop path.
JOINT_ABORT_ACTIONS = {
    "Battle.WaitExpired": "StopTask", "Live.WaitExpired": "StopTask",
    "Recovery.TimedOut": "DoNothing", "Live.StopRequested": "DoNothing",
    "Desktop.ReadyAborted": "DoNothing", "Battle.ResumeReady": "DoNothing",
}
# BOUNTY.json uses these two input nodes for equipment only. ConfirmSlot
# just recognizes a panel, and Draft.Submitted is shared by other drafts.
MUMU_SUPPLY_INPUTS = {"Supply.ClickSlot": "Click", "Supply.SendConfirm": "LongPress"}
# The recover-match navigation graph is entered only by io_recover.
RECOVERY_ROUTE = {"Recovery.Route", "Recovery.Returned", "Recovery.ResumeStalled", "Recovery.ResumeLeft"}
RECOVERY_CLICKS = {"Recovery.Acknowledge", "Recovery.Resume", "Recovery.ResumeAgain"}
# ArkLive's io_stop raises Stop. The callback therefore returns false.
STOP_CALLBACKS = {"Live.Unknown", "Live.Unhandled", "Prep.InvalidUpgrade"}
# The current catalog has one mandatory boss and at most one hidden round.
LAST_ROUND = {mode: 14 if mode == "mode_multi_funny" else 15 for mode in MODES}
# act3autochess V3_1_1. Kept small so an audit need not load the full catalog.
PREP_LIMITS = (65, 65, 65, 95, 95, 100, 105, 105, 125, 125, 125, 125, 150, 195)
DEVICE = {"pc": {"LongPressKey", "LongPress"}, "adb": {"Click"}}
GESTURES = {"Board.ReleaseTarget": "move", "Withdraw.Click": "move", "Equip.DropTracked": "equip",
            "HandSale.Click": "sell", "Board.ClickSell": "sell", "Shop.RefreshKnown": "refresh",
            "Shop.ClickRefresh": "refresh", "Shop.BuyPopup": "buy", "Shop.ClickFreeze": "freeze",
            **{f"Shop.UpgradeKnownConfirm.{n}": "level" for n in range(3)}}


def obj(value):
    return value if isinstance(value, dict) else {}


def _identity(value):
    """Only nonempty text may identify a session, build, mode or device."""
    return value if isinstance(value, str) and value.strip() else None


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def positive(value):
    return type(value) is int and value > 0


def prep_limit(mode, rnd):
    if mode not in MODES or not positive(rnd) or rnd > LAST_ROUND[mode]:
        return None
    if rnd == 15:
        return 195 if mode == "mode_multi_normal" else 215
    return PREP_LIMITS[rnd-1]


def epoch(value):
    return number(value) and 1_500_000_000 < value < 4_102_444_800


def stamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="milliseconds") if epoch(value) else None


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Ambiguous duplicate field")
    return result


def load(path, errors, tag):
    try:
        data = json.loads(path.read_text("utf-8-sig"), object_pairs_hook=_unique_object)
        if isinstance(data, dict):
            return data
    except (OSError, UnicodeError, ValueError, RecursionError):
        pass
    errors.add(tag)
    return {}


def read_rows(path, errors, worker=False):
    rows = []
    tag = "workerLog" if worker else "decisions"
    try:
        with path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                if worker and not line.lstrip().startswith("{"):
                    # Live.run can return on stop_event without a JSON stop row.
                    text = line.strip()
                    if (text in ("已在任务边界停止", "已停止") or text.startswith("STOP:")
                            or "Traceback (most recent call last)" in text):
                        errors.add("workerError")
                        errors.add("interruption")
                    continue
                if line.strip():
                    try:
                        row = json.loads(line, object_pairs_hook=_unique_object)
                        if (not isinstance(row, dict) or
                                ("decision" in row and not isinstance(row["decision"], str))):
                            raise ValueError
                        rows.append(row)
                    except (ValueError, RecursionError):
                        errors.add(tag + "Malformed")
    except (OSError, UnicodeError):
        errors.add(tag + "Unreadable")
    if not rows:
        errors.add(tag + "Missing")
    return rows


def _game_rows(root, errors):
    """A pre-attach shop warning can create game00 before the native game starts.

    Never stitch two action-bearing logs together. Only an earlier, warning-only
    directory can precede the one selected for verification.
    """
    files = sorted(f for f in root.glob("game*/decisions.jsonl") if f.parent.name[4:].isdigit())
    if not files:
        return "game00", read_rows(root / "game00" / "decisions.jsonl", errors), 0
    files.sort(key=lambda f: int(f.parent.name[4:]))
    ignored = 0
    previous = None
    for file in files[:-1]:
        early = read_rows(file, errors)
        for row in early:
            time = row.get("t")
            if (row.get("decision") != "shop observation warning" or row.get("mode") != "auto"
                    or any(k in row for k in ("command", "commandId", "action", "error"))
                    or not epoch(time) or (previous is not None and time < previous)):
                errors.add("multipleGames")
                break
            ignored += 1
            previous = time
    rows = read_rows(files[-1], errors)
    if previous is not None and rows and epoch(rows[0].get("t")) and previous > rows[0]["t"]:
        errors.add("multipleGames")
    return files[-1].parent.name, rows, ignored


TACTIC_NODES = ("Desktop.TacticRead", "Desktop.TacticSubmit", "Desktop.TacticPick", "Desktop.TacticConfirm")


_READY_STEPS = ("Battle.ReadyOnce", "Battle.ClickReady", "Battle.ConfirmReady", "Battle.ReadySubmitted")


def _input_checks(proof, steps, starts, began, deadline):
    """Bind the worker's final gate to the input, including a dimmed prompt."""
    checks = proof.get("inputChecks")
    if not isinstance(checks, list) or len(checks) != len(steps)-2:
        return False
    click = began["Battle.ClickReady"]
    for record, (completed, node) in zip(checks, steps[1:-1]):
        record = obj(record)
        ident = node["action_id"]
        name = node["name"]
        at, source = starts[ident][0]
        if any(not positive(record.get(field)) or record[field] != expected for field,expected in
               (("taskId", source["task_id"]), ("actionId", ident), ("recognitionId", source["reco_id"]))):
            return False
        waited, left = record.get("waitMs"), record.get("remainingMs")
        prior = began["Battle.ReadyOnce"] if name == "Battle.ClickReady" else click
        # The callback is armed before the native start and ends before the
        # action finishes. Both log timestamps have millisecond resolution.
        if (type(waited) is not int or type(left) is not int or left <= 3000
                or not 0 <= waited <= round((completed-prior)*1000)+2
                or left > proof["clickBudgetMs"] - round((at-click)*1000) + 2
                or name == "Battle.ClickReady" and left+waited > proof["clickBudgetMs"]+2
                or deadline is not None and deadline > at+(left+waited)/1000+.05):
            return False
    return True


def _native_ready(actions, done, starts, device, first, last, click, proof, *, deadline=None,
                  strict_timeline=False, check_click_window=False, require_dispatch=False, check_settle=False):
    """Pair Maa actions with completed nodes of a single task in this Ready interval."""
    steps = sorted((event for event in actions if first-.05 <= event[0] <= last+.05),
                   key=lambda event: (event[0], event[1]["action_id"]))
    required = list(_READY_STEPS)
    if not proof["confirmedPrompt"]:
        required.remove("Battle.ConfirmReady")
    if [node["name"] for _, node in steps] != required or steps[1][0] != click:
        return None
    task, prior_id, prior_end = None, 0, first-.05
    began_at = {}
    for when, node in steps:
        index, name = node["action_id"], node["name"]
        if (index <= prior_id or when < prior_end or node.get("success") is not True
                or name in ("Battle.ReadyOnce", "Battle.ReadySubmitted") and node.get("action") != "DoNothing"
                or name in ("Battle.ClickReady","Battle.ConfirmReady") and not _valid_ready_input(name, node, device)
                or len(done.get(index, ())) != 1 or len(starts.get(index, ())) != 1):
            return None
        began, info = starts[index][0]
        finished, completed, owner = done[index][0]
        # run_action records completion. The clock was already running
        # before the input, including any delay inside the controller.
        if (info.get("name") != name or not positive(info.get("task_id")) or info["task_id"] != owner
                or not positive(info.get("reco_id")) or info["reco_id"] != completed.get("reco_id")
                or obj(info.get("parent")).get("kind") != "node"
                or not positive(completed.get("node_id")) or info["parent"].get("id") != completed["node_id"]
                or not prior_end <= began <= when
                or name == "Battle.ClickReady" and last > began + proof["clickBudgetMs"]/1000 + .05):
            return None
        if (completed.get("completed") is not True or completed.get("name") != name
                or not when <= finished <= last+.05 or not positive(owner)
                or task is not None and owner != task):
            return None
        began_at[name] = began
        prior_id, prior_end, task = index, finished, owner
    blurred = "promptSource" in proof or "promptGapMs" in proof
    if (require_dispatch or "inputChecks" in proof or blurred) and not _input_checks(proof, steps, starts, began_at, deadline):
        return None
    if blurred:
        from desktop_ready import PROMPT_MAX_SEC
        gap = proof.get("promptGapMs")
        if (device!="pc" or proof.get("modeId")!="mode_multi_abyss" or deadline is None
                or proof.get("confirmedPrompt") is not True or proof.get("promptSource")!="verifiedBackdrop"
                or not positive(gap) or gap>PROMPT_MAX_SEC*1000 or proof["clickBudgetMs"]-gap<=3000):
            return None
        # The monotonic interval starts just before arming the first input
        # and ends just before arming the second. The native starts are
        # inside those two intervals. Also enforce the original native limits.
        first_input, second_input = proof["inputChecks"]
        delta = round((began_at["Battle.ConfirmReady"]-began_at["Battle.ClickReady"])*1000)
        if not delta-second_input["waitMs"]-2 <= gap <= delta+first_input["waitMs"]+2:
            return None
    if deadline is not None:
        from desktop_ready import CLICK_TIMEOUT_MS, PROMPT_MAX_SEC, TERMINAL_TIMEOUT_MS
        # Native lifecycle timestamps share the same millisecond clock. A
        # prompt may restart the node timeout, never the original HUD budget.
        pressed = began_at["Battle.ClickReady"]
        if check_settle and device == "pc":
            from desktop_pc_settle import DELAY_MS, valid as valid_settle
            initial = DELAY_MS
            if "pcSettle" in proof:
                if not valid_settle(proof["pcSettle"]):
                    return None
                initial = proof["pcSettle"]["firstCaptureMs"]
            # The first controller capture precedes ReadyOnce. Both HUD
            # reads follow it, and must fit before the native button press.
            if (not positive(proof.get("hudGapMs"))
                    or initial > round((began_at["Battle.ReadyOnce"]-first)*1000)+50
                    or initial+proof["hudGapMs"] > round((pressed-first)*1000)+50):
                return None
        # Both HUD checks started inside this request, before the native
        # click. The worker and Maa log clocks have a 50 ms tolerance.
        if "hudGapMs" in proof and (not positive(proof["hudGapMs"])
                or proof["hudGapMs"] > round((pressed-first)*1000)+50):
            return None
        # Both action timestamps are in the native millisecond log. From
        # 0.6.3 a stale second HUD check cannot authorize the Ready input.
        if check_click_window and round((pressed-began_at["Battle.ReadyOnce"])*1000) >= CLICK_TIMEOUT_MS:
            return None
        latest_input = began_at.get("Battle.ConfirmReady", pressed)
        budget = proof["clickBudgetMs"]
        # The second HUD can report a stale budget. Recompute the last
        # input's reserve against the effective, independently logged deadline.
        if check_click_window and round((deadline - latest_input)*1000) <= 3000:
            return None
        if proof["confirmedPrompt"]:
            delay = round((latest_input - pressed)*1000)
            if delay > PROMPT_MAX_SEC*1000 or budget - delay <= 3000:
                return None
        if (round((prior_end - latest_input)*1000) >= TERMINAL_TIMEOUT_MS
                or round((prior_end - pressed)*1000) >= budget):
            return None
        # Live.log writes starting battle after the native task returns. Allow
        # millisecond precision for that ordering, and the existing 50 ms
        # clock tolerance only for the worker's wall-time upper bound.
        if strict_timeline and (prior_end > last + .001
                or round((last - latest_input)*1000) >= TERMINAL_TIMEOUT_MS + 50):
            return None
        # The worker records a monotonic interval against wall-clock log time.
        # Both pre-click observations precede their native action starts. Even
        # the latest possible HUD deadline must cover the reported margin.
        upper = min(began_at["Battle.ReadyOnce"] + proof["hudSeconds"][0], pressed + budget/1000)
        if deadline > upper + .05:
            return None
    return task


def _node_identities(node):
    """Maa IDs are typed. A task can own many nodes, including nested navigation."""
    parent = obj(node.get("parent"))
    if parent.get("kind") == "node" and positive(parent.get("id")):
        yield "node", parent["id"]
    for key, kind in (("action_id", "action"), ("node_id", "node"),
                      ("reco_id", "recognition"), ("recognition_id", "recognition")):
        if positive(node.get(key)):
            yield kind, node[key]


def _check_ready_collisions(ready, peers, errors):
    # Each verified Ready has a matching start, action result and completion.
    # Only count its identities once. Rotated files can arrive in either order.
    starts = ready[2]
    owners, ambiguous = {}, set()
    for aid, entries in starts.items():
        for _, start in entries:
            for key in _node_identities(start):
                prior = owners.setdefault(key, aid)
                if prior != aid:
                    ambiguous.update((prior, aid))
                if key in peers:
                    ambiguous.add(aid)
    if ambiguous:
        errors.add("readySequence")
        # Keep the actual clicks, but a disputed start cannot prove delivery
        # for its round. _native_ready requires one unambiguous lifecycle.
        for aid in ambiguous:
            del starts[aid]


_END_CHAIN = ("Prep.End", "End.Plan", "End.Roster", "End.Layout", "End.Equipment", "End.Tokens",
              "End.Temp", "End.TempHead", "End.TempDone", "End.Tail", "End.TailHead", "End.TailDone",
              "End.Ready", "End.ReportReady")
_END_MOVES = ("Motion.", "Withdraw.", "Layout.DeploySequence.", "Board.", "Equip.", "HandSale.")
_END_MARKERS = tuple(k.encode() for k in ("Prep.End", "End.", *_END_MOVES))


def _retained_native(lines, pid, zone, previous, click, reported):
    """Join an unchanged inventory to the enclosing END task and the independently audited Ready."""
    if (not positive(pid) or zone is None or not all(map(epoch,(previous,click,reported)))
            or not previous < click <= reported):
        return False
    marker = f"[Px{pid}]".encode()
    nodes = {}
    try:
        # Rotation may split a lifecycle. Index each phase before checking chronological order.
        for line in lines:
            if not line.split(b"]",2)[-1].startswith(marker) or not any(k in line for k in _END_MARKERS):
                continue
            when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
            if not previous < when <= reported+.1:
                continue
            task = None
            if b"[msg=Node.Action.Starting]" in line:
                phase = "start"
                raw = line.split(b"[details=",1)[1].rstrip()[:-1]
            elif b"PipelineTask node done [result=" in line:
                phase = "done"
                raw, rest = line.split(b"[result=",1)[1].rsplit(b"] [task_id_=",1)
                task, closed, _ = rest.partition(b"]")
                if not closed or not task.isdigit() or line.count(b"[task_id_=")!=1:
                    return False
                task = int(task)
            elif b"::run_action]" in line and b"[result=" in line:
                phase = "run"
                raw = line.split(b"[result=",1)[1].rstrip()[:-1]
            else:
                continue
            node = json.loads(raw)
            name = node["name"]
            if name.startswith(_END_MOVES):
                return False
            if not name.startswith(("Prep.End","End.")):
                continue
            if (name not in _END_CHAIN or (name,phase) in nodes or not positive(node["action_id"])
                    or phase=="run" and (b"[data.repeat=1]" not in line or b"[i=0]" not in line
                                         or line.count(b"[i=")!=1 or line.count(b"[data.repeat=")!=1)):
                return False
            nodes[name,phase] = when,node,task
        task_id, last, seen = None, previous, set()
        for name in _END_CHAIN:
            start, a, _ = nodes[name,"start"]
            run, b, _ = nodes[name,"run"]
            done, c, owner = nodes[name,"done"]
            if task_id is None:
                task_id = owner
            if (not last <= start <= run <= done or not positive(owner) or owner!=task_id
                    or not positive(a["task_id"]) or owner!=a["task_id"]
                    or type(a["parent_task_id"]) is not int or a["parent_task_id"]!=0
                    or a["task_parent"] is not None or a["parent"]["kind"]!="node"
                    or a["action_id"]!=b["action_id"] or a["action_id"]!=c["action_id"]
                    or b["success"] is not True or b["action"]!="Custom" or c["completed"] is not True
                    or not positive(c["reco_id"]) or c["reco_id"]!=a["reco_id"]
                    or not positive(c["node_id"]) or c["node_id"]!=a["parent"]["id"]):
                return False
            for key,value in (("node",a["parent"]["id"]),("reco",a["reco_id"]),("action",a["action_id"])):
                if not positive(value) or (key,value) in seen:
                    return False
                seen.add((key,value))
            last = done
        return (nodes["End.Ready","start"][0] <= click <= nodes["End.Ready","run"][0]
                and start <= reported+.002 and reported <= run+.002)
    except (IndexError, KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        return False


def native_events(folder, pid, zone, device, errors, window=None, tactics=None, ready=None, supply=None,
                  *, reject_mumu_supply=False, timeline=None, check_shop_inputs=False, check_sales=False,
                  check_ready_origin=False, check_tactic_origin=False, check_tactic_receipts=False,
                  reject_failed_task=False, tactic_bounds=None, strict_tactics=False, ordered_tactics=False,
                  check_ready_status=False, briefing_wait=None, supply_until=None, strict_ready_echo=False,
                  hand_actions=None, hand_lifecycle=None, retained_lines=None):
    """Count actual run_action records. Join lifecycle events only as supporting evidence."""
    clicks, other = [], []
    files = [*folder.glob("maafw*.log"), *folder.glob("maafw*.log.gz")]
    if not files or not positive(pid) or zone is None:
        errors.add("deviceLogMissing")
        return clicks, other
    marker = f"[Px{pid}]".encode()
    peers = set() if check_ready_origin and window and ready is not None else None
    observed_action = False
    tactic_starts = {}
    tactic_receipts = None
    ready_status = None
    # A prewarmed worker must not start another search between match end
    # and its final status. Its native Ready notifications also belong here.
    ready_window = window
    if strict_ready_echo and window and epoch(supply_until):
        ready_window = window[0], max(window[1], supply_until)
    if check_ready_status and ready is not None:
        from desktop_ready_dispatch import ReadyTerminals
        ready_status = ReadyTerminals(zone, ready_window, strict_echo=strict_ready_echo)
    if check_tactic_receipts:
        from desktop_tactic_dispatch import TacticReceipts
        tactic_receipts = TacticReceipts(zone, reject_failed_task=reject_failed_task, window=window,
                                        strict=strict_tactics, ordered=ordered_tactics)
    shop_ids = set()
    sale_done, sale_actions = {}, {}
    shop_names = tuple(f'"{name}"'.encode() for name, op in GESTURES.items() if op not in ("move", "equip"))
    for path in files:
        try:
            opener = gzip.open if path.suffix == ".gz" else open
            with opener(path, "rb") as stream:
                for line in stream:
                    if (retained_lines is not None and line.split(b"]",2)[-1].startswith(marker)
                            and (b"[msg=Node.Action.Starting]" in line or b"PipelineTask node done" in line
                                 or b"::run_action]" in line) and any(k in line for k in _END_MARKERS)):
                        retained_lines.append(line)
                    if ready_status is not None and line.split(b"]", 2)[-1].startswith(marker):
                        ready_status.observe(line, path)
                    if (tactic_receipts is not None
                            and (b"Desktop.Tactic" in line or ordered_tactics and
                                 (b"[msg=Node.Action.Succeeded]" in line or b"[msg=Node.Action.Failed]" in line
                                  or b"task end: [cb_detail=" in line or b"[msg=Tasker.Task.Succeeded]" in line
                                  or b"[msg=Tasker.Task.Failed]" in line))
                            and line.split(b"]", 2)[-1].startswith(marker)):
                        tactic_receipts.observe(line, path)
                    if (check_tactic_origin and b"[msg=Node.Action.Starting]" in line and b"Desktop.Tactic" in line
                            and line.split(b"]", 2)[-1].startswith(marker)):
                        try:
                            node = json.loads(line.split(b"[details=", 1)[1].rstrip()[:-1])
                            if node["name"] in TACTIC_NODES[2:]:
                                when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                                if not positive(node["action_id"]) or node["action_id"] in tactic_starts:
                                    raise ValueError("Bad tactic identifier")
                                tactic_starts[node["action_id"]] = when, node
                        except (IndexError, KeyError, TypeError, ValueError, UnicodeError):
                            errors.add("tacticChain")
                    if ((ready is not None or hand_lifecycle is not None) and (b"[msg=Node.Action.Starting]" in line
                                               or b"PipelineTask node done [result=" in line)
                            and line.split(b"]", 2)[-1].startswith(marker)):
                        starting = b"[msg=Node.Action.Starting]" in line
                        try:
                            if starting:
                                raw = line.split(b"[details=", 1)[1].rstrip()[:-1]
                            else:
                                raw, rest = line.split(b"[result=", 1)[1].rsplit(b"] [task_id_=", 1)
                            node = json.loads(raw)
                            when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                            if (hand_lifecycle is not None and window and window[0] <= when <= window[1]
                                    and node["name"] == "HandSale.Click"):
                                if not positive(node["action_id"]):
                                    raise ValueError("Bad hand sale identifier")
                                pair = hand_lifecycle.setdefault(node["action_id"], ([], []))
                                if starting:
                                    pair[0].append((when, node))
                                else:
                                    pair[1].append((when, node, int(rest.split(b"]", 1)[0])))
                            if ready is not None and node["name"] in _READY_STEPS:
                                if not positive(node["action_id"]):
                                    raise ValueError("Bad action identifier")
                                if starting:
                                    ready[2].setdefault(node["action_id"], []).append((when, node))
                                else:
                                    owner = int(rest.split(b"]", 1)[0])
                                    ready[1].setdefault(node["action_id"], []).append((when, node, owner))
                            elif peers is not None and window[0] <= when <= window[1]:
                                peers.update(_node_identities(node))
                        except (IndexError, KeyError, TypeError, ValueError, UnicodeError):
                            if hand_lifecycle is not None and b"HandSale.Click" in line:
                                errors.add("handSaleEvidenceMismatch")
                            if any(key.encode() in line for key in _READY_STEPS):
                                errors.add("readySequence")
                    if (check_sales and window and b"PipelineTask node done [result=" in line
                            and (b"HandSale.Click" in line or b"Board.ClickSell" in line)
                            and marker in line.partition(b"PipelineTask node done")[0]):
                        # A completed sale node is an independent witness, never
                        # a substitute for run_action. Starting alone proves no sale.
                        try:
                            raw, rest = line.split(b"[result=", 1)[1].rsplit(b"] [task_id_=", 1)
                            node = json.loads(raw)
                            when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                            if (window[0] <= when <= window[1] and node["name"] in ("HandSale.Click", "Board.ClickSell")
                                    and node.get("completed") is True and positive(node.get("action_id"))
                                    and positive(int(rest.split(b"]", 1)[0]))):
                                key = node["name"], node["action_id"]
                                sale_done[key] = min(when, sale_done.get(key, when))
                        except (KeyError, TypeError, ValueError, UnicodeError):
                            pass  # No usable independent witness.
                        continue
                    if (supply is not None and marker in line
                            and (b"Desktop.Supply" in line or b"Draft.Submitted" in line)):
                        from desktop_supply_native import collect_supply
                        collect_supply(supply,line,zone,errors)
                    if b"::run_action]" not in line or marker not in line.partition(b"::run_action]")[0]:
                        continue
                    # Rotated logs share a single process and action ID space.
                    # A damaged result is missing evidence, not a disconnect.
                    check_input = in_window = False
                    try:
                        if check_shop_inputs and window:
                            shop_line = any(key in line for key in shop_names)
                            if shop_line or not observed_action:
                                when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                                in_window = window[0] <= when <= window[1]
                                check_input = in_window and shop_line
                        if b"[result=" not in line or b'"action":' not in line:
                            if check_input:
                                errors.add("deviceInputMalformed")
                            continue
                        details = json.loads(line.split(b"[result=", 1)[1].rstrip()[:-1])
                        name = details["name"]
                        # A standard MuMu Draft.Supply callback always hands
                        # off or aborts. Even a failed Custom action may be
                        # the only remaining record when the worker exits.
                        if (supply_until is not None and window and (device=="pc" or reject_mumu_supply)
                                and (name in MUMU_SUPPLY_INPUTS or name=="Draft.Supply")
                                and line.split(b"]",2)[-1].startswith(marker)):
                            when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                            if window[0] <= when <= max(window[1],supply_until):
                                if name=="Draft.Supply":
                                    if reject_mumu_supply and details.get("action")=="Custom":
                                        errors.add("supplyChain")
                                elif (details.get("action")==MUMU_SUPPLY_INPUTS[name]
                                      and details.get("success") is True):
                                    errors.add("supplyChain")
                            continue
                        if (briefing_wait is not None and window and name in (
                                "Multi.LaunchPrivate", "Multi.ReadyGuest", "Multi.OpenSearch", "Multi.StartSearch")
                                and details.get("success") is True and details.get("action") == "Click"
                                and line.split(b"]", 2)[-1].startswith(marker)):
                            when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                            if ready_window[0] - briefing_wait <= when <= ready_window[1]:
                                errors.add("readyOrigin")
                        if check_ready_origin and window and name in (
                                "Battle.ClickReady", "Battle.ConfirmReady", "Battle.ResumeReady",
                                "Multi.LaunchPrivate", "Multi.ReadyGuest"):
                            when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                            if window[0] <= when <= window[1]:
                                if name in ("Battle.ClickReady", "Battle.ConfirmReady"):
                                    repeats = re.findall(rb"\[data\.repeat=([^\]]*)\]", line.partition(b"[result=")[0])
                                    if repeats and repeats != [b"1"]:
                                        errors.add("readySequence")
                                elif details.get("success") is True and details.get("action") == "Click":
                                    errors.add("readySequence")
                        if in_window and isinstance(name, str) and type(details.get("success")) is bool:
                            observed_action = True
                        if check_input and GESTURES.get(name) in ("sell", "buy", "refresh", "level", "freeze"):
                            aid = details.get("action_id")
                            allowed = ("Click",) if device == "adb" or GESTURES[name] in ("sell", "buy") else (
                                "Click", "LongPressKey", "LongPress")
                            if (not positive(aid) or type(details.get("success")) is not bool
                                    or details.get("action") not in allowed):
                                errors.add("deviceInputMalformed")
                            elif aid in shop_ids:
                                errors.add("deviceInputDuplicate")
                            else:
                                shop_ids.add(aid)
                                if check_sales and GESTURES[name] == "sell" and details["success"]:
                                    sale_actions[name, aid] = when
                                    if hand_actions is not None and name == "HandSale.Click":
                                        hand_actions[aid] = when
                        if timeline is not None:
                            _record_input(timeline, line, details, zone)
                        if ready is not None and name in _READY_STEPS:
                            when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                            if not positive(details.get("action_id")):
                                errors.add("readySequence")
                            else:
                                ready[0].append((when, details))
                        elif peers is not None and line.split(b"]", 2)[-1].startswith(marker):
                            when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                            if window[0] <= when <= window[1]:
                                peers.update(_node_identities(details))
                        if tactics is not None and name in TACTIC_NODES:
                            when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                            tactics.append((when, details))
                            continue
                        abort = JOINT_ABORT_ACTIONS.get(name)
                        if name in LIVE_RECOVERY_ACTIONS:
                            abort = "Custom"
                        if abort or (reject_mumu_supply and name in MUMU_SUPPLY_INPUTS):
                            # Require this process's actual action result. Polling,
                            # recognition and node notifications are not submissions.
                            expected = abort or MUMU_SUPPLY_INPUTS[name]
                            if (window and details["action"] == expected and details.get("success") is True
                                    and marker in line.partition(b"::run_action]")[0]):
                                when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                                if window[0] <= when <= window[1]:
                                    errors.add("interruption" if abort else "supplyChain")
                            continue
                        if name != "Battle.ClickReady" and name not in GESTURES and name not in BREAK_INPUTS:
                            continue
                        when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
                        if name in BREAK_INPUTS:
                            if (details["success"] is True and window and window[0] - .001 <= when <= window[1] + .001):
                                errors.add("interruption")
                        elif name == "Battle.ClickReady":
                            if details["action"] not in DEVICE.get(device, ()) or details["success"] is not True:
                                errors.add("deviceReadyFailed")
                            else:
                                clicks.append(when)
                        elif details["success"] is True and details["action"] in (
                                "TouchUp", "Click", "LongPress", "LongPressKey", "Swipe"):
                            other.append((when, GESTURES[name]))
                    except (KeyError, TypeError, ValueError, UnicodeError):
                        if check_input:
                            errors.add("deviceInputMalformed")
                        if ready is not None and any(key.encode() in line for key in _READY_STEPS):
                            errors.add("readySequence")
                        if tactics is not None and b"Desktop.Tactic" in line:
                            errors.add("tacticChain")
                        if b"Battle.ClickReady" in line:
                            errors.add("deviceReadyMalformed")
        except (OSError, EOFError, zlib.error):
            errors.add("deviceLogUnreadable")
    if check_shop_inputs and window and not observed_action and "deviceLogUnreadable" not in errors:
        errors.add("deviceLogMissing")
    if peers is not None:
        _check_ready_collisions(ready, peers, errors)
    if ready_status is not None:
        ready_status.finish(ready, errors)
    if check_tactic_origin:
        for when, event in tactics or ():
            if event["name"] in TACTIC_NODES[2:]:
                if not positive(event.get("action_id")):
                    errors.add("tacticChain")
                    continue
                start, node = tactic_starts.pop(event["action_id"], (None, {}))
                if (node.get("name") != event["name"] or start > when
                        or not positive(node.get("task_id")) or not positive(node.get("reco_id"))):
                    errors.add("tacticChain")
                    continue
                event.update(task_id=node["task_id"], reco_id=node["reco_id"])
        if tactic_starts:
            errors.add("tacticChain")
    if tactic_receipts is not None:
        if not tactic_receipts.valid(tactics or ()):
            errors.add("tacticChain")
        elif tactic_bounds is not None:
            # The receipt parser has already linked each recognition and node
            # completion to this click, across rotated logs. Keep both native
            # timestamps independent of any fields in run_action itself.
            for _, event in tactics or ():
                if event["name"] in TACTIC_NODES[2:]:
                    aid = event["action_id"]
                    end = tactic_receipts.rows["done", aid][0]
                    if ordered_tactics and event["name"] == TACTIC_NODES[-1]:
                        # A standalone Submit returns only after its terminal.
                        # Nested tasks may have no separate task notification.
                        end = tactic_receipts.task_ends.get(event["task_id"], end)
                    tactic_bounds[aid] = tactic_receipts.rows["recognition", event["reco_id"]][0], end
    if shop_ids and ready is not None and any(
            window[0] <= t <= window[1] and node["action_id"] in shop_ids for t, node in ready[0]):
        errors.add("deviceInputDuplicate")
    if any(key not in sale_actions or sale_actions[key] > at for key, at in sale_done.items()):
        errors.add("saleActionMissing")
    return sorted(clicks), sorted(other)


def _record_input(timeline, line, node, zone):
    """Record selected actions, never recognizer polls or navigation clicks."""
    name, action, ok = node["name"], node.get("action"), node.get("success")
    if type(ok) is not bool:
        return
    if ((name in LIVE_RECOVERY_ACTIONS and action == "Custom")
            or (name in RECOVERY_CLICKS and action in ("Click", "LongPress"))):
        kind = "stop" if ok else "failedRecovery"
    elif (name in STOP_CALLBACKS and action == "Custom" and not ok
          or ok and (name in RECOVERY_ROUTE and action == "DoNothing"
                     or name in JOINT_ABORT_ACTIONS and action == JOINT_ABORT_ACTIONS[name])):
        kind = "stop"
    elif name == "Battle.ReadyOnce" and ok and action == "DoNothing":
        kind = "ready"
    elif (name in GESTURES or name in ("Battle.ClickReady", "Battle.ConfirmReady")) and action in (
            "TouchUp", "Click", "LongPress", "LongPressKey", "Swipe"):
        if not ok and name != "HandSale.Click":
            return
        kind = "input" if ok else "failedSale"
    else:
        return
    when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
    timeline.append((when, kind, name))


def _receipt_round(receipt, rnd):
    """A missing optional before snapshot is allowed, a conflicting one is not."""
    for key in ("before", "after"):
        if key == "before" and key not in receipt:
            continue
        value = obj(receipt.get(key)).get("round")
        if not positive(value) or value != rnd:
            return False
    return not receipt.get("alreadyTracked") and receipt.get("submitted", True) is True


def _sale_receipt(name, receipt, rnd, stage):
    if not _receipt_round(receipt, rnd) or receipt.get("action", "sell") != "sell":
        return False
    # sell_hand and sell_board have different targets. Older compact receipts
    # may have only the explicit submission and the observed round.
    if "handSlot" in receipt:
        return (name == "HandSale.Click" and type(receipt["handSlot"]) is int
                and 0 <= receipt["handSlot"] < 10 and "row" not in receipt and "col" not in receipt)
    if "row" in receipt or "col" in receipt:
        return (name == "Board.ClickSell" and receipt.get("stageId") == stage
                and all(type(receipt.get(k)) is int and receipt[k] >= 0
                                                   for k in ("row", "col")))
    return receipt.get("submitted") is True and receipt.get("action") == "sell"


def _owns_inputs(row, batch):
    """Match one native interval to its first receipt, including end-turn removals."""
    rnd, result = row.get("round"), obj(row.get("result"))
    cmd = obj(row.get("command"))
    verb = cmd.get("name")
    stage = obj(obj(row.get("state")).get("match")).get("stageId")
    if (not positive(rnd) or row.get("decision") != "prep" or not isinstance(verb, str)
            or result.get("alreadyTracked")):
        return False
    if verb == "end":
        # io_end_room also logs a diagnostic "make room" row. Only the
        # final receipt owns its clicks; sidecar proposals confer no credit.
        sales = []
        for key in ("makeRoom", "temp", "tail"):
            operations = result.get(key, [])
            if not isinstance(operations, list):
                return False
            sales.extend(op for op in operations if obj(op).get("op") == "sell")
        actual = [name for _, name in batch if GESTURES[name] == "sell"]
        equipment = result.get("equipment", [])
        drops = sum(GESTURES[name] == "equip" for _, name in batch)
        return (len(actual) + drops == len(batch) and len(actual) == len(sales)
                and all(positive(op.get("uid")) and _sale_receipt(name, obj(op.get("receipt")), rnd, stage)
                        for name, op in zip(actual, sales))
                and len({op["uid"] for op in sales}) == len(sales)
                and (not drops or isinstance(equipment, list) and drops <= sum(
                    positive(obj(item).get("item")) and positive(obj(item).get("target")) for item in equipment)))
    if len(batch) != 1:
        return False
    when, name = batch[0]
    operation = GESTURES[name]
    # Policy labels include indexed buy/sell names. Use the executed command
    # and the same direct-action window as _gameplay, not the proposal label.
    if (row["t"] - when > 15 or
            verb.removeprefix("g.") != operation and not (verb == "g.levelUp" and operation == "level")):
        return False
    if operation == "sell":
        return positive(cmd.get("uid")) and _sale_receipt(name, result, rnd, stage)
    if operation in ("refresh", "freeze", "level"):
        return (result.get("action") == operation and result.get("clicked") is True
                and _receipt_round(result, rnd))
    if operation == "buy":
        return (result.get("submitted") is True and positive(result.get("round"))
                and result["round"] == rnd and type(cmd.get("slot")) is int and result.get("slot") == cmd["slot"])
    return (operation == "equip" and positive(result.get("item")) and positive(result.get("target"))
            and result["item"] == cmd.get("itemUid") and result["target"] == cmd.get("targetUid"))


def _claimed_inputs(row):
    """Only executed shop commands with a known native submission node."""
    if row.get("decision") != "prep":
        return None, 0
    verb = obj(row.get("command")).get("name")
    result = obj(row.get("result"))
    if not isinstance(verb, str) or not result:
        return None, 0
    verb = verb.removeprefix("g.")
    if verb == "end":
        # Ignore the intermediate "make room" echo and sidecar proposals.
        return "sell", sum(obj(op).get("op") == "sell"
                           for key in ("makeRoom", "temp", "tail")
                           if isinstance(result.get(key), list) for op in result[key])
    if verb == "sell":
        # sell_hand/sell_board return the target and balance snapshots
        # without a submitted bit. A compact legacy sale may set it.
        return "sell", int(result.get("submitted") is not False)
    if verb == "buy":
        # Joint shopping disables Scene.ConfirmPurchase. A pending flag
        # alone cannot stand in for a newly submitted purchase.
        return "buy", int(result.get("submitted") is True and not result.get("alreadyTracked"))
    if verb in ("refresh", "freeze", "level", "levelUp") and result.get("clicked") is True:
        return ("level" if verb == "levelUp" else verb), 1
    return None, 0


def _sale_target_conflict(row, uid, receipt):
    """Only a direct command has a snapshot taken just before its sale."""
    own = obj(obj(row.get("state")).get("self"))
    slot = receipt.get("handSlot")
    hand, board = own.get("hand"), own.get("board")
    to_hand = type(slot) is int
    to_board = "row" in receipt and "col" in receipt
    if not to_hand and not to_board:
        return False  # Compact receipts have no location.
    if isinstance(hand, list):
        # A complete tracker hand uses null for empty slots. A sparse or
        # missing hand cannot establish that the selected slot was empty.
        if to_hand and len(hand) == 10 and 0 <= slot < 10 and hand[slot] is None:
            return True
        for index, piece in enumerate(hand):
            seen = obj(piece).get("uid")
            if positive(seen) and (to_board and seen == uid or
                                   to_hand and len(hand) == 10 and (index == slot) != (seen == uid)):
                return True
    if isinstance(board, list):
        target = receipt.get("row"), receipt.get("col")
        if (to_board and type(own.get("deployCount")) is int
                and own["deployCount"] == sum(obj(p).get("kind") == "chess" for p in board)
                and all(type(obj(p).get(k)) is int for p in board for k in ("row", "col"))
                and not any((p["row"], p["col"]) == target for p in board)):
            return True
        for piece in board:
            cell = obj(piece).get("row"), obj(piece).get("col")
            seen = obj(piece).get("uid")
            if to_hand and positive(seen) and seen == uid:
                return True
            if positive(seen) and all(type(n) is int for n in cell + target):
                if (cell == target) != (seen == uid):
                    return True
    return False


def _sale_estimate_conflict(receipt):
    """Hand and board sale receipts calculate an estimate, not a balance read."""
    if receipt.get("estimated") is not True:
        return False
    before, after = (obj(receipt.get(k)) for k in ("before", "after"))
    if "funds" not in before or "funds" not in after or "price" not in receipt:
        return False
    funds, price, total = before["funds"], receipt["price"], after["funds"]
    if any(v is not None and (type(v) is not int or v < 0) for v in (funds, price, total)):
        return True
    if funds is None or price is None:
        return total is not None
    return total != funds + price


def _room_sales(row):
    rnd, result = row.get("round"), row.get("result")
    if row.get("decision") == "make room" and positive(rnd) and isinstance(result, list):
        for op in result:
            if (obj(op).get("op") == "sell" and positive(op.get("uid"))
                    and _receipt_round(obj(op.get("receipt")), rnd)):
                yield rnd, op["uid"], json.dumps(op["receipt"], sort_keys=True)


def _hand_interval(lifecycle, ev, when):
    """Join both sides of the click by native identity, including across log rotation."""
    starts, ends = lifecycle.get(ev["actionId"], ([], []))
    if len(starts) != 1 or len(ends) != 1:
        return None
    before, start = starts[0]
    after, done, owner = ends[0]
    parent = obj(start.get("parent"))
    if (not before <= when <= after or done.get("completed") is not True
            or not positive(start.get("task_id")) or start["task_id"] != ev["taskId"] or owner != ev["taskId"]
            or parent.get("kind") != "node" or not positive(parent.get("id"))
            or not positive(done.get("node_id")) or done["node_id"] != parent["id"]
            or any(not positive(n.get("reco_id")) or n["reco_id"] != ev["recognitionId"] for n in (start, done))):
        return None
    return before, after


def _hand_sales_valid(rows, actions, device, mode, *, lifecycle=None):
    """Bind each direct or nested hand click to its own observed scores and deadline."""
    if device not in DEVICE or mode not in MODES:
        return False
    used = set()
    last = prior = deadline = None
    for row in rows:
        kind, now = row.get("decision"), row.get("t")
        if kind == "prep start":
            prior = now
            deadline = None
        elif kind in ("prep recovery", "end recovery", "waiting for battle result", "match end"):
            prior = None
        if kind != "prep":
            if "handSaleEvidence" in row or "endHandSales" in row:
                return False
            continue
        cmd, result = obj(row.get("command")), obj(row.get("result"))
        rnd = row.get("round")
        left = row.get("timeLeftSec")
        if deadline is not None and epoch(prior) and number(left) and prior + left > deadline + .1:
            return False
        verb = cmd.get("name")
        direct = verb in ("sell", "g.sell") and "handSlot" in result
        sales = []
        if direct:
            sales.append((cmd.get("uid"), result))
        elif verb == "end":
            for field in ("makeRoom", "temp", "tail"):
                ops = result.get(field, [])
                if not isinstance(ops, list):
                    return False
                for op in ops:
                    receipt = obj(obj(op).get("receipt"))
                    if obj(op).get("op") == "sell" and "handSlot" in receipt:
                        sales.append((op.get("uid"), receipt))
        if ("handSaleEvidence" in row) != direct or ("endHandSales" in row and verb != "end"):
            return False
        proofs = [row["handSaleEvidence"]] if direct else row.get("endHandSales", [])
        if not isinstance(proofs, list) or len(proofs) != len(sales):
            return False
        for (uid, receipt), ev in zip(sales, proofs):
            if not isinstance(ev, dict) or not all(positive(ev.get(k)) for k in (
                    "actionId", "taskId", "recognitionId", "uid", "round", "hudSec", "leftMs", "requiredMs")):
                return False
            aid, slot, limit = ev["actionId"], receipt.get("handSlot"), prep_limit(mode, rnd)
            when = actions.get(aid)
            if (limit is None or aid in used or not epoch(prior) or not epoch(now) or not epoch(when)
                    or not prior < when <= now or (last is not None and when <= last)
                    or not _identity(row.get("commandId")) or ev.get("commandId") != row["commandId"]
                    or ev.get("node") != "HandSale.Click" or ev["round"] != rnd
                    or not positive(uid) or ev["uid"] != uid or type(ev.get("slot")) is not int
                    or slot != ev["slot"] or not _sale_receipt("HandSale.Click", receipt, rnd, None)
                    or not _identity(ev.get("operatorId")) or ev.get("identityVerified") is not True
                    or ev.get("pcPressChecked", False) is not (device == "pc")
                    or desktop_sale_evidence.unverified(ev.get("scores")) is not None
                    or ev.get("localOnly") is not False or ev["hudSec"] > limit
                    or type(ev.get("spentMs")) is not int or ev["spentMs"] < 0
                    or ev.get("afterSec") != (26 if rnd in (14, 15) else 12)
                    or ev["spentMs"] > (when - max(prior, last or prior))*1000 + 10
                    or (number(left) and ev["spentMs"] + ev["leftMs"] > left*1000 + 10)
                    or not ev["requiredMs"] < ev["leftMs"] <= ev["hudSec"]*1000):
                return False
            before = prior
            last_done = when
            if lifecycle is not None:
                interval = _hand_interval(lifecycle, ev, when)
                if not interval or not number(left):
                    return False
                before, last_done = interval
                if not max(prior, last or prior) <= before <= last_done <= now:
                    return False
            # The proof clock was read between Starting and dispatch. HUD
            # refreshes can only reduce the deadline of subsequent actions.
            if deadline is not None and before + ev["leftMs"]/1000 > deadline + .1:
                return False
            cap = when + ev["leftMs"]/1000
            deadline = min(deadline, cap) if deadline is not None else cap
            # HandSale.Click has a 200 ms post-delay. The earlier reserve
            # only applies to a direct sale, not to each nested END action.
            required = ev["afterSec"]*1000 + 200
            if direct:
                # The initial END snapshot may predate several slot refills.
                hand = obj(obj(row.get("state")).get("self")).get("hand")
                reserve = row.get("reserveSec")
                if (not isinstance(hand, list) or len(hand) != 10 or not number(reserve)
                        or reserve < ev["afterSec"]
                        or obj(hand[slot]).get("kind") != "chess" or not positive(hand[slot].get("uid"))
                        or hand[slot]["uid"] != uid or hand[slot].get("id") != ev["operatorId"]):
                    return False
                required = max(required, reserve*1000 - ev["spentMs"])
            if abs(ev["requiredMs"] - required) > 1:
                return False
            last = last_done
            used.add(aid)
        prior = None if _is_ready(row) else now
    return used == set(actions) and (lifecycle is None or used == set(lifecycle))


def _sale_ledger(rows, errors, worker=()):
    """Track._new never recycles a sold UID, even after a buy, merge or rescan."""
    sold, echoes, final = set(), Counter(), Counter()
    retired = set()
    for row in rows:
        rnd, kind, result = row.get("round"), row.get("decision"), row.get("result")
        if kind in ENTRY or kind in ("match end", MANUAL_ROSTER) or _interrupted(row):
            # Never compare a later tracker to pre-attach or rolled-back state.
            retired.clear()
        if not positive(rnd):
            continue
        if kind == "make room" and isinstance(result, list):
            echoes.update(_room_sales(row))
            continue
        if kind != "prep" or not isinstance(result, dict):
            continue
        cmd = obj(row.get("command"))
        verb = cmd.get("name")
        if verb in ("sell", "g.sell"):
            operations = [(None, cmd.get("uid"), result)]
        elif verb == "end":
            operations = [(key, op.get("uid"), obj(op.get("receipt")))
                          for key in ("makeRoom", "temp", "tail") if isinstance(result.get(key), list)
                          for op in result[key] if obj(op).get("op") == "sell"]
        else:
            operations = []
        if retired:
            # The state precedes this command (including all nested end
            # operations). Only UID-bearing holdings are identity evidence.
            own = obj(obj(row.get("state")).get("self"))
            reappeared = {obj(piece)["uid"] for area in ("hand", "temp", "board")
                          if isinstance(own.get(area), list) for piece in own[area]
                          if positive(obj(piece).get("uid")) and piece["uid"] in retired}
            # Preserve the existing duplicateSaleUid diagnosis for a resale.
            if reappeared.difference(uid for _, uid, receipt in operations
                                     if positive(uid) and _receipt_round(receipt, rnd)):
                errors.add("soldUidPresent")
        for key, uid, receipt in operations:
            if not positive(uid) or not _receipt_round(receipt, rnd):
                continue
            if key == "makeRoom":
                identity = rnd, uid, json.dumps(receipt, sort_keys=True)
                final[identity] += 1
                if echoes[identity]:
                    echoes[identity] -= 1
            if key is None and _sale_target_conflict(row, uid, receipt):
                errors.add("saleTargetMismatch")
            if _sale_estimate_conflict(receipt):
                errors.add("saleEstimateMismatch")
            if uid in sold:
                errors.add("duplicateSaleUid")
            sold.add(uid)
            retired.add(uid)
    # stdout and decisions are projections of the same make-room event.
    # Their multiplicities must each fit the final receipts independently.
    reported = Counter(key for row in worker for key in _room_sales(row))
    if any(echoes.values()) or reported - final:
        errors.add("saleEchoMissing")


def _receipted_inputs(rows, changes, *, check_claims=True, errors=None):
    # Movement has its own multi-step audit. Never let a new preparation,
    # recovery or wait inherit an earlier unclaimed transaction.
    pending = [(t, name) for t, name in changes if GESTURES[name] != "move"]
    cursor = 0
    active = None
    for row in rows:
        kind, now = row.get("decision"), row.get("t")
        if kind not in ("prep start", "prep", "prep recovery", "waiting for battle result", "match end"):
            continue
        if not epoch(now):
            return False
        first = cursor
        while cursor < len(pending) and pending[cursor][0] <= now:
            cursor += 1
        if check_claims:
            operation, count = _claimed_inputs(row)
            if count and count > sum(GESTURES[name] == operation for _, name in pending[first:cursor]):
                if errors is not None:
                    errors.add("receiptInputMissing")
                return False
        if first != cursor and (active != row.get("round") or not _owns_inputs(row, pending[first:cursor])):
            return False
        if kind == "prep start":
            active = row.get("round")
        elif kind == "waiting for battle result" or _is_ready(row) or _recovery_request(row):
            active = None
    return cursor == len(pending)


def _input_order(rows, timeline, start, end, updated, rounds, errors, *, require_receipts=False,
                 check_claims=False):
    """Bound preparation inputs by the last Ready and the next preparation.

    A scan-clock shortcut has no prep start and sends only Ready. Never
    infer a preparation window from an arbitrary gap between two clicks.
    """
    if not epoch(start):
        return
    last = max((t for t in (end, updated) if epoch(t)), default=None)
    if last is None:
        return
    events = sorted(e for e in timeline if start <= e[0] <= last)
    inputs = [(t, n) for t, k, n in events if k == "input"]
    stops = [r["t"] for r in rows if _interrupted(r) and epoch(r.get("t"))]
    for t, kind, _ in events:
        if kind == "stop" and (not epoch(end) or t <= end):
            errors.add("interruption")
            stops.append(t)
        elif kind == "failedRecovery" and inputs and t < inputs[-1][0]:
            # A failed reconnect does not itself prove a completed stop.
            errors.add("recoveryUnverified")
    if stops and inputs and min(stops) < inputs[-1][0]:
        errors.add("inputAfterStop")
    changes = [(t, n) for t, n in inputs if n in GESTURES]
    if require_receipts and (any(kind == "failedSale" for _, kind, _ in events)
                             or not _receipted_inputs(rows, changes, check_claims=check_claims, errors=errors)):
        errors.add("inputReceipt")
    anchors = [t for t, kind, _ in events if kind == "ready"]
    if len(anchors) == len(rounds):
        for i, (result, anchor) in enumerate(zip(rounds, anchors)):
            until = last
            if i+1 < len(rounds):
                nxt = [r for r in rows if r.get("round") == rounds[i+1]["round"]]
                opened = next((r.get("t") for r in nxt if r.get("decision") == "prep start"), None)
                if epoch(opened):
                    until = opened - .001
                elif any(r.get("decision") == "prep recovery" or r.get("decision") == "prep"
                         and obj(r.get("command")).get("name") != "ready" for r in nxt):
                    # Older partial traces may have an end layout but no
                    # opening marker. Only cover this round's known events.
                    until = max((r["t"] for r in rows if r.get("round") == result["round"]
                                 and epoch(r.get("t")) and r.get("decision") in
                                 ("waiting for battle result", "prep", "prep recovery")), default=anchor)
                else:
                    until = anchors[i+1]
            if any(anchor < t <= until for t, _ in changes):
                result["flags"] = sorted(set(result["flags"]) | {"inputAfterReady"})
                errors.add("inputAfterReady")
    prior = start
    for row in rows:
        now, kind = row.get("t"), row.get("decision")
        if not epoch(now) or kind not in ("prep start", "prep", "prep recovery"):
            continue
        result = obj(row.get("result"))
        if kind == "prep recovery" and result.get("reason") == "hand_sale_mismatch":
            # sell_hand raises SaleNotSent only when no sale action ran,
            # including a failed click. Open/Dismiss inspection is harmless.
            if any(prior < t <= now and n == "HandSale.Click" for t, _, n in events):
                errors.add("recoveryUnverified")
        if (kind == "prep" and obj(row.get("command")).get("name") == "refresh"
                and result.get("clicked") is True
                and sum(prior < t <= now and GESTURES[n] == "refresh" for t, n in changes) > 1):
            errors.add("duplicateRefresh")
        prior = now


def _tactic_point(detail, slot, confirm):
    """The in-memory node always specifies Click, even on the PC overlay."""
    box, point = detail["box"], detail["detail"]["point"]
    if (detail.get("action") != "Click" or not isinstance(box,list) or len(box)!=4
            or not isinstance(point,list) or len(point)!=2 or not all(type(i) is int for i in box+point)):
        return False
    x,y,w,h = box
    col, row = slot%3, slot//3
    a,b,width,height = (173,307,289,62) if confirm else (277,127,180,56)
    a,b = a+342*col, b+297*row
    return (a <= x <= point[0] < x+w <= a+width and b <= y <= point[1] < y+h <= b+height)


def _tactic_prediction(draft, slot):
    """Verify the adapter's card offset and selected probability when recorded."""
    alpha = draft["alphaArk"]
    if (type(alpha["count"]) is not int or type(alpha["action"]["idx"]) is not int
            or type(draft["command"]["slot"]) is not int):
        return False
    if "actionId" in draft:
        _kit_path()
        from harness.core.actions import ACT
        if not positive(draft["actionId"]) or draft["actionId"] != ACT["CARD"] + slot:
            return False
    if "probability" in alpha:
        probability = alpha["probability"]
        if type(probability) not in (int, float) or not 0 <= probability <= 1:
            return False
    return True


def _tactic_schedule(draft, handoff, read, submit, confirm):
    """Cross-check the 084 native delays against independent monotonic observations."""
    rec = draft["result"]
    match = draft["state"]["match"]
    proof = rec["tacticTiming"]
    checks = proof["checks"]
    dispatch = proof["inputChecks"]
    # The card action is made after Read and inference. A confirmation frame
    # cannot be observed until the 325 ms post-pick delay has completed.
    inference = draft.get("inferMs", 0)
    if (not number(inference) or inference < 0
            or inference > (submit-read)*1000 + 2
            or inference > checks[1]["observedMs"]-checks[0]["checkedMs"]+2
            or checks[2]["observedMs"]-checks[1]["checkedMs"]-dispatch[0]["waitMs"] < 300
            or round((draft["t"]-confirm)*1000) < 225):
        return False
    # Python equality accepts integer-valued floats and bools as slot numbers.
    if (any(type(v) is not int for v in (match["round"], rec["round"], rec["before"]["round"],
                rec["card"]["idx"], handoff["round"], handoff["result"]["slot"]))
            or any(key in handoff for key in ("commandId","command","actionId","action"))
            or match["sp"].get("taken") is not None or rec["card"]["soldOut"] is not False):
        return False
    return all(type(c["idx"]) is int and isinstance(c["id"], str) and c["id"].strip()
               for c in match["sp"]["cards"])


def _tactic_chain(rows, native, mode, band, stages, *, require_dispatch=False, bounds=None, strict=False,
                  ordered=False):
    """Every selection needs native evidence and a matching return to preparation."""
    from desktop_tactic_clock import valid_clock
    rounds = {"mode_multi_funny":(3,9), "mode_multi_normal":(6,9),
              "mode_multi_hard":(3,9,11), "mode_multi_abyss":(3,9,11)}
    try:
        strict = strict or ordered
        if strict:
            if not require_dispatch or bounds is None:
                return False
            for row in rows:
                # Bounty and supply also use "card". Only a six-slot tactic
                # selection must always be accompanied by its own receipt.
                cards = obj(obj(obj(row.get("state")).get("match")).get("sp")).get("cards")
                if (row.get("decision")!="tactic draft" and obj(row.get("command")).get("name")=="card"
                        and isinstance(cards,list) and any(obj(c).get("kind")=="tactic" for c in cards)):
                    return False
        marked = [(i,r) for i,r in enumerate(rows) if r.get("decision") in ("tactic draft","tactic handoff")
                  or "tacticTiming" in obj(r.get("result"))]
        if len(marked)%2 or len(native)!=2*len(marked):
            return False
        native = sorted(native, key=lambda e:(e[0],e[1]["action_id"]))
        last, ids = 0, set()
        for j in range(0,len(marked),2):
            i,draft = marked[j]
            k,handoff = marked[j+1]
            rnd, cmd = draft["round"], draft["commandId"]
            state, rec, alpha = draft["state"], draft["result"], draft["alphaArk"]
            match, slot = state["match"], rec["slot"]
            cards, proof = match["sp"]["cards"], rec["tacticTiming"]
            if (draft["decision"]!="tactic draft" or draft["screen"]!="card" or not positive(rnd)
                    or rnd not in rounds[mode] or rnd <= last or not isinstance(cmd,str) or not cmd
                    or state["config"]["modeId"] != mode or state["self"]["bandId"] != band
                    or stages!={match["stageId"]} or match["round"]!=rnd or match["spRound"] is not True
                    or type(slot) is not int or not 0 <= slot < 6 or not isinstance(cards,list) or len(cards)!=6
                    or any(c["kind"]!="tactic" or c["idx"]!=idx or not c["id"] or type(c["soldOut"]) is not bool
                           for idx,c in enumerate(cards)) or cards[slot]["soldOut"] or sum(c["soldOut"] for c in cards)>3
                    or alpha["ok"] is not True or alpha["action"]!={"kind":"card","idx":slot}
                    or alpha["count"]!=sum(not c["soldOut"] for c in cards)
                    or draft["command"]!={"name":"card","slot":slot} or draft["action"]!=f"card{slot}"
                    or not valid_clock(proof,mode,rnd) or rec["card"]!=cards[slot] or rec["cardId"]!=cards[slot]["id"]
                    or rec["submitted"] is not True or rec["round"]!=rnd
                    or rec["before"]!={"screen":"tacticSelection","round":rnd}
                    or rec["steps"]!=[*TACTIC_NODES[1:],"Draft.Submitted"]):
                return False
            follow = handoff["result"]
            if (handoff["decision"]!="tactic handoff" or handoff["screen"]!="preparation"
                    or handoff["round"]!=rnd or follow["modeId"]!=mode or follow["sourceCommandId"]!=cmd
                    or follow["slot"]!=slot or follow["cardId"]!=rec["cardId"]
                    or not positive(follow["readSeconds"]) or not positive(follow["entrySeconds"])
                    or not follow["readSeconds"] <= follow["entrySeconds"] <= prep_limit(mode,rnd)
                    or not epoch(draft["t"]) or not epoch(handoff["t"]) or handoff["t"] <= draft["t"]
                    or any(_interrupted(r) or "commandId" in r or r.get("decision") in ("prep start","starting battle")
                           for r in rows[i+1:k])):
                return False
            records = native[2*j:2*j+4]
            if require_dispatch:
                from desktop_tactic_dispatch import valid_inputs
                if not valid_inputs(proof, [event for _, event in records[2:]]):
                    return False
            for n,(at,event) in enumerate(records):
                if (event["name"] != TACTIC_NODES[n] or event["success"] is not True or not epoch(at)
                        or not positive(event["action_id"]) or event["action_id"] in ids
                        or (n<2 and event["action"]!="DoNothing") or (n>=2 and not _tactic_point(event,slot,n==3))):
                    return False
                ids.add(event["action_id"])
            read, submit, pick, confirm = [at for at,_ in records]
            if strict and not _tactic_schedule(draft,handoff,read,submit,confirm):
                return False
            if ordered:
                # The passive Read is logged after its last check. Submit
                # runs before the next observation starts. This wall-clock
                # span fits *inside* that monotonic interval, modulo integer
                # milliseconds in both sources. run_action for a Click is
                # logged after the gesture, not when its input was armed.
                checks = proof["checks"]
                if round((submit-read)*1000) > checks[1]["observedMs"]-checks[0]["checkedMs"]+2:
                    return False
            if bounds is not None:
                # TacticSubmit runs synchronously. Both recognition and node
                # completion belong between submission and Live.log. Native
                # logs are millisecond precision and can share a timestamp.
                if not _tactic_prediction(draft, slot):
                    return False
                for n,(at,event) in enumerate(records[2:],1):
                    seen, done = bounds[event["action_id"]]
                    if not submit <= seen <= at <= done <= draft["t"] + .001:
                        return False
                    if ordered:
                        # A recognition cannot finish before its own check.
                        # The confirm check starts after Pick's node delay.
                        began = submit if n==1 else bounds[records[2][1]["action_id"]][1]
                        if round((seen-began)*1000)+2 < checks[n]["checkedMs"]-checks[n]["observedMs"]:
                            return False
            # The native pipeline waits 325 ms after the pick before it
            # can recognize a confirmation. Leave room for log precision.
            if (round((confirm-pick)*1000) < 300 or any(
                    b[1]["action_id"] <= a[1]["action_id"] for a,b in zip(records,records[1:]))):
                return False
            previous = [r["t"] for r in rows[:i] if r.get("decision")=="starting battle" and r.get("round")==rnd-1]
            checks = proof["checks"]
            if (len(previous)!=1 or not previous[0]<read<=submit<=pick<confirm<draft["t"]
                    or any(r.get("round")==rnd and r.get("decision") in ("prep","starting battle") for r in rows[:i])
                    or not any(r.get("round")==rnd and r.get("decision")=="starting battle" for r in rows[k+1:])
                    or (confirm-read)*1000 >= checks[0]["leftMs"]
                    or any(abs((at-read)*1000-(checks[n]["checkedMs"]-checks[0]["checkedMs"]))>1000
                           for n,at in ((1,pick),(2,confirm)))):
                return False
            last = rnd
        return True
    except (AttributeError,KeyError,TypeError,IndexError,ValueError,OverflowError,ImportError):
        return False


def _tactic_times(rows):
    """Invoke only after the native events and both log projections agree."""
    result = []
    for row in rows:
        if row.get("decision")!="tactic draft":
            continue
        proof = row["result"]["tacticTiming"]
        read, pick, confirm = proof["checks"]
        first, last = proof["inputChecks"]
        result.append(dict(round=row["round"], readMs=read["checkedMs"],
                           pickMs=pick["checkedMs"]-pick["observedMs"],
                           confirmMs=confirm["checkedMs"]-confirm["observedMs"],
                           dispatchWaitMs=first["waitMs"]+last["waitMs"],
                           throughConfirmMs=confirm["checkedMs"]+last["waitMs"],
                           remainingMs=last["remainingMs"]))
    return result


def _rack_ready(row):
    """Check the original equipment suggestion separately from the Ready receipt."""
    state = obj(row.get("state"))
    own = obj(state.get("self"))
    rnd = row.get("round")
    proposal = obj(row.get("proposedCommand"))
    action = obj(obj(row.get("alphaArk")).get("action"))
    field = own.get("deployField")
    if (row.get("decisionSource") != "rack-guard" or not _is_ready(row)
            or row["command"] != {"name": "ready"} or row.get("action") != "ready"
            or row.get("actionId") is not None or row.get("proposedAction") != "equip"
            or not positive(rnd) or obj(state.get("match")).get("round") != rnd
            or rnd not in (14, 15) or field not in ("bossLeft", "bossRight")
            or row.get("rackGuard") != dict(task="proposal", reason="leader", field=field)
            or own.get("canReady") is not True or not positive(own.get("deployCount"))
            or action.get("kind") != "equip" or not positive(action.get("item"))
            or not positive(action.get("target")) or action["item"] == action["target"]
            or proposal != dict(name="equip", itemUid=action["item"], targetUid=action["target"])):
        return False
    temp, hand, board = (own.get(k) for k in ("temp", "hand", "board"))
    if not all(isinstance(area, list) for area in (temp, hand, board)):
        return False
    return (sum(obj(p).get("uid") == action["item"] and obj(p).get("kind") == "item" for p in temp[:5]) == 1
            and sum(obj(p).get("uid") == action["target"] and obj(p).get("kind") == "chess"
                    for p in hand + board) == 1)


def _is_ready(row):
    return (row.get("decision") == "prep" and
            obj(row.get("command")).get("name") in ("ready", "end"))


def _recovery_request(row):
    result = obj(row.get("result"))
    return row.get("decision") == "prep recovery" and ("ready" in result or result.get("continuation") == "ready")


def _extra_ready(row):
    """Use only fields shared by Live.log's decision and stdout projections."""
    kind, action = row.get("decision"), row.get("action")
    result = obj(row.get("result"))
    # A move cycle also invokes ready_battle. It cannot accompany the
    # required prep/recovery receipt as an uncounted second Ready.
    if kind == "move cycle" and action == "ready":
        return True
    # A wait-battle result can carry startedRound too. Within preparation
    # it belongs exclusively to Ready, even if the receipt was truncated.
    direct = ("readyProof" in result or
              "startedRound" in result and (kind == "prep" or "submitted" in result))
    nested = isinstance(result.get("ready"), dict)
    return ((direct and (kind != "prep" or action != "ready"))
            or (nested and kind != "prep recovery" and (kind != "prep" or action != "end"))
            or nested and "ready" in result["ready"])


def _stopped_status(status, mumu_supply):
    """Only treat known worker messages as evidence. Legacy reports may omit them."""
    message = status.get("message")
    if status.get("unverifiedDeployments") or message in (
            "已收到停止请求", "桌面助手已退出，已停止接管", "无法核对桌面助手状态，已停止接管",
            "游戏窗口已失焦或变更，已停止", "模拟器当前前台不是官服明日方舟，已停止"):
        return True
    if status.get("state") != "done" or not isinstance(message, str):
        return False
    if message in ("正在整备", "正在就绪", "本轮就绪未能确认，请检查游戏画面",
                   "保留阵容后的就绪回执待核对，正在退出", "未取得两张独立且一致的整备画面，未拖动或请求就绪",
                   "部署前画面未核实，未拖动", "部署未核实，等待复核棋盘，未重复拖动"):
        return True
    if mumu_supply:
        from desktop_mumu_supply_view import HANDOFF
        if message == HANDOFF or re.fullmatch(
                r"道具补给由队友决策中，已占 [0-9]+ 格，余 [0-9]+ 秒。尚未验证本人确认页，请接手", message):
            return True
    result = re.fullmatch(r"(本局已完成|本局中断)，通过 ([0-9]+) 回合，未开启下一局", message)
    if not result:
        return False
    outcome = "completed" if result[1] == "本局已完成" else "interrupted"
    return status.get("outcome") != outcome or str(status.get("passedRounds")) != result[2]


def _duplicate_observation(result, proof, checks):
    """Only the middle observation may be discarded. The accepted pair remains mandatory."""
    from desktop_bench_review import duplicate_recovery_source
    trace = result.get("recoveryFrames")
    scope = dict(mode="joint",device="adb",token="127.0.0.1:16384",modeId="mode_multi_abyss")
    if (result.get("recoverySource")!="mumu_frostleaf_duplicate"
            or not duplicate_recovery_source(scope,proof)
            or type(trace) is not list or len(trace)!=3):
        return False
    for i, sample in enumerate(trace):
        if (type(sample) is not dict or set(sample)!={"status","atMs","frame","seconds"}
                or type(sample["atMs"]) is not int or type(sample["seconds"]) is not int
                or sample["status"]!=("duplicate" if i==1 else "verified")):
            return False
        check = checks[int(i==2)]
        if (sample["seconds"]!=check["seconds"] or sample["frame"]!=check["frame"]
                or i!=1 and sample["atMs"]!=check["atMs"]
                or i and sample["atMs"]-trace[i-1]["atMs"]<150):
            return False
    return True


def _deployment_fallback(row):
    """Bind a pre-drag timeout to the two post-failure HUD reads, never a move."""
    from desktop_move_guard import valid_no_input

    result = obj(row.get("result"))
    proof = obj(result.get("moveProof"))
    missing = obj(proof.get("noInput"))
    board = obj(result.get("verifiedBoard"))
    checks = result.get("checks")
    if (row.get("decision") != "prep recovery" or row.get("screen") != "preparation"
            or any(k in row for k in ("command", "commandId", "moveProof"))
            or any(k in result for k in ("scan", "submitted", "receipt", "budgetTransition"))
            or result.get("continuation") != "ready" or result.get("inputReplayed") is not False
            or not obj(result.get("ready")) or not number(row.get("timeLeftSec")) or row["timeLeftSec"] < 5
            or not valid_no_input(proof, result.get("command"))
            or type(result.get("game")) is not int or result["game"] != missing["game"]
            or result.get("commandId") != missing["commandId"] or result.get("cause") != missing["reason"]
            or not positive(row.get("round")) or row["round"] != proof["round"] or row["round"] in (14, 15)
            or board.get("modeId") != proof["modeId"] or board.get("stageId") != proof["stage"]
            or not positive(board.get("round")) or board["round"] != proof["round"]
            or not positive(board.get("deployed")) or not positive(board.get("cap"))
            or board.get("deployed") != proof["count"] or board.get("cap") != proof["cap"]
            or not isinstance(checks, list) or len(checks) != 2):
        return False
    prior = missing["seconds"]
    # These clocks belong to a single preparation. Neither the failed drag
    # nor the Ready reads can start a new, longer countdown.
    limit = prep_limit(proof["modeId"], row["round"])
    ready = obj(obj(result["ready"]).get("readyProof"))
    if limit is None or prior > limit or not _ready_identity(ready, proof["modeId"]):
        return False
    for check in checks:
        if not isinstance(check, dict):
            return False
        sec, frame, at = check.get("seconds"), check.get("frame"), check.get("atMs")
        if (type(sec) is not int or not 5 < sec <= prior or missing["seconds"]-sec > 6
                or type(at) is not int or not 0 <= at <= 5000 or not isinstance(frame, str)
                or not re.fullmatch("[0-9a-f]{64}", frame)
                or any(type(check.get(k)) is not type(v) or check.get(k) != v for k, v in board.items())):
            return False
        prior = sec
    if ("recoveryFrames" in result or "recoverySource" in result) and not _duplicate_observation(result,proof,checks):
        return False
    return (checks[0]["frame"] != checks[1]["frame"]
            and row["timeLeftSec"] <= checks[1]["seconds"] + .1
            and ready["hudSeconds"][0] <= prior
            and ready["clickBudgetMs"] <= row["timeLeftSec"]*1000 + 1
            and 150 <= checks[1]["atMs"] - checks[0]["atMs"] <= 4000)


def _rank_calibration(records, start, ready_start, deployed):
    """The failed board read must still be current when Ready starts.

    A dirty scan logs a second summary. Do not filter by round first, since
    that could join calibration to Ready across another round or session.
    The full name/catalog check stays in desktop_joint._only_rank_issues.
    """
    if not positive(deployed) or not epoch(ready_start):
        return False
    end = next((i for i, event in enumerate(records) if event is start), 0)
    if not end:
        return False
    dirty = records[end-1].get("decision") == "holdings refresh"
    first = end - (2 if dirty else 1)
    if first < 0 or records[first].get("decision") != "calibration":
        return False
    result = obj(records[first].get("result"))
    reads = obj(result.get("reads"))
    if not _identity(reads.get("board")):
        return False
    for event in records[first:end]:
        details = obj(event.get("result"))
        if (not positive(event.get("round")) or event["round"] != start.get("round")
                or event.get("screen") != "preparation" or _interrupted(event)
                or not epoch(event.get("t")) or event["t"] > ready_start + .05
                or any(k in event for k in ("commandId", "command", "action"))
                or details.get("applied") is not False or details.get("reads") != reads):
            return False
    board = result.get("unresolvedBoard")
    if not isinstance(board, list) or not 0 < len(board) <= deployed:
        return False
    issues = []
    for piece in board:
        unit = obj(piece)
        base, ids = unit.get("baseId"), unit.get("candidateIds")
        if (unit.get("kind") not in (None, "chess") or unit.get("id") is not None
                or not _identity(unit.get("name")) or not _identity(base) or not base.endswith("_a")
                or not isinstance(ids, list) or len(ids) != 2 or base not in ids or base[:-1]+"b" not in ids
                or any(type(unit.get(k)) is not int or unit[k] < 0 for k in ("row", "col"))):
            return False
        issues.append(f"board:{unit['row']},{unit['col']}: exact identity unresolved")
    return len(set(issues)) == len(issues) and issues == result.get("issues")


def _recovery_evidence(row):
    """Respect the two different recovery paths before and after a full scan."""
    result = obj(row.get("result"))
    reason, transition = result.get("reason"), result.get("budgetTransition")
    if result.get("inputReplayed") is not False:
        return False
    ready = _recovery_request(row)
    if reason == "deployment_not_sent":
        return _deployment_fallback(row)
    if "moveProof" in result or "checks" in result:
        return False
    if reason not in ("layout_picker_missing", "hand_sale_mismatch"):
        if transition is not None or "scan" in result or "interruptedLayout" in row:
            return False
        if reason == "rank_unverified":
            return ready and result.get("continuation") == "ready" and bool(obj(result.get("ready")))
        if reason == "shop_confirmation":
            return result.get("continuation") == ("ready" if ready else "rescan")
        return (reason in ("shop_preflight", "picker_missing") and not ready
                and "continuation" not in result and "verifiedBoard" not in result)
    if (result.get("continuation") != ("ready" if ready else "redecide")
            or transition not in (None, "before_scan", "after_scan") or (transition and not ready)):
        return False
    if not ready or transition == "after_scan":
        scan = obj(result.get("scan"))
        reads = scan.get("reads")
        if (scan.get("boardSource") != "screen" or scan.get("applied", True) is not True
                or not isinstance(reads, (dict, list)) or len(reads) != 3
                or not all(k in reads for k in ("board", "hand", "temp"))):
            return False
        if ready and (not number(row.get("timeLeftSec"))
                      or row["timeLeftSec"] > (26 if row["round"] in (14, 15) else 12)):
            return False
    elif "scan" in result:
        return False
    command = obj(result.get("command"))
    if reason == "hand_sale_mismatch":
        return command.get("name") == "sell" and positive(command.get("uid")) and "interruptedLayout" not in row
    step, completed = obj(result.get("interruptedStep")), result.get("completed")
    stage = step.get("stageId")
    if (command.get("name") != "end" or not stage or not positive(step.get("round"))
            or step["round"] != row["round"] or step.get("handSlot") is not None
            or (ready and stage != obj(result.get("verifiedBoard")).get("stageId"))
            or not isinstance(completed, list)):
        return False
    for action in completed:
        receipt = obj(obj(action).get("receipt"))
        if (receipt.get("submitted") is not True or receipt.get("stageId") != stage
                or receipt.get("round", row["round"]) != row["round"]):
            return False
    if "interruptedLayout" in row:
        mark = obj(row["interruptedLayout"])
        if (mark.get("status") != ("interrupted" if ready else "rescanned")
                or mark.get("shortCompleted") is not False or not mark.get("commandId")):
            return False
    return True


def _kit_path():
    root = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", Path(__file__).resolve().parents[1]))
    kit = str((root/".runtime/ark-full/ArkHarness").resolve())
    if kit not in sys.path:
        sys.path.insert(0, kit)
    return root


def _candidate_marked(row):
    return "candidateGuard" in obj(row.get("alphaArk"))


def _candidate_evidence(row):
    """AlphaBackend records the same model view it sent to the sidecar.

    Check the replacement against that observation and the controller's
    pre-override command. Logs do not contain the full vector of logits.
    """
    try:
        _kit_path()
        from desktop_candidates import DICE, validate_result
        from harness.adapters.alpha import decode, MOVE, EQUIP
        from harness.core.actions import action_name
        state, result = row["state"], row["alphaArk"]
        if (row.get("decision") != "prep" or not row.get("commandId") or result["ok"] is not True
                or state["config"]["modeId"] not in MODES or not positive(state["match"]["round"])
                or state["match"]["round"] != row["round"]):
            return False
        validate_result(state, result)
        own, guard, selected = state["self"], result["candidateGuard"], result["action"]
        # In the bundled candidate generator each consumable dice item can
        # target every operator on the board and in hand, including DIY units.
        dice = sum(obj(p).get("kind") == "item" and p.get("id") == DICE for p in own["temp"][:5])
        carriers = sum(obj(p).get("kind") == "chess" for p in own["hand"] + own["board"])
        if (guard["blocked"] != dice * carriers or selected["kind"] not in (
                "buy", "sell", "refresh", "level", "freeze", "equip", "field", "bench", "end")):
            return False
        code, expected = decode(selected, own)
        command = row["command"]
        source = row.get("decisionSource")
        if not source:
            return (command == expected and "proposedCommand" not in row
                    and row.get("actionId", code) == code)
        proposed_name = {MOVE: "move", EQUIP: "equip"}.get(code) or action_name(code)
        if (row.get("proposedCommand") != expected or type(row.get("proposedActionId")) is not int
                or row["proposedActionId"] != code or row.get("proposedAction") != proposed_name):
            return False
        if source == EQUIP_CLOCK:
            return valid_equipment_window(row, None)
        if source in ("clock", hand_guard.SOURCE):
            return command == {"name": "ready"}
        if source == "rack-guard":
            return _rack_ready(row)
        if source == "facing-guard":
            return expected.get("name") == "move" and command == {"name": "ready"}
        if source == "shop-guard":
            return expected.get("name") == "buy" and command == {"name": "ready"}
        if source == economy.SOURCE:
            return command == {"name": "end"}
        if source == "core-guard":
            return command in ({"name": "ready"}, {"name": "end"})
        if source == "style" and expected["name"] == command["name"] == "buy":
            slots = own["shop"]["slots"]
            old, new = expected["slot"], command["slot"]
            return (type(old) is int and type(new) is int and old != new and min(old, new) >= 0
                    and slots[old]["price"] == slots[new]["price"])
        return False
    except (ImportError, OSError, RuntimeError, KeyError, TypeError, ValueError, IndexError,
            AttributeError, StopIteration, OverflowError):
        return False


def _unresolved_draft(rows, rnd, mode):
    """Carry an explicit draft through a scan-only Ready in this round."""
    pending = False
    for row in rows:
        view = obj(row.get("state"))
        own, match, config = (obj(view.get(k)) for k in ("self", "match", "config"))
        if positive(match.get("round")) and match["round"] == rnd and (not mode or config.get("modeId") == mode):
            if "commandDrafts" in own or "commandDraft" in own:
                pending = has_draft(view, rnd, mode)
            if obj(view.get("pending_equipment_reward")).get("kind") == "command":
                pending = True
        if row.get("decision") in ("prep", "starting battle") or _recovery_request(row):
            if pending:
                return True
    return False


def _leaked_dice(row):
    action = obj(obj(row.get("alphaArk")).get("action"))
    command = obj(row.get("command"))
    if action.get("kind") != "equip" and command.get("name") != "equip":
        return False
    rack = obj(obj(row.get("state")).get("self")).get("temp")
    if not isinstance(rack, list):
        return False
    return any(obj(p).get("id") == "chess_item_5_06_e_a" and p.get("kind") == "item"
               and positive(p.get("uid")) and p["uid"] in (action.get("item"), command.get("itemUid"))
               for p in rack[:5])


def _hand_evidence(row, records):
    """A full-hand reserve extends direct Ready only for the proposed item."""
    detail, state = obj(row.get("handGuard")), obj(row.get("state"))
    proposal, alpha = obj(row.get("proposedCommand")), obj(row.get("alphaArk"))
    own = obj(state.get("self"))
    info = hand_guard.identify(proposal, own)
    if (row.get("command") != {"name": "ready"}
            or detail.get("status") != "confirmed" or not info or alpha.get("ok") is not True
            or any(detail.get(k) != value or type(detail.get(k)) != type(value) for k, value in info.items())
            or alpha.get("action") != dict(kind="equip", item=info["itemUid"], target=info["targetUid"])
            or not isinstance(own.get("shop"), dict) or any(own["shop"].get(k) for k in (
                "rewardPhase", "rewardPending", "rewardOffer", "levelPreview"))
            or not number(detail.get("leftSec")) or not number(row.get("timeLeftSec"))
            or any(k in obj(row.get("result")) for k in ("sidecar", "layout", "ready", "rosterUids"))):
        return False
    clock, boss = PrepClock(), row["round"] in (14, 15)
    for prior in records:
        if prior is row:
            break
        if prior.get("decision") == "prep start":
            clock.observe(prior)
    # Both eligible equipment costs meet or exceed the 30s sample ceiling.
    base = clock.reserve(proposal, detail["leftSec"], rnd=row["round"], boss=boss, view=state)
    scan = round(clock.recovery_reserve(boss=boss) - clock.layout_reserve(0, boss=boss), 1)
    total = round(base + scan, 1)
    if (detail.get("baseSec") != base or detail.get("scanSec") != scan or not number(detail.get("reserveSec"))
            or detail.get("reserveSec") != row.get("reserveSec")
            or abs(detail["leftSec"] - row["timeLeftSec"]) > .006):
        return False
    # The worker rounds a comparison made at full precision to milliseconds.
    if row.get("decisionSource") == "clock":
        return (detail.get("reason") == "fullHandScan" and detail["reserveSec"] == total
                and base <= detail["leftSec"] <= total)
    if (row.get("decisionSource") != hand_guard.SOURCE or detail.get("reason") != "mimicUnavailable"
            or detail["reserveSec"] != base or detail["leftSec"] < total):
        return False
    # Plenty of time remains. Only an independently blocked recruit can
    # justify keeping the normal reserve and bypassing the proposed item.
    try:
        _kit_path()
        from harness.catalog import NEWSIM_CATALOG, load as load_catalog
        gd = load_catalog(NEWSIM_CATALOG).for_mode(state["config"]["modeId"])
        return hand_guard.mimic_unavailable(gd, own, info)
    except (ImportError, OSError, KeyError, ValueError, TypeError, AttributeError, StopIteration):
        return False


def _guarded(row):
    return "coreGuard" in row or row.get("decisionSource") == "core-guard"


def _briefing_pool():
    """Use both catalogs from the selected replay root, including in an unpacked build."""
    import desktop_briefing as briefing
    root = _kit_path()
    from harness.catalog import load
    from harness.planning.rules import Rules
    gd = load(root/".runtime/ark-full/ArkHarness/data/catalog-newsim.json").for_mode(briefing.STANDARD)
    catalog = json.loads((root/"client/data/styles.json").read_text("utf-8-sig"))
    return gd, Rules(gd), catalog


def _briefing_checks(rows, status, style, gd, rules, incomplete):
    import desktop_diagnostics as diagnostics
    disabled = sorted(gd.mode_inactive_bonds.union(incomplete))
    drawn = sorted(set(incomplete) - gd.mode_inactive_bonds)
    missing = diagnostics.unavailable_core(style, rules, disabled)
    counts = {}
    for row in rows:
        if row.get("decision") != "prep":
            continue
        state = row.get("state")
        if not state:
            # The scan-clock shortcut has no observed pre-action state.
            if row.get("decisionSource") != "scan-clock" or "styleCheck" in row:
                return False
            continue
        match = state["match"]
        if ("result" not in row or "pivot" in row or match["bondChoice"] is not None
                or match["disabledBonds"] != disabled or match["drawnDisabledBonds"] != drawn):
            return False
        check = diagnostics.purchase_summary(style, row, gd.raw["chess"])
        check["unavailableCore"] = missing
        if row.get("styleCheck") != check:
            return False
        kind = check["kind"]
        counts[kind] = counts.get(kind, 0) + 1
        if check["coreSold"]:
            counts["lastSold"] = check["coreSold"]
    # Report.record_style also counts idle commands. bool is not an integer count.
    stats = status.get("styleStats")
    return (bool(counts) and stats == {style["id"]: counts}
            and all(type(stats[style["id"]][k]) is int for k in counts if k != "lastSold"))


def _opening_style(req, status, intro, rows, *, strict=False, errors=None):
    """Rebuild a standard briefing fallback before using a different core list.

    The worker trace echoes the opening action. Check the status, later shop
    decisions and the build's actual pool independently of the fallback ID.
    """
    try:
        import desktop_briefing as briefing
        plan = intro["styleSelection"]
        wanted, chosen, reason = plan["requested"], plan["chosen"], plan["reason"]
        incomplete = intro["incompleteBonds"]
        if (not isinstance(wanted, str) or not wanted or not isinstance(chosen, str) or not chosen
                or req["style"] != wanted or status["requestedStyle"] != wanted
                or status["style"] != chosen or status["styleFallbackReason"] != reason
                or not isinstance(incomplete, list) or not all(isinstance(k,str) and k for k in incomplete)
                or len(set(incomplete)) != len(incomplete)
                or briefing.standard_issue(wanted) or briefing.standard_issue(chosen)):
            return None
        for row in rows:
            if row.get("decision") == "prep":
                if ("styleCheck" in row and obj(row["styleCheck"]).get("style") != chosen
                        or "style" in row and row["style"] != chosen):
                    return None
        if strict:
            # Check the saved request before the worker fills in its observed
            # commander and mode. A standard prewarm cannot arm another mode.
            if (not briefing.requested(req) or intro["mode"] != briefing.STANDARD
                    or status["modeId"] != briefing.STANDARD or status["commander"] != intro["band"]
                    or not all(positive(req.get(k)) for k in ("ownerPid", "ownerCreatedUtcFileTime"))
                    or any(req.get(k) is not None for k in ("round", "commander", "modeId", "stageId"))
                    or type(req.get("boardEvidence", False)) is not bool
                    or any(req.get(k, False) is not False for k in
                           ("squad10", "alliance13", "reverse", "allowPivot", "preferReward"))):
                return None
            try:
                gd, rules, catalog = _briefing_pool()
            except (ImportError, OSError, ValueError, KeyError, AttributeError, TypeError, RuntimeError):
                if errors is not None:
                    errors.add("openingPoolUnavailable")
                return None
            original, = [s for s in catalog if s["id"] == wanted and s.get("status") == "rules"
                         and isinstance(s.get("core"), list) and s["core"]]
            if not set(incomplete).issubset(gd.raw["bonds"]) or set(incomplete) & gd.mode_inactive_bonds:
                return None
            live = SimpleNamespace(gd=gd, rules=rules, style=original, catalog=catalog,
                                   state=SimpleNamespace(incomplete_bonds=incomplete))
            actual, explanation = briefing._joint_style(live)
            if (actual["id"] == chosen and reason == explanation
                    and _briefing_checks(rows, status, actual, gd, rules, incomplete)):
                return chosen
            return None
        if wanted == chosen:
            return chosen if reason is None else None
        if not isinstance(reason,str) or not reason:
            return None
        root = _kit_path()
        from harness.catalog import NEWSIM_CATALOG, load as load_catalog
        from harness.planning.rules import Rules
        gd = load_catalog(NEWSIM_CATALOG).for_mode(briefing.STANDARD)
        catalog = json.loads((root/"client/data/styles.json").read_text("utf-8-sig"))
        original, = [s for s in catalog if s["id"] == wanted and s["status"] == "rules"]
        if not set(incomplete).issubset(gd.raw["bonds"]):
            return None
        expected = gd.mode_inactive_bonds.union(incomplete)
        evidence = False
        for row in rows:
            if row.get("decision") == "prep" and row.get("state"):
                match = row["state"]["match"]
                if sorted(expected) != sorted(match["disabledBonds"]) or row["styleCheck"]["style"] != chosen:
                    return None
                evidence = True
        live = SimpleNamespace(gd=gd, rules=Rules(gd), style=original, catalog=catalog,
                               state=SimpleNamespace(incomplete_bonds=incomplete))
        actual, explanation = briefing._joint_style(live)
        if evidence and chosen == actual["id"] and reason == explanation:
            return chosen
    except (KeyError, TypeError, ValueError, AttributeError, ImportError, OSError, IndexError):
        pass
    return None


def _main_bond_evidence(row, style, gd, target):
    """Check the necessary roster facts for the two layout policies.

    The tracker can mark a benched reserve unusable for this round. Never
    infer its availability, or HUD visibility, from the model state alone.
    """
    from desktop_core_guard import _name, _variant
    from harness.core.bond_derive import can_derive_bonds, derive_bonds
    own, summary = row["state"]["self"], row["coreGuard"]
    board, hand = own["board"], own["hand"]
    main, core, chess = style["main"], set(style["core"]), gd.raw["chess"]
    if (target not in board or summary["name"] not in core or len(core) != 4
            or main in gd.mode_inactive_bonds
            or not can_derive_bonds(board, hand, gd)):
        return False
    variant = _variant(chess, target)
    rest = [p for p in board if p["uid"] != target["uid"]]
    for p in rest:
        other = _variant(chess, p)
        if (variant and other and other[0] == variant[0] and (not variant[1] or other[1])):
            return False
    seen, = [b for b in own["bonds"] if b and b["bondId"] == main]
    actual, = [b for b in derive_bonds(board, gd, hand) if b["bondId"] == main]
    if (seen.get("active") is not True or actual["active"] is not True or seen.get("layerReadFailed")
            or any(not positive(seen.get(k)) or seen[k] != actual[k] for k in ("tier","count"))):
        return False
    members = {_name(chess, p) for p in board} & core
    if len(members) < 3:
        if (style["id"] != "court" or main != "skillfulShip" or seen["count"] != 2
                or seen["tier"] != 1 or not variant or not variant[1]
                or main not in gd.chess(target["id"])["bonds"]
                or own.get("bandId") != style["commander"] or not positive(seen.get("layers"))
                or seen["layers"] < gd.bond(main)["bb"]["power_bond_stack_cnt"]):
            return False
    after = next((b["tier"] for b in derive_bonds(rest, gd, hand) if b["bondId"] == main), 0)
    if after < seen["tier"]:
        return summary["reason"] == "mainTierLoss"
    return summary["reason"] == "completeCoreLoss" and members == core


def _formation_evidence(row, records, style_id, mode):
    """Rebuild a protected removal from the verified active style and catalog."""
    try:
        root = _kit_path()
        from desktop_core_guard import JOINT_STYLES, STYLES, _joint_loss, _name
        from harness.adapters.alpha import decode
        from harness.core.actions import action_name
        from harness.catalog import NEWSIM_CATALOG, load as load_catalog

        summary, state = row["coreGuard"], row["state"]
        own, rnd, uid = state["self"], row["round"], summary["uid"]
        final = summary["reason"] == "finalFormationLoss"
        layout = summary["reason"] in ("mainTierLoss", "completeCoreLoss")
        if (style_id not in (STYLES if layout else JOINT_STYLES) or mode not in MODES or state["config"]["modeId"] != mode
                or "styleCheck" in row and obj(row["styleCheck"]).get("style") != style_id
                or not positive(rnd) or not positive(state["match"]["round"]) or state["match"]["round"] != rnd
                or not state["match"].get("stageId") or rnd > LAST_ROUND[mode]
                or not row.get("commandId")
                or not positive(own["deployCount"]) or not positive(own["deployCap"])
                or not own["deployCount"] == own["deployCap"] == len(own["board"]) <= 12
                or not isinstance(own["hand"],list) or len(own["hand"]) != 10
                or not isinstance(own["temp"],list) or len(own["temp"]) != 5
                or not isinstance(own["shop"],dict)
                or any(own["shop"].get(k) for k in ("rewardPending","rewardPhase","rewardOffer"))
                or row.get("clockUnverified")):
            return False
        styles = json.loads((root/"client/data/styles.json").read_text("utf-8-sig"))
        style, = [s for s in styles if s["id"] == style_id and s.get("status") == "rules"]
        cards = [p for p in own["board"] + own["hand"] + own["temp"] if p is not None]
        if (any(not positive(p["uid"]) for p in cards)
                or len({p["uid"] for p in cards}) != len(cards)
                or len({(p["row"],p["col"]) for p in own["board"]}) != len(own["board"])):
            return False
        target, = [p for p in cards if p["uid"] == uid]
        gd = load_catalog(NEWSIM_CATALOG).for_mode(mode)
        name = _name(gd.raw["chess"], target)
        act = row["alphaArk"]["action"]
        if not positive(uid) or not positive(act.get("uid")) or not positive(row["proposedCommand"].get("uid")):
            return False
        if act != dict(kind="sell", uid=uid):
            if ((not layout and summary["reason"] not in ("jointFormationLoss","jointBondLoss","finalFormationLoss"))
                    or target not in own["board"] or None not in own["hand"]
                    or type(obj(act.get("to")).get("idx")) is not int
                    or type(obj(row["proposedCommand"].get("to")).get("idx")) is not int
                    or act != dict(kind="bench",uid=uid,to=dict(area="hand",idx=own["hand"].index(None)))):
                return False
        code, proposal = decode(act, own)
        # The Alpha adapter names its own MOVE action. The generic decoder
        # interprets the same integer as a band choice.
        expected = "move" if act["kind"] == "bench" else action_name(code)
        if (not name or name != summary["name"]
                or "id" in summary and summary["id"] != target["id"]
                or row["proposedCommand"] != proposal or type(row["proposedActionId"]) is not int
                or row["proposedActionId"] != code or row["proposedAction"] != expected):
            return False
        if final:
            if mode != "mode_multi_abyss" or rnd != 15:
                return False
            from desktop_final_guard import audit_loss
            return audit_loss(row, records, style, gd) is True
        if layout:
            return _main_bond_evidence(row, style, gd, target)
        if (target not in own["board"] or not isinstance(own["bonds"],list)
                or any(b and b.get("active") and (b["active"] is not True
                       or not positive(b["tier"]) or not positive(b["count"])) for b in own["bonds"])):
            return False
        withdrawn=set()
        if any(own["hand"]):
            from desktop_final_guard import BREAKS, _withdrawn
            index=next(i for i,r in enumerate(records) if r is row)
            earlier=[]
            for previous in reversed(records[:index]):
                if (previous.get("decision") in BREAKS or previous.get("screen")=="disconnect"
                        or previous.get("round")!=rnd):
                    break
                earlier.append(previous)
            withdrawn=_withdrawn(earlier,state,rnd=rnd,band="band_bond")
        live = SimpleNamespace(a=SimpleNamespace(multi=True), gd=gd, style=style,row=row,
                               state=SimpleNamespace(mode_id=mode,round=rnd), command=proposal)
        return _joint_loss(live, own, uid, name, {},withdrawn=withdrawn) == summary["reason"]
    except (ImportError, OSError, KeyError, ValueError, TypeError, AttributeError, IndexError, StopIteration):
        return False


def _core_evidence(row, records=(), style_id=None, mode=None, *, strict_core=False):
    """Check the original sale/withdrawal and unchanged roster, not just its status."""
    summary, state = obj(row.get("coreGuard")), obj(row.get("state"))
    own, result = obj(state.get("self")), obj(row.get("result"))
    board = own.get("board")
    uid = summary.get("uid")
    proposed = obj(row.get("proposedCommand"))
    alpha = obj(row.get("alphaArk"))
    action = obj(alpha.get("action"))
    reason = summary.get("reason")
    formation = reason in ("jointFormationLoss", "jointBondLoss", "finalFormationLoss")
    if (row.get("decisionSource") != "core-guard" or not _is_ready(row)
            or summary.get("status") != "confirmed" or not positive(uid)
            or not isinstance(summary.get("name"), str) or not summary["name"]
            or not formation and reason not in ("mainTierLoss", "completeCoreLoss")
            or not positive(proposed.get("uid")) or proposed["uid"] != uid
            or alpha.get("ok") is not True or not positive(action.get("uid")) or action["uid"] != uid
            or not positive(alpha.get("count")) or alpha["count"] < 2
            or not isinstance(board, list) or len(board) < (2 if formation else 4 if reason == "completeCoreLoss" else 3)
            or len(board) != own.get("deployCap") or own.get("canReady") is not True
            or any(obj(p).get("kind") != "chess" or not positive(obj(p).get("uid")) for p in board)
            or any(result.get(k) for k in ("makeRoom", "tail", "overflow", "removed"))):
        return False
    uids = sorted(p["uid"] for p in board)
    if len(set(uids)) != len(uids) or uid not in uids and reason != "finalFormationLoss":
        return False
    if (formation or strict_core) and not _formation_evidence(row, records, style_id, mode):
        return False
    if action.get("kind") == "bench":
        target = obj(action.get("to"))
        if (proposed.get("name") != "move" or target.get("area") != "hand" or target != proposed.get("to")
                or type(target.get("idx")) is not int or not 0 <= target["idx"] < 10):
            return False
    elif action.get("kind") != "sell" or proposed.get("name") != "sell":
        return False
    if row["command"]["name"] == "ready":
        return not any(k in result for k in ("sidecar", "rosterUids", "layout", "ready"))
    guard = dict(board=uids, round=row["round"], stage=obj(state.get("match")).get("stageId"))
    return _roster_proof(result, guard)


def _early(row):
    window = obj(row.get("economyClock"))
    original = (obj(row.get("proposedCommand")).get("name"), obj(obj(row.get("alphaArk")).get("action")).get("kind"))
    return (row.get("decisionSource") == economy.SOURCE or window.get("decision") == "end"
            or any(k in window for k in ("status", "layout", "shortCompleted"))
            or (_is_ready(row) and row["command"]["name"] == "end" and not _guarded(row)
                and any(isinstance(op, str) and op in economy.OPTIONAL for op in original)))


def _early_layout(row, records, gestures, ready_start, before):
    """Rebuild the layout budget and check actual moves before the single ready."""
    try:
        window, result, state = row["economyClock"], row["result"], row["state"]
        own, rnd = state["self"], row["round"]
        cap, board = own["deployCap"], own["board"]
        proposal = row["proposedCommand"]
        original, action = proposal["name"], row["alphaArk"]["action"]
        if (row.get("decisionSource") != economy.SOURCE or row["command"] != {"name": "end"}
                or window["decision"] != "end" or window["status"] != "confirmed"
                or original not in economy.OPTIONAL or window["original"] != original
                or row["alphaArk"]["ok"] is not True or not positive(row["alphaArk"]["count"])
                or row["alphaArk"]["count"] < 2 or action["kind"] != original
                or not positive(cap) or not own["deployCount"] == len(board) == cap <= 12
                or own["canReady"] is not True or len(own["hand"]) != 10 or None not in own["hand"]
                or own["temp"] != [None]*5 or any(p["kind"] != "chess" or not positive(p["uid"]) for p in board)
                or len({p["uid"] for p in board}) != cap):
            return None
        if original == "buy":
            idx, slots = action["idx"], own["shop"]["slots"]
            if (type(idx) is not int or type(proposal["slot"]) is not int or idx != proposal["slot"]
                    or not isinstance(slots, list) or not 0 <= idx < len(slots)):
                return None
            card = slots[idx]
            if (not card["id"] or card["kind"] not in ("chess", "item") or card["sold"] is not False
                    or not positive(card["price"]) or not positive(own["funds"]) or card["price"] > own["funds"]):
                return None
        if original == "freeze" and proposal.get("frozen") is not True:
            return None
        if original == "sell" and (not positive(action["uid"]) or action["uid"] != proposal["uid"]
                                   or not any(p and p["uid"] == action["uid"] for p in board + own["hand"])):
            return None
        # Replay only the timing samples available before this command. The
        # worker learns both END setup and per-move costs during the match.
        clock, boss, prior = PrepClock(), rnd in (14, 15), None
        for previous in records:
            if previous is row:
                break
            clock.observe(previous)
            if previous.get("decision") in ENTRY | {"prep", "prep start", "prep recovery"}:
                prior = previous["t"]
        reserve = window["actionReserveSec"]
        expected = clock.end_window(reserve, cap, boss=boss)
        if (not expected or any(not number(window[k]) or window[k] != v for k, v in expected.items())
                or reserve < clock.reserve(proposal, window["leftSec"], rnd=rnd, boss=boss)
                or row["reserveSec"] != window["endSec"] or not number(window["commitSec"])
                or not number(window["leftSec"]) or not number(row["timeLeftSec"])
                or not window["endSec"] <= window["commitSec"] <= window["leftSec"] <= window["nextSec"]
                or abs(row["timeLeftSec"] - window["commitSec"]) > .006):
            return None
        mark = dict(board=sorted(p["uid"] for p in board), round=rnd, stage=state["match"]["stageId"])
        kind = economy.layout_result(result, mark, own)
        timing = result["layoutTiming"]
        full, chosen, left = timing["fullSteps"], timing["selectedSteps"], timing["leftSec"]
        if (not kind or kind != window["layout"] or window["shortCompleted"] is not (kind == "short")
                or (boss and kind == "short") or not number(left) or not before-.05 <= left <= row["timeLeftSec"]+.05
                or timing["fullReserveSec"] != clock.layout_reserve(full, boss=boss)
                or timing["reserveSec"] != clock.layout_reserve(chosen, boss=boss)
                or (chosen and left < timing["reserveSec"])
                or (kind == "skipped" and left > timing["fullReserveSec"])):
            return None
        # The END entry timestamp is not logged. Its remaining time and
        # Ready's start bound the interval even if the HUD shortened it.
        if not epoch(prior):
            return None
        start = max(prior, ready_start - (left-before) - .1)
        moves = [at for at, op in gestures if op == "move" and start < at <= ready_start+.05]
        return kind if len(moves) == chosen and len(set(moves)) == chosen else None
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return None


def _facing_evidence(rows):
    """Check a guarded proposal or end layout against the preceding board read.

    The normal ready audit still requires independent native timing and input.
    """
    prior = []
    try:
        for row in rows:
            result = obj(row.get("result"))
            review = result.get("facingReview")
            if review is not None:
                if (row["decision"] not in ("prep start", "holdings refresh")
                        or result["boardSource"] != "screen" or "board" not in result["reads"]
                        or not isinstance(review["pending"], list)):
                    return False
                prior = review["pending"]
            layout = obj(result.get("layout"))
            move = row.get("decisionSource") == "facing-guard"
            if (not move and "facingGuard" not in row and "facingGuard" not in result
                    and layout.get("skipped") != "facing"):
                continue
            if (row["decision"] != "prep" or ("facingGuard" in row) != move
                    or ("facingGuard" in result) == move):
                return False
            guard = (row if move else result)["facingGuard"]
            pending = guard["pending"]
            board = row["state"]["self"]["board"]
            if not isinstance(pending, list) or not pending or not isinstance(board, list):
                return False
            cells = set()
            uids = set()
            for event in pending:
                tile = tuple(event["tile"])
                uid = event["uid"]
                if (event not in prior or len(tile) != 2 or tile in cells or uid in uids
                        or not positive(event["round"]) or event["round"] > row["round"]
                        or not positive(uid) or event["priorFacing"] not in ("UP","RIGHT","DOWN","LEFT")
                        or not any((p["row"], p["col"]) == tile and p["uid"] == uid
                                   and p["id"] == event["id"] for p in board if p)):
                    return False
                cells.add(tile)
                uids.add(uid)
            if move:
                proposal = row["proposedCommand"]
                dest = obj(proposal.get("to"))
                if (guard["blocked"] != "move" or row["command"] != {"name":"ready"}
                        or proposal["name"] not in ("move", "g.move") or layout
                        or (proposal["uid"] not in uids and (dest.get("row"),dest.get("col")) not in cells)):
                    return False
                continue
            if row["command"] != {"name":"end"}:
                return False
            if guard["blocked"] == "layout":
                timing = result["layoutTiming"]
                if (layout["skipped"] != "facing" or layout["actions"] != [] or "board" in layout
                        or not positive(layout["moves"]) or "rosterUids" in result
                        or timing["selectedSteps"] != 0 or timing["facingSkippedSteps"] != layout["moves"]):
                    return False
            elif guard["blocked"] is None and layout.get("skipped") != "facing":
                for step in layout["actions"]:
                    receipt = step["receipt"]
                    if (step["uid"] in uids or (receipt.get("row"),receipt.get("col")) in cells
                            or (receipt.get("fromRow"),receipt.get("fromCol")) in cells):
                        return False
                if any(tuple(p["to"]) in cells and p.get("dir") is not None for p in layout.get("board", [])):
                    return False
            else:
                return False
        return True
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        return False


def _legacy_paid_guard(rows):
    """An unconfirmed paid selection cannot turn into a second BuySlot."""
    paid, scanned = None, False
    for row in rows:
        result = obj(row.get("result"))
        if row.get("decision") == "prep recovery" and result.get("reason") == "shop_confirmation":
            if obj(result.get("command")).get("name") in ("buy", "g.buy"):
                paid, scanned = obj(result.get("selected")), False
        if row.get("decision") == "holdings refresh" and result.get("shopReconciled") is True:
            scanned = True
        guarded = row.get("decisionSource") == "shop-guard"
        if guarded and (not paid or not scanned or row.get("decision") != "prep"
                        or row.get("command") != {"name":"ready"}):
            return False
        if not paid or row.get("decision") != "prep":
            continue
        proposal = obj(row.get("proposedCommand") if guarded else row.get("command"))
        shop = obj(obj(obj(row.get("state")).get("self")).get("shop"))
        cards, index = shop.get("slots"), proposal.get("slot")
        same = (proposal.get("name") in ("buy","g.buy") and type(index) is int and index == paid.get("slot")
                and shop.get("level") == paid.get("shopLevel") and isinstance(cards,list)
                and 0 <= index < len(cards) and obj(cards[index]).get("id") == paid.get("id")
                and obj(cards[index]).get("price") == paid.get("price"))
        if same != guarded:
            return False
    return True


def _copy_slots(paid, offers, result):
    """Only unchanged, already independent listings survive the forced rescan."""
    scan = obj(result.get("copyScan"))
    old = scan.get("before")
    if (not isinstance(old, list) or old != scan.get("after") or not all(positive(x) for x in old + scan["after"])
            or len(set(old)) != len(old) or not isinstance(offers, list) or len(offers) != 3
            or result.get("boardSource") != "screen" or result.get("applied", True) is not True
            or set(result.get("reads", ())) != {"board", "hand", "temp"}):
        return {}
    pages = [*offers, scan["offers"]]
    slot = paid["slot"]
    if (not all(isinstance(p, list) and len(p) == len(pages[0]) and 0 <= slot < len(p)
                and p[slot] == [paid["kind"], paid["id"], paid["price"]] for p in pages)):
        return {}
    return {i:q for i,q in enumerate(pages[0]) if i != slot and isinstance(q, list) and len(q) == 3
            and q[:2] == [paid["kind"], paid["id"]] and positive(q[2]) and all(p[i] == q for p in pages)}


def _shop_refresh_evidence(source, read, board, gestures, prior):
    """Recheck the predicted funds against a different, fully observed rack."""
    from types import SimpleNamespace
    from desktop_shop_recovery import _refresh_proof, _verified_refresh
    receipt, after = source["result"], read["result"]
    before = receipt["shopRefresh"]
    command, rid = source["commandId"], source["round"]
    if (not _identity(command) or command != before["sourceCommandId"] or command != after["sourceCommandId"]
            or rid != read["round"] or rid != board["round"] or read["screen"] != "preparation"
            or type(before["actions"]) is not int or before["actions"] < 0 or not positive(after["actions"])
            or after["actions"] != before["actions"] + 1 or not epoch(prior)
            or not prior < source["t"] <= read["t"]
            or sum(op == "refresh" and prior < at <= source["t"] and source["t"]-at <= 15
                   for at,op in gestures) != 1):
        return False
    state = SimpleNamespace(game=0, round=rid, mode_id=board["modeId"], stage_id=board["stageId"],
                            band_id=board["bandId"], actions=before["actions"], shop_level=receipt["before"]["level"])
    live = SimpleNamespace(state=state, row=source, command=source["command"], _unconfirmed_card=(0,rid),
                           observed=before["view"], model_state=source["state"])
    proof = _refresh_proof(live, receipt)
    state.actions, live.observed = after["actions"], after["view"]
    return bool(proof and _verified_refresh(live, proof))


def _paid_guard_evidence(rows, *, strict=True, gestures=()):
    if not strict:
        return _legacy_paid_guard(rows)
    from desktop_shop_recovery import _offers
    paid = source = prior = fresh = None
    copies = {}
    scanned = False
    try:
        for row in rows:
            kind, result = row.get("decision"), obj(row.get("result"))
            if fresh is not None and kind == "prep":
                if obj(row.get("command")).get("name") in ("buy", "g.buy"):
                    own = row["state"]["self"]
                    if (own["funds"] != fresh["self"]["funds"]
                            or own["shop"]["level"] != fresh["self"]["shop"]["level"]
                            or _offers(row["state"]) != _offers(fresh)):
                        return False
                fresh = None
            if kind == "prep recovery" and result.get("reason") == "shop_confirmation":
                if obj(result.get("command")).get("name") in ("buy","g.buy"):
                    if paid is not None:
                        return False
                    paid = result["selected"]
                    if (not _identity(paid["id"]) or not positive(paid["price"])
                            or type(paid["slot"]) is not int or paid["slot"] < 0
                            or paid["slot"] != result["command"]["slot"]):
                        return False
                    board, offers = result.get("verifiedBoard"), result.get("copyOffers")
                    prior = row.get("t")
            if kind == "shop refresh verified":
                if not paid or not scanned or not source or not _shop_refresh_evidence(
                        source, row, board, gestures, prior):
                    return False
                fresh = result["view"]
                paid = source = None
                continue
            if kind == "holdings refresh" and result.get("shopReconciled") is True and paid:
                if scanned:
                    return False
                scanned = True
                copies = _copy_slots(paid, offers, result)
                prior = row.get("t")
            guarded = row.get("decisionSource") == "shop-guard"
            if guarded and (not paid or not scanned or kind != "prep" or row.get("command") != {"name":"ready"}):
                return False
            if not paid or kind != "prep":
                continue
            proposal = obj(row.get("proposedCommand") if guarded else row.get("command"))
            if source:
                prior = source.get("t")
            source = row
            if copies:
                view = row["state"]
                page = _offers(view)
                copies = {i:q for i,q in copies.items() if i < len(page) and page[i] == q
                          and view["self"]["shop"].get("level") == paid["shopLevel"]
                          and paid["slot"] < len(page) and page[paid["slot"]] == [paid["kind"], paid["id"], paid["price"]]}
            if proposal.get("name") not in ("buy","g.buy"):
                if guarded:
                    return False
                continue
            view, index = row["state"], proposal["slot"]
            shop = view["self"]["shop"]
            if not scanned or type(index) is not int or not 0 <= index < len(shop["slots"]):
                return False
            card = shop["slots"][index]
            if not _identity(card["id"]):
                return False
            same = card["id"] == paid["id"]
            if same and not guarded:
                if index not in copies:
                    return False
                del copies[index]
            if guarded and not same:
                return False
        return True
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        return False


def _scan_evidence(rows, device, mode, required):
    """Rebuild the two rolling windows from earlier scans, never from Ready."""
    costs = {True: [], False: []}
    pending = None
    for row in rows:
        kind = row.get("decision")
        if kind == "prep recovery":
            result = obj(row.get("result"))
            if result.get("reason") == "shop_confirmation" and result.get("continuation") == "rescan":
                pending = (row.get("round"), result)
        if "scanWindow" in row and row.get("decisionSource") != "scan-clock":
            return False
        if row.get("decisionSource") == "scan-clock" and (required or "scanWindow" in row):
            rnd, starting, cap = row.get("round"), row.get("start"), row.get("deployCap")
            if (kind != "prep" or not positive(rnd) or type(starting) is not bool
                    or not positive(cap) or cap > 12 or cap != row.get("deployed")
                    or device not in DEVICE or mode not in MODES):
                return False
            window = scan_window(starting, rnd, device == "pc", mode, costs[starting])
            proof = obj(row.get("scanWindow"))
            if pending and pending[0] == rnd and "fullWindow" in pending[1]:
                board = obj(pending[1].get("verifiedBoard"))
                seconds = obj(pending[1]["fullWindow"]).get("scanSec")
                if (starting or not number(seconds) or seconds < 30
                        or board.get("deployed") != cap or board.get("cap") != cap
                        or board.get("stageId") != row.get("stageId") or board.get("funds") != row.get("funds")
                        or not number(row.get("timeLeftSec")) or row["timeLeftSec"] <= 5):
                    return False
                window["shopSec"] = seconds
                window["scanSec"] = max(window["scanSec"], seconds)
            if (proof != window or type(proof.get("samples")) is not int
                    or not number(proof.get("p90Sec"))
                    or row.get("reserveSec") != round((26 if rnd in (14, 15) else 12) + window["scanSec"], 2)):
                return False
        if kind in ("prep start", "holdings refresh"):
            pending = None
            starting = kind == "prep start"
            elapsed = obj(row.get("result")).get("prepMs" if starting else "scanMs")
            if number(elapsed) and elapsed > 0:
                costs[starting].append(elapsed / 1000)
                costs[starting] = costs[starting][-12:]
    return True


def _sale_times(rows, gestures):
    """Use only sale batches in the same windows as _receipted_inputs.

    The full input audit independently requires the exact nodes and receipts.
    END owns its nested removals, even though starting battle is logged first.
    A resumed END does not carry the original prep decision's clock.
    """
    found, prior = {}, None
    sales = [at for at, op in gestures if op == "sell"]
    if not sales:
        return found
    for row in rows:
        kind, now = row.get("decision"), row.get("t")
        if kind == "prep start":
            prior = now
        elif kind in ("prep recovery", "end recovery", "waiting for battle result", "match end"):
            prior = None
        elif kind == "prep":
            if epoch(prior) and epoch(now):
                operation, count = _claimed_inputs(row)
                if operation == "sell" and count:
                    batch = [at for at in sales if prior < at <= now]
                    if len(batch) == count:
                        found[id(row)] = (min(batch), max(batch))
            prior = None if _is_ready(row) else now
    return found


def _clock_evidence(rows, ready_start, before, errors, require_budget, limit, *, strict_move_clock=False,
                    move_deadline=None, withdrawal_times=None, gestures=()):
    """The deadline can shrink with a HUD update, never move later within a round.

    timeLeftSec is measured before input, t after input. Each action therefore
    gives an upper bound on the deadline, not a timestamp of the prediction.
    """
    last = None
    latest = move_deadline
    timed = withdrawal_times is not None
    sales = _sale_times(rows, gestures) if timed else {}
    previous = None
    for row in rows:
        if "equipmentClock" in row or row.get("decisionSource") == EQUIP_CLOCK:
            if (not valid_equipment_window(row, limit)
                    or last is not None and row["equipmentClock"]["beforeSec"] > last + .01):
                errors.add("clockMismatch")
        elif "shopOpenClock" in row and not valid_window(row, limit):
            errors.add("clockMismatch")
        if row.get("decision") == "prep start" and limit and epoch(row.get("t")):
            end = row["t"] + limit
            latest = min(latest, end) if latest is not None else end
        recovery = _recovery_request(row)
        if row.get("decision") in ("prep start", "prep recovery", "end recovery"):
            previous = None
        if row.get("decision") != "prep" and not recovery:
            continue
        left, reserve = row.get("timeLeftSec"), row.get("reserveSec")
        if not number(left) or left <= 0 or row.get("clockUnverified"):
            errors.add("decisionClock")
            continue
        if (limit and left > limit) or (last is not None and left > last + .01):
            errors.add("clockMismatch")
        last = left
        # The next decision cannot have been sampled before the preceding
        # command completed. Compare before HUD shortening can hide a conflict.
        if previous and previous[1] + left > previous[0] + .1:
            errors.add("clockMismatch")
        previous = None
        interval = sales.get(id(row)) or (withdrawal_times.get(id(row)) if timed else None)
        if interval:
            # All sales in a single END use one decision taken *before* its
            # first sale. A direct bench starts with a verified Motion.Send.
            cap = interval[0] + left
            latest = min(latest, cap) if latest is not None else cap
            previous = cap, interval[1]
        if not recovery and (require_budget or "reserveSec" in row):
            own = obj(obj(row.get("state")).get("self"))
            if not number(reserve) or reserve <= 0:
                errors.add("invalidReserve")
            elif row.get("decisionSource") == "clock":
                window, proposal = obj(row.get("economyClock")), obj(row.get("proposedCommand"))
                if row.get("command") != {"name": "ready"} or left > reserve + .01:
                    errors.add("clockMismatch")
                if window.get("reason") == "shortened" and (
                        window.get("decision") != "ready" or window.get("original") != proposal.get("name")
                        or window.get("endSec") != reserve or not number(window.get("commitSec"))
                        or not number(window.get("leftSec")) or not number(window.get("nextSec"))
                        or not window["commitSec"] <= reserve <= window["leftSec"] <= window["nextSec"]
                        or abs(window["commitSec"] - left) > .006):
                    errors.add("clockMismatch")
                if proposal.get("name") == "equip" and "handGuard" not in row:
                    if hand_guard.identify(proposal, own):
                        base = PrepClock().reserve(proposal, left, rnd=row["round"],
                                                   boss=row["round"] in (14, 15), view=row["state"])
                        if reserve > base:
                            errors.add("handGuard")
            elif (obj(row.get("command")).get("name") != "ready" and own.get("canReady") is True
                  and positive(own.get("deployCount")) and left + .01 < reserve):
                # Rounding timeLeftSec to hundredths can produce equality.
                errors.add("reserveExhausted")
            elif (interval and own.get("canReady") is True and positive(own.get("deployCount"))
                  and not row.get("decisionSource") and "proposedCommand" not in row
                  and obj(row.get("command")).get("name") in ("sell", "move", "end")):
                # Cold costs are lower bounds only. Awards, PC controls and
                # replacement windows can all require longer than this.
                floor = PrepClock().reserve(row["command"], left, rnd=row["round"],
                                             boss=row["round"] in (14, 15))
                if reserve < floor:
                    errors.add("invalidReserve")
                if left + .005 < reserve:
                    errors.add("reserveExhausted")
        if not _is_ready(row) and not recovery and epoch(row.get("t")):
            if ready_start is not None and row["t"] > ready_start + .05:
                errors.add("receiptOrder")
            end = row["t"] + left
            proof = obj(row.get("moveProof"))
            after, cost = proof.get("afterHudSec"), proof.get("postflightMs")
            if obj(row.get("command")).get("name") in ("move", "g.move") and positive(after):
                # The worker anchors the HUD at callback entry. Receipt time
                # minus recognition time is a conservative upper bound.
                # Older workers recorded only the displayed whole second.
                if strict_move_clock and (not number(cost) or cost < 0):
                    errors.add("clockMismatch")
                else:
                    cap = after - cost / 1000 if strict_move_clock else after + 1
                    last = min(last, cap)
                    end = min(end, row["t"] + cap)
            latest = min(latest, end) if latest is not None else end
    if ready_start is not None and latest is not None and ready_start + before > latest + .1:
        errors.add("clockMismatch")


def _battle_waits_ok(rows):
    """Only a preceding start and Ready receipt can explain a battle wait.

    _round verifies the receipt and its native input separately. A future
    receipt in the same file must not retroactively authorize a wait.
    """
    started = confirmed = None
    for row in rows:
        kind, rnd = row.get("decision"), row.get("round")
        if kind in ENTRY or kind in ("match end", "prep start", MANUAL_ROSTER) or _interrupted(row):
            started = confirmed = None
        elif kind == "starting battle":
            started, confirmed = rnd, None
        elif kind in ("prep", "prep recovery"):
            if started != rnd:
                started = None
            confirmed = started if _is_ready(row) or _recovery_request(row) else None
        elif kind == "waiting for battle result":
            if type(rnd) is not int or not 1 <= rnd <= 15 or rnd != confirmed:
                return False
    return True


def _worker_trace(rows):
    return [{k: row[k] for k in ("decision", "round", "action", "result", "screen") if k in row}
            for row in rows if row.get("decision") in ENTRY | FAILURES | {
                MANUAL_ROSTER, "prep", "starting battle", "match end", "boss timing", "prep recovery",
                "tactic draft", "tactic handoff", "supply draft", "supply handoff",
                "waiting for battle result", "prep start", "calibration", "holdings refresh",
                "shop refresh verified", "shop debit verified"}]


def _same_tactic_projection(rows, worker, *, all_events=False):
    """Live.log emits the same result twice. Python equality conflates 1, 1.0 and True."""
    def projection(records):
        return json.dumps([r for r in _worker_trace(records)
                         if all_events or r.get("decision") in ("tactic draft","tactic handoff")],
                          sort_keys=True, allow_nan=False)
    try:
        return projection(rows) == projection(worker)
    except (ValueError, RecursionError):
        return False


def _interrupted(row):
    return (row.get("decision") in FAILURES or row.get("error")
            or any(isinstance(s, str) and s in BREAK_SCREENS
                   for s in (row.get("screen"), obj(row.get("result")).get("screen"))))


def _settlement(terminal, status, rows, mode_id, errors, *, strict_timeline=False):
    """Separate a verified defeat from an unclassified interrupted results screen.

    BossTiming.finish can infer 'failed' solely from passedRounds. Only the
    live battle settlement's own life reading independently proves a loss.
    """
    rnd, result = terminal.get("round"), obj(terminal.get("result"))
    outcome, passed = result.get("outcome"), result.get("passedRounds")
    if (terminal.get("screen") != "matchEnded" or not positive(rnd)
            or not positive(status.get("round")) or status["round"] != rnd
            or outcome not in ("completed", "interrupted") or status.get("outcome") != outcome
            or type(passed) is not int or type(status.get("passedRounds")) is not int
            or status["passedRounds"] != passed or not 0 <= passed <= rnd <= LAST_ROUND.get(mode_id, 0)):
        errors.add("settlementMismatch")
        return "unverified"
    if result.get("reason") in ("abandoned", "afk", "forfeit", "timeout", "disconnect", "quit", "error"):
        errors.add("interruption")
    if "interruption" in errors:
        return "interrupted"
    ready_at = next((r.get("t") for r in rows if r.get("round") == rnd and
                     r.get("decision") == "starting battle"), None)
    if strict_timeline:
        ready_at = next((r.get("t") for r in rows if r.get("round") == rnd
                         and (_is_ready(r) or _recovery_request(r))), None)
    zero_life = False
    for row in rows:
        if row.get("decision") != "boss timing" or row.get("round") != rnd:
            continue
        proof = obj(row.get("result"))
        if proof.get("phase") != "end":
            continue
        ended, reported, final = proof.get("endedAt"), row.get("t"), terminal.get("t")
        if (rnd not in (14, 15) or not positive(row.get("round"))
                or proof.get("modeId") != mode_id or not positive(proof.get("round"))
                or proof["round"] != rnd or row.get("screen") != "battle"
                or not all(map(epoch, (ready_at, ended, reported, final))) or not ready_at <= ended <= reported <= final
                or (proof.get("outcome") == "cleared" and passed < rnd)
                or (proof.get("outcome") == "failed" and passed == rnd)):
            errors.add("settlementMismatch")
            return "unverified"
        if (proof.get("endSource") == "settlement" and type(proof.get("endLife")) is int
                and proof["endLife"] == 0 and proof.get("outcome") == "failed"
                and type(proof.get("lastLife")) is int and proof["lastLife"] == 0
                and proof.get("lastLifeAt") == ended):
            zero_life = True
    if outcome == "completed" and 14 <= passed <= rnd:
        # Hidden defeat still preserves the preceding main victory.
        return "completed"
    if outcome == "interrupted" and passed == rnd - 1:
        if zero_life:
            return "defeat"
        errors.add("unverifiedInterruption")
    else:
        errors.add("settlementMismatch")
    return "unverified"


def _gameplay(rows, gestures, *, strict_moves=False, strict_rack=False):
    """Match each native gesture at most once, inside its command interval."""
    matched = Counter()
    prior = None
    for row in rows:
        now = row.get("t")
        if not epoch(now):
            continue
        if row.get("decision") in ENTRY | {"prep start", "starting battle"}:
            prior = now
        if row.get("decision") != "prep":
            continue
        cmd, res = obj(row.get("command")), obj(row.get("result"))
        name, rnd = cmd.get("name"), row.get("round")
        ok = False
        if name in ("sell", "refresh", "level", "freeze"):
            ok = (obj(res.get("after")).get("round") == rnd and
                  (name == "sell" or res.get("clicked") is True))
        elif name == "buy" or name == "move" and not strict_moves:
            ok = (res.get("submitted") is True and res.get("round") == rnd
                  and (name == "move" or res.get("slot") == cmd.get("slot")))
        elif name == "equip":
            ok = (res.get("item") == cmd.get("itemUid") and res.get("target") == cmd.get("targetUid")
                  and (res.get("consumed") is True or res.get("attachmentVerified") is True))
            if ok and strict_rack:
                from desktop_rack_receipt import recorded
                ok = recorded(row)
        if (ok and prior is not None and positive(rnd) and not res.get("alreadyTracked")
                and any(op == name and prior < at <= now and now-at <= 15 for at, op in gestures)):
            matched[rnd] += 1
        prior = now
    return matched


def _ready_identity(proof, mode, *, require_gap=False):
    """The two preparation reads and remaining interval belong to one Ready click."""
    seconds, budget = proof.get("hudSeconds"), proof.get("clickBudgetMs")
    if require_gap or "hudGapMs" in proof:
        from desktop_ready import consistent_hud
        gap = proof.get("hudGapMs")
        if (not consistent_hud(seconds, gap) or type(budget) is not int
                or gap + budget > seconds[0]*1000):
            return False
    return (isinstance(mode, str) and mode in MODES and proof.get("modeId") == mode
            and isinstance(seconds, list) and len(seconds) == 2
            and all(type(value) is int for value in seconds)
            and 3 < seconds[1] <= seconds[0] <= 215
            and type(budget) is int and 3000 < budget <= seconds[1]*1000)


def _prep_intervals(rows, ready_start):
    """Intervals between completed preparation operations, excluding Ready and combat.

    The first receipt follows the initial scan. A scan-clock shortcut without
    that receipt is unmeasured, not a zero-latency round.
    """
    if not epoch(ready_start):
        return None
    times = []
    for row in rows:
        kind = row.get("decision")
        if kind == "starting battle":
            break
        if kind not in ("prep start", "prep", "prep recovery", "holdings refresh"):
            continue
        at = row.get("t")
        if (not epoch(at) or at > ready_start or row.get("error")
                or (not times and kind != "prep start")
                or (times and (kind == "prep start" or at < times[-1][0]))):
            return None
        times.append((at, kind))
    if not times:
        return None
    times.append((ready_start, "ready start"))
    gaps = [(round((b-a)*1000), first, second)
            for (a, first), (b, second) in zip(times, times[1:])]
    longest, begin, end = max(gaps, key=lambda row: row[0])
    return dict(intervals=len(gaps), longestMs=longest, startEvent=begin, endEvent=end)


def _round(rnd, records, clicks, other, require_proof=False, mode=None, gestures=(), require_candidates=False,
           require_identity=False, style_id=None, native_ready=None, strict_ready=False, strict_shop=False,
           strict_timeline=False, check_click_window=False, check_origin=False, require_verified_at=False,
           strict_move_clock=False, require_dispatch=False, move_deadline=None, withdrawal_times=None,
           allow_bond_guard=False, strict_core=False, allow_backdrop=False, require_gap=False,
           check_settle=False):
    errors = set()
    rows = [r for r in records if r.get("round") == rnd]
    if not _facing_evidence(rows):
        errors.add("facingGuard")
    if not _paid_guard_evidence(rows, strict=strict_shop, gestures=gestures):
        errors.add("shopRecovery")
    prep = [r for r in rows if r.get("decision") == "prep"]
    if any(not _rack_ready(r) for r in prep if "rackGuard" in r or r.get("decisionSource") == "rack-guard"):
        errors.add("rackGuard")
    changes = [r for r in prep if _candidate_marked(r)]
    if (any(not _candidate_evidence(r) for r in changes)
            or (require_candidates and any(_leaked_dice(r) for r in prep))):
        errors.add("candidateGuard")
    if _unresolved_draft(rows, rnd, mode):
        errors.add("commandDraft")
    starts = [r for r in rows if r.get("decision") == "starting battle"]
    attempts = [r for r in rows if _is_ready(r) or _recovery_request(r)]
    actual = other[rnd]
    row, start = next(iter(attempts), {}), next(iter(starts), {})
    cmd, result = obj(row.get("command")).get("name"), obj(row.get("result"))
    recovered = _recovery_request(row)
    receipt = obj(result.get("ready")) if cmd == "end" or recovered else result
    proof = obj(receipt.get("readyProof"))
    verified = (positive(proof.get("round")) and proof["round"] == rnd and proof.get("signal") in READY_SIGNALS
                and positive(proof.get("clicks")) and proof["clicks"] == 1 and type(proof.get("confirmedPrompt")) is bool)
    blurred = "promptSource" in proof or "promptGapMs" in proof
    if "pcSettle" in proof and (not check_settle or not native_ready or native_ready[3]!="pc"
            or not require_gap or not strict_ready or not require_dispatch):
        verified = False
        errors.add("readySequence")
    if blurred and (not allow_backdrop or not native_ready or mode!="mode_multi_abyss"
                    or not require_identity or not strict_ready or not require_dispatch):
        verified = False
        errors.add("readySequence")
    if "roundSource" in proof:
        verified = (verified and proof["roundSource"] == "leaderTransition" and rnd in (14, 15)
                    and proof["signal"] == "Battle.LeaderActive" and positive(proof.get("leaderSeconds"))
                    and proof["leaderSeconds"] <= 180 and positive(proof.get("transitionMs"))
                    and proof["transitionMs"] <= 2500)
    if check_origin and ("leaderSeconds" in proof or "transitionMs" in proof):
        elapsed = obj(start.get("readyTiming")).get("elapsedMs")
        if (proof.get("roundSource") != "leaderTransition" or not positive(elapsed)
                or not positive(proof.get("transitionMs")) or proof["transitionMs"] > elapsed):
            verified = False
            errors.add("readySequence")
    limit = prep_limit(mode, rnd)
    if attempts and require_identity and (not _ready_identity(proof, mode, require_gap=require_gap)
            or strict_ready and (limit is None or proof["hudSeconds"][0] > limit)):
        verified = False
        errors.add("readyIdentity")
    if attempts and (require_proof or require_identity or recovered or _guarded(row) or "readyProof" in receipt) and not verified:
        errors.add("missingReadyProof")
    success = ("missingReadyProof" not in errors and receipt.get("submitted") is True and receipt.get("startedRound") == rnd
               and positive(receipt.get("startedRound")) and not receipt.get("alreadyTracked"))
    if len(starts) != 1:
        errors.add("battleStartCount")
    if len(attempts) != 1 or (prep and attempts and rows.index(row) < rows.index(prep[-1])):
        errors.add("readyCount")
    if not success:
        errors.add("readyReceipt")
    interrupted = (any(_interrupted(r) for r in rows) or
                   (records and records[-1].get("decision") == "stop" and not records[-1].get("round")
                    and next((r["round"] for r in reversed(records) if positive(r.get("round"))), None) == rnd))
    if interrupted:
        errors.add("roundInterrupted")
    guarded = [r for r in rows if _guarded(r)]
    if guarded and (len(guarded) != 1 or guarded[0] is not row or not success
                    or (not allow_bond_guard and obj(row.get("coreGuard")).get("reason")=="jointBondLoss")
                    or not _core_evidence(row, records, style_id, mode, strict_core=strict_core)):
        errors.add("coreProtection")
    hand = [r for r in rows if "handGuard" in r or r.get("decisionSource") == hand_guard.SOURCE]
    if hand and (len(hand) != 1 or hand[0] is not row or not success or not _hand_evidence(row, records)):
        errors.add("handGuard")
    if any(r.get("decision") == "prep recovery" and not _recovery_evidence(r) for r in rows):
        errors.add("recoveryBoard")
    if any(obj(r.get("result")).get("submitted") is False or obj(r.get("result")).get("alreadyTracked")
           or not obj(r.get("result")) for r in prep):
        errors.add("notSubmitted")
    state = obj(row.get("state"))
    own = obj(state.get("self"))
    scan = row.get("decisionSource") == "scan-clock"
    last_deployed = next((obj(obj(r.get("state")).get("self"))["deployCount"] for r in reversed(prep)
                          if "deployCount" in obj(obj(r.get("state")).get("self"))), None)
    if not attempts:
        deployed = None
    elif recovered:
        board = obj(result.get("verifiedBoard"))
        deployed = board.get("deployed")
        if (result.get("inputReplayed") is not False or result.get("continuation") != "ready"
                or result.get("reason") not in ("rank_unverified", "hand_sale_mismatch", "layout_picker_missing",
                                               "shop_confirmation", "deployment_not_sent")
                or board.get("canReady") is not True or not positive(board.get("round")) or board["round"] != rnd
                or not board.get("stageId") or not positive(board.get("lp")) or type(board.get("funds")) is not int
                or board["funds"] < 0 or not positive(board.get("cap")) or board["cap"] > 12
                or not positive(deployed) or deployed > board["cap"]
                or (result.get("reason") not in ("rank_unverified", "deployment_not_sent")
                    and deployed != board["cap"])
                or (result.get("reason") == "rank_unverified" and deployed != result.get("deployed"))
                or not number(row.get("timeLeftSec")) or row["timeLeftSec"] < 5):
            errors.add("recoveryBoard")
    elif scan:
        deployed = row.get("deployed")
        floor = 26 if rnd in (14, 15) else 12
        shop_sec = obj(row.get("scanWindow")).get("shopSec")
        upper = max(35, shop_sec) if number(shop_sec) else 35
        if (cmd != "ready" or not row.get("stageId") or type(row.get("start")) is not bool
                or type(row.get("funds")) is not int or row["funds"] < 0 or not number(row.get("reserveSec"))
                or not floor + (18 if row["start"] else 12) <= row["reserveSec"] <= floor + upper
                or not number(row.get("timeLeftSec")) or not 3 <= row["timeLeftSec"] <= row["reserveSec"]):
            errors.add("scanClock")
    else:
        deployed = own.get("deployCount")
        board = own.get("board")
        if (not isinstance(board, list) or sum(obj(p).get("kind") == "chess" for p in board) != deployed
                or not positive(own.get("deployCap")) or (positive(deployed) and deployed > own["deployCap"])):
            errors.add("deploymentMismatch")
    if attempts and (not positive(deployed) or deployed > 12):
        errors.add("noDeployment")
    if attempts and not recovered and (not cmd or row.get("action") != cmd or
                     (cmd == "ready" and not scan and own.get("canReady") is not True)):
        errors.add("readyCommand")
    timing = obj(start.get("readyTiming"))
    before, elapsed = timing.get("beforeSec"), timing.get("elapsedMs")
    logged, reported = start.get("t"), row.get("t")
    # elapsedMs ends at receipt verification. Logging latency must not
    # increase the reserve at the native click or confirmation.
    at = timing.get("verifiedAt") if require_verified_at else logged
    valid = epoch(at) and epoch(reported) and number(before) and positive(elapsed)
    if require_verified_at and starts and not (valid and epoch(logged) and at <= logged <= reported):
        valid = success = False
        errors.add("readySequence")
    if strict_ready and valid and (limit is None or before > limit):
        errors.add("clockMismatch")
    if "initialBeforeSec" in timing:
        initial = timing["initialBeforeSec"]
        if (not number(initial) or not number(before) or not before <= initial <= 600
                or (strict_ready and (initial == before or limit is None or initial > limit))
                or (number(row.get("timeLeftSec")) and initial > row["timeLeftSec"] + .1)):
            errors.add("clockMismatch")
    ready_start = at-elapsed/1000 if valid else None
    if (strict_ready and recovered and result.get("reason") == "rank_unverified"
            and (not positive(result.get("deployed")) or not _rank_calibration(records, start, ready_start, deployed))):
        errors.add("recoveryBoard")
    original = timing.get("initialBeforeSec") if strict_ready else None
    _clock_evidence(rows, ready_start, original if number(original) else before,
                    errors, require_proof, prep_limit(mode, rnd), strict_move_clock=strict_move_clock,
                    move_deadline=move_deadline, withdrawal_times=withdrawal_times, gestures=gestures)
    # A re-scan/re-decision is an input to Ready, never an event after it.
    # The only recovery logged after 'starting battle' is its own Ready receipt.
    for i, event in enumerate(rows):
        kind = event.get("decision")
        if kind not in ("prep recovery", "prep start") or event is row or not starts:
            continue
        if (i >= rows.index(start) or not epoch(event.get("t"))
                or (ready_start is not None and event["t"] > ready_start + .05)):
            errors.add("recoveryOrder" if kind == "prep recovery" else "receiptOrder")
    margin = None
    matched = []
    if valid:
        margin = round(before - elapsed/1000, 3)
        if margin <= 0:
            errors.add("lateReady")
        if before > 600 or (number(row.get("timeLeftSec")) and before > row["timeLeftSec"] + .1):
            errors.add("clockMismatch")
        if logged > reported or rows.index(start) >= rows.index(row):
            errors.add("receiptOrder")
        # Maa stores local wall time with millisecond precision. Keep the
        # tolerance small enough that a different tap cannot fill a gap.
        matched = [x for x in clicks if ready_start-.05 <= x <= at+.05]
        # The second HUD check can only shorten the original clock. Its
        # recorded budget starts before the physical click. Even granting
        # that entire interval after the click must cover the boundary.
        if verified and require_identity:
            budget = proof["clickBudgetMs"]/1000
            if budget > before + (0 if strict_ready else .05):
                errors.add("clockMismatch")
            if len(matched) == 1 and at > matched[0] + budget + .05:
                errors.add("lateReady")
    elif starts:
        errors.add("readyTiming")
    if starts and len(matched) != 1:
        errors.add("deviceReadyCount")
    task = None
    if native_ready is not None:
        if (verified and len(matched) == 1
                and not (strict_ready and errors.intersection({"clockMismatch", "lateReady",
                                                               "roundInterrupted", "recoveryBoard"}))):
            task = _native_ready(*native_ready, ready_start, at, matched[0], proof,
                                 deadline=ready_start+before if strict_ready else None,
                                 strict_timeline=strict_timeline, check_click_window=check_click_window,
                                 require_dispatch=require_dispatch, check_settle=check_settle)
            if task is not None and strict_timeline:
                from desktop_round_order import ready_order_ok
                if not ready_order_ok(records, rnd, start, native_ready[2], task):
                    errors.add("receiptOrder")
                    task = None
        if task is None:
            errors.add("readySequence")
            success = False
    early = [r for r in rows if _early(r)]
    layout = None
    if early:
        if len(early) == 1 and early[0] is row and success and valid:
            layout = _early_layout(row, records, gestures, ready_start, before)
        if not layout:
            errors.add("earlyLayout")
    return dict(round=rnd, actions=len(prep), deployed=deployed, lastObservedDeployment=last_deployed,
                prepCutoffs=sum(r.get("decision") == "prep cutoff" for r in rows),
                readyRequests=len(attempts), readyUnverified=sum(r.get("decision") == "ready unverified" for r in rows),
                startingBattle=len(starts), readyReceipt=success, readySignal=proof.get("signal") if verified else None,
                **(dict(readyTask=task, confirmedPrompt=proof.get("confirmedPrompt")) if native_ready is not None else {}),
                **(dict(promptSource=proof["promptSource"],promptGapMs=proof["promptGapMs"])
                   if blurred and success and task is not None else {}),
                **({k: proof[k] for k in ("modeId", "hudSeconds", "clickBudgetMs")}
                   if require_identity and success else {}),
                **(dict(hudGapMs=proof["hudGapMs"]) if require_gap and success else {}),
                **(dict(pcSettle=proof["pcSettle"]) if "pcSettle" in proof and success else {}),
                readySource=result.get("reason") if recovered else row.get("decisionSource") or cmd,
                coreProtected=bool(guarded and not errors),
                candidateChanges=len(changes),
                handGuardReady=bool(hand and not errors),
                earlyLayout=layout if not errors else None,
                timed=valid, beforeSec=before if number(before) else None, elapsedMs=elapsed if number(elapsed) else None,
                marginSec=margin, deviceReady=len(matched), deviceActions=actual,
                prepIntervals=_prep_intervals(rows, ready_start) if success and len(starts)==1 else None,
                readyAt=stamp(at), deviceReadyAt=stamp(matched[0]) if len(matched) == 1 else None,
                flags=sorted(errors))


def _briefing_conflict(status, opening, rows, worker):
    """A standard MuMu prewarm cannot inherit an attached game or run squad-10."""
    result = obj(opening.get("result"))
    if (positive(opening.get("round")) or {"mode", "band", "stage", "shopLevel"} <= result.keys()
            or positive(status.get("attachedRound")) or positive(status.get("equipmentAfterRound"))
            or status.get("squad10Enabled") is True or positive(status.get("squad10Scored"))
            or positive(status.get("squad10Changed")) or obj(status.get("squad10Last")).get("plan") == "squad-10"):
        return True
    # File order disambiguates events sharing one timestamp. A warning that
    # merely observes the preparation screen is not a preparation action.
    for row in rows:
        if row is opening:
            break
        if row.get("decision") in ("prep start", "prep", "starting battle", "prep recovery"):
            return True
    return any(obj(obj(row.get("alphaArk")).get("squad10")).get("plan") == "squad-10"
               for row in rows + worker)


def _terminal_stop(status):
    """Equipment handoff and shell recovery both terminate the worker."""
    if status.get("state") != "done":
        return False
    stopped = status.get("equipmentStopMs")
    if ((type(stopped) is int and 1_500_000_000_000 < stopped < 4_102_444_800_000)
            or status.get("message") in ("已按请求停止。", "控制进程已退出，未收到结算回执。")):
        return True
    recovered = status.get("recoveredAt")
    try:
        return isinstance(recovered, str) and datetime.fromisoformat(recovered).tzinfo is not None
    except ValueError:
        return False


def _ready_origin(req, status, opening, *, strict=False):
    """The prewarm must have left its wait and reached a real briefing."""
    owner = req.get("ownerPid")
    created = req.get("ownerCreatedUtcFileTime")
    if strict:
        started = opening.get("t")
        if (not epoch(started) or not positive(created)
                or created > (started + 11644473600 + 1) * 10_000_000
                or status.get("attachedRound") is not None
                or any(status.get(k, False) is not False for k in
                       ("alliance13Enabled", "reverse", "squad10Enabled"))):
            return False
    return (status.get("start") == "jointBriefing" and status.get("waitingBriefing") is False
            and opening.get("screen") == "briefing"
            and positive(owner) and owner <= 0xffffffff and owner != status.get("pid")
            and positive(status.get("pid")) and status["pid"] <= 0xffffffff
            and positive(created) and created <= 0x7fffffffffffffff
            and not any(key in req for key in ("confirm", "confirmed", "unlock", "stopVersion"))
            and all(not (record.get("readOnly") is True or record.get("verifiedLive") is False
                         or record.get("deviceInputs") == 0) for record in (req, status)))


def _offline_source(records):
    return any(r.get("replay") or r.get("offline") or r.get("dryRun")
               or r.get("mode") in ("replay", "offline") for r in records)


def _command_source(rows, worker, status, errors):
    """A failed game can prove command use without proving a settlement."""
    if errors.intersection({
            "notJoint", "notLive", "notStarted", "sessionMismatch", "buildMismatch", "matchIdentity",
            "multipleGames", "entryCount", "partialAttach", "readyOrigin", "openingStyle", "mixedMatch",
            "eventTime", "statusTime", "outsideMatch", "invalidRound", "roundSequence", "duration",
            "decisionsMalformed", "decisionsUnreadable", "workerLogMalformed", "workerLogUnreadable",
            "duplicateCommand", "missingCommandId", "deploymentRecovery"}):
        return False
    if _offline_source(worker):
        return False
    if (not positive(status.get("actions")) or status["actions"] != sum(
            r.get("decision") == "prep" and "result" in r for r in rows)):
        return False
    if "workerMismatch" not in errors:
        return True
    # Live.log omits commandId on stdout. Only trust a matching prefix when
    # the sole lost event was a command-free settlement or manual stop.
    tail = rows[-1]
    return (errors <= {"workerMismatch", "operatorAssisted", "interruption", "noSettlement"}
            and "commandId" not in tail
            and ((tail.get("decision") == "match end" and status.get("state") == "done"
                  and sum(r.get("decision") == "match end" for r in rows) == 1)
                 or (tail.get("decision") == MANUAL_ROSTER and status.get("state") == "stopped"
                     and not any(r.get("decision") == "match end" for r in rows)))
            and _worker_trace(worker) == _worker_trace(rows[:-1]))


def _distinct_ready_nodes(native):
    """Action, recognition and node IDs identify different records within a tasker."""
    _, done, starts, _ = native
    nodes, recos = set(), set()
    for aid, entries in done.items():
        if len(entries) != 1 or len(starts.get(aid, ())) != 1:
            return False
        _, node, _ = entries[0]
        start = starts[aid][0][1]
        nid, rid = node.get("node_id"), node.get("reco_id")
        if (not positive(nid) or not positive(rid) or nid in nodes or rid in recos
                or not positive(obj(start.get("parent")).get("id"))):
            return False
        nodes.add(nid)
        recos.add(rid)
    return True


def _worker_exit_matches(req, status, exit_record, session, *, require_run_id):
    """A stale zero exit for the same short session and reused PID is not sufficient."""
    expected = {"session", "pid", "exitCode"}
    if require_run_id:
        expected.add("runId")
        run_id = req.get("runId")
        if (not isinstance(run_id, str) or not re.fullmatch("[0-9a-f]{32}", run_id)
                or not session or not session.endswith("-" + run_id[:6])
                or status.get("runId") != run_id or exit_record.get("runId") != run_id):
            return False
    return (set(exit_record) == expected and req.get("workerExitRequired") is True
            and exit_record.get("session") == session and positive(status.get("pid"))
            and positive(exit_record.get("pid")) and exit_record["pid"] == status["pid"]
            and type(exit_record.get("exitCode")) is int and exit_record["exitCode"] == 0)


def audit_session(directory, *, seen_commands=None, seen_runs=None):
    """Measure one session. Never infer a victory or absence of input from a missing file."""
    path = Path(directory)
    raw = path.name == "decisions.jsonl" or (path / "decisions.jsonl").is_file()
    if path.name == "decisions.jsonl":
        path = path.parent
    root = path.parent if raw else path / "live" / "alpha-ark"
    errors = set()
    req, status = {}, {}
    if raw:
        errors.add("legacyOrReplay")
        game, rows, prelude = path.name, read_rows(path / "decisions.jsonl", errors), 0
    else:
        req = load(path / "request.json", errors, "request")
        status = load(path / "status.json", errors, "status")
        if not (path / "started").is_file():
            errors.add("notStarted")
        game, rows, prelude = _game_rows(root, errors)
    worker = read_rows(path / "worker.log", errors, True) if not raw else []
    if not raw and _worker_trace(rows) != _worker_trace(worker):
        errors.add("workerMismatch")
    if not _battle_waits_ok(rows):
        errors.add("receiptOrder")
    # A bad request is evidence of a failed attempt. Never propagate a list
    # or object to the set used to deduplicate a batch of attempts.
    session, device = _identity(req.get("session")), _identity(req.get("device"))
    if (not session or session != path.name or status.get("session") != session
            or device not in DEVICE or status.get("device") != device):
        errors.add("sessionMismatch")
    if any(not _identity(req.get(k)) or status.get(k) != req[k] for k in ("buildId", "clientVersion")):
        errors.add("buildMismatch")
    replay = raw or _offline_source([req, status, *rows]) or _offline_source(worker)
    if replay or any(r.get("mode") != "auto" for r in rows):
        errors.add("notLive")
    entries = [r for r in rows if r.get("decision") in ENTRY]
    ends = [r for r in rows if r.get("decision") == "match end"]
    opening = entries[0] if entries else {}
    fresh = opening.get("decision") == "match start"
    intro = obj(opening.get("action" if fresh else "result"))
    mode_id, band = _identity(intro.get("mode")), _identity(intro.get("band"))
    joint = req.get("mode") == status.get("mode") == "joint" and mode_id in MODES
    if not joint:
        errors.add("notJoint")
    # The pre-warm request deliberately leaves both fields blank. The
    # opening observation supplies them after matching, before the first turn.
    if (not band or req.get("modeId") not in (None, "", mode_id) or req.get("commander") not in (None, "", band)
            or status.get("modeId") not in (None, mode_id) or status.get("commander") not in (None, band)):
        errors.add("matchIdentity")
    if len(entries) != 1:
        errors.add("entryCount")
    if not fresh or req.get("start") != "jointBriefing":
        errors.add("partialAttach")
    terminal = ends[-1] if ends else {}
    end_result = obj(terminal.get("result"))
    if len(ends) != 1 or status.get("state") != "done":
        errors.add("noSettlement")
    if any(r.get("decision") == MANUAL_ROSTER for r in rows + worker):
        errors.add("operatorAssisted")
    if (status.get("stopReason") is not None or status.get("unverified", False) is not False
            or any(_interrupted(r) for r in rows + worker)):
        errors.add("interruption")
    times = [r.get("t") for r in rows]
    if not times or not all(map(epoch, times)) or times != sorted(times):
        errors.add("eventTime")
    start_t, end_t = opening.get("t"), terminal.get("t")
    duration = round(end_t-start_t, 3) if epoch(start_t) and epoch(end_t) else None
    last_t = times[-1] if times else None
    observed = round(last_t-start_t, 3) if epoch(start_t) and epoch(last_t) and last_t >= start_t else None
    if ends and (duration is None or duration <= 0):
        errors.add("duration")
    zone = updated_at = None
    try:
        updated = datetime.fromisoformat(status.get("updatedAt", ""))
        zone = updated.tzinfo
        if zone is not None:
            updated_at = updated.timestamp()
        if zone is None or (epoch(end_t) and updated.timestamp() + 1 < end_t):
            errors.add("statusTime")
    except (ValueError, TypeError):
        errors.add("statusTime")
    eligible = joint and not replay and not errors.intersection(
        {"notLive", "notStarted", "sessionMismatch", "matchIdentity", "workerMismatch", "multipleGames"})
    window = (start_t, end_t) if epoch(start_t) and epoch(end_t) else None
    tactic_nodes, supply_nodes = [], []
    version = re.fullmatch(r"v?([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})", str(req.get("clientVersion", "")))
    release = tuple(map(int, version.groups())) if version else ()
    strict_evidence = joint and not raw and release >= (0, 8, 2)
    if joint and not raw and release >= (0, 8, 5) and ends:
        # Report.finish writes these exact messages only for unknown results.
        text = status.get("message")
        if (isinstance(text, str) and (text in ("正在战斗", "正在就绪") or re.fullmatch(
                r"本局已结算，结果未识别(?:，通过 [0-9]+ 回合)?，未开启下一局", text))):
            errors.add("settlementMismatch")
    if strict_evidence:
        # Reserve the whole launch identity even when a later exit check fails.
        # Independent launches may share the short suffix of the session name.
        run = req.get("runId")
        if (seen_runs is not None and isinstance(run, str) and re.fullmatch("[a-f0-9]{32}", run)
                and session and session.endswith("-"+run[:6])):
            if run in seen_runs:
                errors.add("reusedRun")
            seen_runs.add(run)
        if "stopChannel" in req:
            from desktop_stop_channel import event_name
            try:
                event_name(req)  # Format only. Never open a Windows handle.
            except ValueError:
                errors.add("readyOrigin")
        if status.get("message") == "无法核对停止通道，已停止接管":
            errors.add("interruption")
        if not _same_tactic_projection(rows, worker, all_events=release >= (0, 8, 5)):
            errors.add("workerMismatch")
            eligible = False
    if joint and not raw and release >= (0, 8, 0):
        # The worker cannot attest to what happens after the last log flush.
        exit_record = load(path / "worker-exit.json", errors, "workerExit")
        if ((path / "worker-exit.json.tmp").exists() or not _worker_exit_matches(
                req, status, exit_record, session, require_run_id=strict_evidence)):
            errors.add("workerExit")
            eligible = False
    if joint and not raw and release >= (0, 7, 9):
        from desktop_policy_receipt import matches
        if not matches(rows, worker, session, require_integrity=release >= (0, 8, 0)):
            errors.add("workerMismatch")
            eligible = False
    if not raw and not release:
        errors.add("buildMismatch")
    verified_model = None
    if joint and not raw and release >= (0, 7, 4):
        # Selecting an option, even with a correct digest, does not prove
        # that the sidecar ever predicted with this session's checkpoint.
        import desktop_alpha
        chosen = req.get("alphaModel")
        if (not isinstance(chosen, str) or chosen not in desktop_alpha.HASHES
                or req.get("alphaModelSha256") != desktop_alpha.HASHES[chosen]
                or status.get("alphaModel") != chosen
                or status.get("alphaModelSha256") != desktop_alpha.HASHES[chosen]
                or status.get("alphaModelLoaded") is not True
                or status.get("model") != desktop_alpha.label(chosen)):
            errors.add("alphaModelMismatch")
        else:
            verified_model = chosen
    native_ready = ([], {}, {}, device) if eligible and release >= (0, 5, 7) else None
    strict_timeline = release >= (0, 6, 2)
    reject_mumu_supply = strict_timeline and device == "adb" and mode_id == "mode_multi_funny"
    if strict_timeline:
        if any(_extra_ready(row) for row in rows + worker):
            errors.add("readySequence")
        if _stopped_status(status, reject_mumu_supply):
            errors.add("interruption")
    timeline = [] if eligible and release >= (0, 6, 3) else None
    check_claims = release >= (0, 6, 5)
    check_sales = release >= (0, 6, 7)
    style_id = req.get("style")
    strict_opening = release >= (0, 6, 8)
    strict_origin = release >= (0, 6, 9)
    if strict_origin and joint and not _ready_origin(req, status, opening, strict=release >= (0, 8, 5)):
        errors.add("readyOrigin")
    if strict_origin and joint and reject_mumu_supply:
        if fresh and req.get("start") == "jointBriefing" and _briefing_conflict(status, opening, rows, worker):
            errors.add("readyOrigin")
        if _terminal_stop(status):
            errors.add("interruption")
    if (check_sales and fresh and req.get("start") == "jointBriefing"
            and (strict_opening or mode_id == "mode_multi_funny")):
        style_id = _opening_style(req, status, intro, rows, strict=strict_opening, errors=errors)
        if not style_id:
            errors.add("openingStyle")
    tactic_bounds = {} if strict_evidence else None
    hand_actions = {} if release >= (0, 12, 9) else None
    hand_lifecycle = {} if hand_actions is not None else None
    retained_lines = [] if release >= (0,13,0) and any(
        "retainedSummons" in obj(r.get("result")) for r in rows) else None
    clicks, other = native_events(root / "maa", status.get("pid"), zone, device, errors, window,
                                  tactic_nodes, native_ready, supply_nodes,
                                  retained_lines=retained_lines,
                                  hand_actions=hand_actions, hand_lifecycle=hand_lifecycle,
                                  reject_mumu_supply=reject_mumu_supply, timeline=timeline,
                                  check_shop_inputs=check_claims, check_sales=check_sales,
                                  check_ready_origin=strict_origin, check_tactic_origin=release >= (0,7,9),
                                  check_tactic_receipts=release >= (0,8,0),
                                  reject_failed_task=release >= (0,8,1),
                                  tactic_bounds=tactic_bounds, strict_tactics=release >= (0,8,4),
                                  ordered_tactics=release >= (0,8,5),
                                  check_ready_status=release >= (0,8,5),
                                  supply_until=updated_at if release >= (0,8,9) else None,
                                  strict_ready_echo=release >= (0,9,0),
                                  briefing_wait=480 if release >= (0,8,5) and fresh and
                                  req.get("start") == "jointBriefing" else None) if eligible else ([], [])
    settlement = ("missing" if "noSettlement" in errors else
                  "unverified" if "settlementMismatch" in errors else
                  _settlement(terminal, status, rows, mode_id, errors, strict_timeline=strict_timeline))
    ordered, ids, start_rounds = [], [], []
    stages, bosses, disabled = set(), set(), set()
    for row_index, row in enumerate(rows):
        kind, rnd = row.get("decision"), row.get("round")
        if release >= (0,13,0):
            receipt = obj(row.get("result"))
            own = obj(obj(row.get("state")).get("self"))
            original, hand = own.get("board"), own.get("hand")
            layout_skip = obj(receipt.get("layout")).get("skipped")
            retained = obj(receipt.get("adapterLayout")).get("retained") is True
            full = (layout_skip=="noFreeSlot" and receipt.get("tailSkipped")=="noFreeSlot"
                    and isinstance(hand,list) and len(hand)==10
                    and all(obj(p).get("kind") in ("chess","token") for p in hand)
                    and positive(own.get("deployCount")) and own["deployCount"]==own.get("deployCap"))
            missing = (kind=="prep" and row.get("action")=="end" and verified_model=="econ-v0.4.0"
                       and not obj(receipt.get("layout")))
            if ("retainedSummons" in receipt or layout_skip=="retainedSummons"
                    or receipt.get("tailSkipped")=="retainedSummons"
                    or ((missing or retained and not full) and isinstance(original,list)
                        and any(obj(p).get("kind")=="token" for p in original))):
                from desktop_end_guard import valid_retained_summons
                _kit_path()
                previous = next((r.get("t") for r in reversed(rows[:row_index])
                                 if r.get("decision") in ("prep start","prep","prep recovery")),start_t)
                at = row.get("t")
                sent = [t for t in clicks if epoch(previous) and epoch(at) and previous<t<=at]
                if (verified_model!="econ-v0.4.0" or not isinstance(game,str) or not game[4:].isdigit()
                        or not valid_retained_summons(row,int(game[4:]),mode_id) or len(sent)!=1
                        or not _retained_native(retained_lines or [],status.get("pid"),zone,previous,sent[0],at)):
                    errors.add("retainedSummonsMismatch")
        if release >= (0, 11, 2) and kind in ("equipment reward", "pager reward", "equipment reward already closed"):
            from desktop_equipment_reward import recorded
            if not recorded(row):
                errors.add("equipmentReward")
        alpha = obj(row.get("alphaArk"))
        # The shop recovery validator also consumes these summaries. Keep
        # explicit False for the unresolved-rank branch, never accept 0/1.
        if kind in ("holdings refresh", "prep start", "calibration"):
            scan = obj(row.get("result"))
            if "applied" in scan and type(scan["applied"]) is not bool:
                errors.add("recoveryBoard")
        fills = {"fillBeforeRemoval", "fillBeforeBuy"}
        if fills.intersection(row) or fills.intersection(alpha):
            from desktop_replacement import valid_record
            if (fills.intersection(row) or ("fillBeforeBuy" in alpha and release < (0,7,8))
                    or not valid_record(row, device, strict=release >= (0,7,8),
                                        previous=rows[row_index-1] if row_index and release >= (0,8,0) else None)):
                errors.add("candidateGuard")
        if "openingGuard" in row or ("openingGuard" in alpha and (
                not desktop_first_field.valid_record(row) or obj(alpha["openingGuard"]).get("device", device) != device)):
            errors.add("openingGuard")
        if "candidateGuard" in row or (_candidate_marked(row) and kind != "prep"):
            errors.add("candidateGuard")
        if _guarded(row) and kind != "prep":
            errors.add("coreProtection")
        if "interruptedHandGuard" in row or (kind != "prep" and (
                "handGuard" in row or row.get("decisionSource") == hand_guard.SOURCE)):
            errors.add("handGuard")
        if _early(row) and kind != "prep":
            errors.add("earlyLayout")
        if kind == "prep recovery" and obj(row.get("result")).get("reason") == "deployment_not_sent":
            recovery = row["result"]
            if (not game[4:].isdigit() or recovery.get("game") != int(game[4:])
                    or not _deployment_fallback(row)):
                errors.add("deploymentRecovery")
            elif isinstance(recovery["commandId"], str):
                ids.append(recovery["commandId"])
        if "commandId" in row:
            if not isinstance(row["commandId"], str) or not row["commandId"]:
                errors.add("missingCommandId")
            else:
                ids.append(row["commandId"])
            if (not epoch(row.get("t")) or not epoch(start_t) or row["t"] < start_t
                    or (epoch(end_t) and row["t"] > end_t)):
                errors.add("outsideMatch")
        if kind in ("prep", "prep start", "starting battle", "prep cutoff", "prep recovery"):
            if not positive(rnd) or rnd > 15:
                errors.add("invalidRound")
                continue
            if not epoch(row.get("t")) or not epoch(start_t) or row["t"] < start_t or (epoch(end_t) and row["t"] > end_t):
                errors.add("outsideMatch")
            ordered.append(rnd)
        if kind == "starting battle":
            start_rounds.append(rnd)
        if _recovery_request(row):
            board = obj(obj(row.get("result")).get("verifiedBoard"))
            if board.get("modeId") != mode_id or board.get("bandId") != band:
                errors.add("mixedMatch")
            stage = board.get("stageId")
        elif kind != "prep":
            continue
        elif row.get("decisionSource") == "scan-clock":
            stage = row.get("stageId")
        else:
            st = obj(row.get("state"))
            match = obj(st.get("match"))
            stage = match.get("stageId")
            own = obj(st.get("self"))
            if strict_evidence and "canReady" in own and type(own["canReady"]) is not bool:
                errors.add("clockMismatch")
            if (obj(st.get("config")).get("modeId") != mode_id or not positive(match.get("round")) or match["round"] != rnd
                    or obj(st.get("self")).get("bandId") != band):
                errors.add("mixedMatch")
            if "commandId" not in row:
                errors.add("missingCommandId")
            if isinstance(match.get("bossId"), str) and match["bossId"]:
                bosses.add(match["bossId"])
            bonds = match.get("disabledBonds")
            if isinstance(bonds, list) and all(isinstance(k, str) for k in bonds):
                disabled.add(tuple(sorted(bonds)))
        if not isinstance(stage, str) or not stage:
            errors.add("mixedMatch")
        else:
            stages.add(stage)
    if len(stages) > 1 or len(bosses) > 1 or len(disabled) > 1:
        errors.add("mixedMatch")
    if len(ids) != len(set(ids)):
        errors.add("duplicateCommand")
    first = opening.get("round") if not fresh and positive(opening.get("round")) else 1
    if not ordered or ordered != sorted(ordered) or set(ordered) != set(range(first, max(ordered, default=0)+1)):
        errors.add("roundSequence")
    if strict_origin and (eligible or "workerMismatch" in errors):
        # Live.decide emits uuid4().hex, unlike local task IDs which can restart.
        current = {value for value in ids if re.fullmatch("[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}", value)}
        if eligible and len(current) != len(set(ids)):
            errors.add("invalidCommandId")
        if (seen_commands is not None and current and len(current) == len(ids)
                and _command_source(rows, worker, status, errors)):
            keys = {(req["clientVersion"], req["buildId"], device, mode_id, value) for value in current}
            if eligible and keys & seen_commands:
                errors.add("reusedCommand")
            if not eligible:
                # Diagnostics outside the stdout projection cannot bind a UUID.
                backed = {r.get("commandId") for r in rows if r.get("decision") == "prep"
                          and obj(r.get("result")) and obj(r.get("command")).get("name") == r.get("action")
                          and _identity(r.get("action"))}
                keys = {key for key in keys if key[-1] in backed}
            seen_commands.update(keys)
    if not ordered or terminal.get("round") != ordered[-1]:
        errors.add("incompleteRounds")
    if release < (0, 5, 4) and any(obj(r.get("result")).get("reason") == "deployment_not_sent" for r in rows):
        errors.add("deploymentRecovery")
    for row in rows:
        details = obj(row.get("result"))
        if "recoverySource" in details or "recoveryFrames" in details:
            from desktop_bench_review import duplicate_recovery_source
            if (release < (0,8,7) or row.get("decision")!="prep recovery"
                    or details.get("reason")!="deployment_not_sent" or mode_id!="mode_multi_abyss"
                    or not duplicate_recovery_source(req,details.get("moveProof"))):
                errors.add("deploymentRecovery")
    if "readyInterruption" in status or any("readyFailure" in r for r in rows):
        errors.add("interruption")
    if release >= (0, 5, 2) and any("openingGuard" in obj(r.get("alphaArk"))
            and obj(r["alphaArk"]["openingGuard"]).get("device") != device for r in rows):
        errors.add("openingGuard")
    strict_moves = release >= (0, 4, 6)
    gestures = _gameplay(rows, other, strict_moves=strict_moves, strict_rack=release >= (0, 11, 1))
    move_flags, verified_moves, move_caps = {}, Counter(), {}
    withdrawal_times = {} if eligible and release >= (0, 7, 7) else None
    if strict_moves and eligible:
        from desktop_move_audit import move_audit
        move_flags, verified_moves = move_audit(rows, root / "maa", status.get("pid"), zone, device,
                                                require_hud=release >= (0, 5, 1),
                                                require_source=release >= (0, 5, 2),
                                                require_repeat=release >= (0, 7, 5),
                                                strict_dispatch=release >= (0, 7, 8),
                                                withdrawal_times=withdrawal_times,
                                                deadline_caps=move_caps if release >= (0, 7, 5) else None)
        gestures.update(verified_moves)
        for found in move_flags.values():
            errors.update(found)
    current = release >= (0, 3, 7)
    if eligible:
        from desktop_shop_audit import recovery_errors
        errors.update(recovery_errors(rows, root / "maa", status.get("pid"), zone, device,
                                      strict=release >= (0, 4, 5)))
    if joint and release >= (0, 11, 3):
        from desktop_coupon import audit as coupon_audit
        if not coupon_audit(rows):
            errors.add("couponReceipt")
    if joint and release >= (0, 13, 5):
        from desktop_shop_level import audit as level_audit
        if not level_audit(rows, mode_id, end_t, device if release >= (0,13,6) else None):
            errors.add("shopLevel")
    if joint and release >= (0, 10, 4):
        from desktop_shop_debit import audit
        if not audit(rows, mode_id, end_t, require_hand=release >= (0, 10, 5),
                     require_elite=release >= (0, 10, 6), require_gear=release >= (0, 10, 7),
                     require_cascade=release >= (0, 10, 8)):
            errors.add("shopDebit")
    if not _scan_evidence(rows, device, mode_id, release >= (0, 4, 4)):
        errors.add("scanClock")
    required = current or status.get("readyEvidence") == "same-round-v1" or (joint and fresh)
    require_candidates = (joint and release >= (0, 4, 2)) or "candidateChanges" in status
    rounds = [_round(n, rows, clicks, gestures, required, mode_id, other, require_candidates,
                     require_identity=release >= (0, 4, 8), style_id=style_id, native_ready=native_ready,
                     allow_bond_guard=release >= (0, 8, 2), strict_core=release >= (0, 8, 5),
                     allow_backdrop=release >= (0, 8, 8),
                     require_gap=release >= (0, 9, 2),
                     check_settle=release >= (0, 9, 3),
                     strict_ready=release >= (0, 6, 1), strict_shop=release >= (0, 6, 2),
                     strict_timeline=strict_timeline, check_click_window=release >= (0, 6, 3),
                     check_origin=strict_origin, require_verified_at=release >= (0, 7, 1),
                     strict_move_clock=release >= (0, 7, 5), require_dispatch=release >= (0, 7, 6),
                     move_deadline=move_caps.get(n), withdrawal_times=withdrawal_times)
              for n in sorted(set(ordered))]
    if timeline is not None:
        if check_sales:
            _sale_ledger(rows, errors, worker)
            if hand_actions is not None and not _hand_sales_valid(
                    rows, hand_actions, device, mode_id, lifecycle=hand_lifecycle):
                errors.add("handSaleEvidenceMismatch")
            # Report.record counts a prep result once, even for a multi-sale end.
            actions = sum(r.get("decision") == "prep" and "result" in r for r in rows)
            if type(status.get("actions")) is not int or status["actions"] != actions:
                errors.add("actionCountMismatch")
        _input_order(rows, timeline, start_t, end_t, updated_at, rounds, errors,
                     require_receipts=release >= (0, 6, 4), check_claims=check_claims)
        if "interruption" in errors and settlement in ("completed", "defeat"):
            settlement = "interrupted"
    if native_ready is not None:
        total = 3*len(rounds) + sum(r["confirmedPrompt"] is True for r in rounds)
        if strict_origin and not _distinct_ready_nodes(native_ready):
            errors.add("readySequence")
        if (len(native_ready[0]) != total or len(native_ready[1]) != total or len(native_ready[2]) != total
                or len({r["readyTask"] for r in rounds if r["readyTask"]}) != len(rounds)):
            errors.add("readySequence")
    for result in rounds:
        if result["round"] in move_flags:
            result["flags"] = sorted(set(result["flags"]) | move_flags[result["round"]])
    if any(r["flags"] for r in rounds):
        errors.add("roundChecks")
    for r in rounds:
        errors.update({"recoveryOrder", "receiptOrder", "recoveryBoard"}.intersection(r["flags"]))
        if strict_origin and "readySequence" in r["flags"]:
            errors.add("readySequence")
        if strict_timeline and {"readyCount", "battleStartCount"}.intersection(r["flags"]):
            errors.add("readySequence")
    counts = Counter(r.get("decision") for r in rows)
    # A 062 MuMu standard supply can only be observed. A partial three-slot
    # row or handoff in either log must not turn into unattended evidence.
    if (release >= (0,6,2) and device == "adb" and mode_id == "mode_multi_funny"
            and any(r.get("decision") in ("supply observed","supply draft","supply handoff",
                                         "supply grid unsupported") for r in rows + worker)):
        errors.add("supplyChain")
    if (device=="pc" and release >= (0,8,9)
            and any(r.get("decision")=="supply observed" for r in rows+worker)):
        errors.add("supplyChain")
    supply_picks = sum(r.get("decision")=="supply draft" and "supplyTiming" in obj(r.get("result")) for r in rows)
    if supply_nodes or counts["supply draft"] or counts["supply handoff"] or release >= (0,5,8):
        from desktop_supply_native import valid_supply
        # Every PC joint supply decision in this build goes through the six-slot
        # controller. A truncated row must not fall back to an older three-slot log.
        if release >= (0,5,8) and device == "pc" and any(
                "supplyTiming" not in obj(r.get("result"))
                or obj(obj(r.get("state")).get("self")).get("bandId") != band
                for r in rows if r.get("decision") == "supply draft"):
            errors.add("supplyChain")
        if not valid_supply(rows,supply_nodes,device,mode_id):
            errors.add("supplyChain")
        if supply_picks or counts["supply handoff"] or release >= (0,5,8):
            for key,count in (("supplyPicks",supply_picks),("supplyHandoffs",counts["supply handoff"])):
                if type(status.get(key)) is not int or status[key]!=count:
                    errors.add("supplyChain")
    tactic_picks = sum(r.get("decision")=="tactic draft" and "tacticTiming" in obj(r.get("result")) for r in rows)
    if release >= (0,5,6) or tactic_picks or counts["tactic handoff"]:
        if not _tactic_chain(rows,tactic_nodes,mode_id,band,stages,require_dispatch=release >= (0,7,9),
                             bounds=tactic_bounds,strict=release >= (0,8,4),ordered=release >= (0,8,5)):
            errors.add("tacticChain")
        for key,count in (("tacticPicks",tactic_picks),("tacticHandoffs",counts["tactic handoff"])):
            if type(status.get(key)) is not int or status[key]!=count:
                errors.add("tacticCounts")
    changes = sum(r.get("decision") == "prep" and _candidate_marked(r) for r in rows)
    if ((require_candidates or changes) and
            (type(status.get("candidateChanges")) is not int or status["candidateChanges"] != changes)):
        errors.add("candidateCount")
    early_ready = sum(r.get("decision") == "prep" and r.get("decisionSource") in ("clock", "scan-clock", hand_guard.SOURCE, EQUIP_CLOCK)
                      and ("handGuard" not in r or obj(r["handGuard"]).get("status") == "confirmed") for r in rows)
    openings = sum("openingGuard" in obj(row.get("alphaArk")) for row in rows)
    for key, count in (("earlyReady", early_ready), ("recoveries", counts["prep recovery"]), ("openingMoves", openings)):
        if ((required or key in status)
                and (type(status.get(key, 0)) is not int or status.get(key, 0) != count)):
            errors.add("statusCounts")
    if (status.get("readyRounds", []) != start_rounds or not all(positive(i) for i in status.get("readyRounds", []))
            or type(status.get("actions")) is not int or status["actions"] != counts["prep"]):
        errors.add("statusCounts")
    if status.get("cutoffs", 0) or counts["prep cutoff"]:
        errors.add("prepCutoff")
    if (len(clicks) != len(start_rounds) or len({r["deviceReadyAt"] for r in rounds
            if r["deviceReadyAt"] is not None}) != len(clicks)):
        errors.add("deviceReadyTotal")
    margins = [r["marginSec"] for r in rounds if r["marginSec"] is not None]
    protected = sum(r["coreProtected"] for r in rounds)
    hand_ready = sum(r["handGuardReady"] for r in rounds)
    if type(status.get("handGuardReady", 0)) is not int or status.get("handGuardReady", 0) != hand_ready:
        errors.add("handGuardCount")
    early = sum(bool(r["earlyLayout"]) for r in rounds)
    short = sum(r["earlyLayout"] == "short" for r in rounds)
    for key, count in (("earlyLayout", early), ("shortLayouts", short)):
        if type(status.get(key, 0)) is not int or status.get(key, 0) != count:
            errors.add("layoutCount")
    if type(status.get("protected", 0)) is not int or status.get("protected", 0) != protected:
        errors.add("protectionCount")
    if status.get("unverifiedReady"):
        errors.add("readyUnverified")
    if required and status.get("readyEvidence") != "same-round-v1":
        errors.add("readyEvidence")
    if required or "timedReady" in status or "minReadyMarginSec" in status:
        recorded = status.get("minReadyMarginSec")
        if (type(status.get("timedReady", 0)) is not int or status.get("timedReady", 0) != len(margins)
                or (margins and (not number(recorded) or recorded <= 0 or abs(recorded - min(margins)) > .001))
                or (not margins and recorded is not None)):
            errors.add("statusTiming")
    controlled = eligible and any(r["deviceActions"] or r["deviceReady"] for r in rounds)
    if not controlled:
        errors.add("noDeviceEvidence")
    if not any(r["deviceActions"] for r in rounds):
        errors.add("noGameplayEvidence")
    structural = {"readyOrigin", "reusedRun", "reusedCommand", "invalidCommandId", "buildMismatch", "openingStyle", "entryCount", "partialAttach", "multipleGames", "mixedMatch", "interruption", "noSettlement", "operatorAssisted",
                  "outsideMatch", "eventTime", "duration", "roundSequence", "invalidRound", "incompleteRounds",
                  "recoveryOrder", "receiptOrder", "deploymentRecovery", "recoveryBoard", "tacticChain","tacticCounts",
                  "readySequence","supplyChain", "inputAfterReady", "inputAfterStop",
                  "duplicateRefresh", "recoveryUnverified", "inputReceipt", "receiptInputMissing",
                  "deviceInputMalformed", "deviceInputDuplicate"}
    if check_claims:
        structural.update(("deviceLogMissing", "deviceLogUnreadable"))
    if check_sales:
        structural.update(("duplicateSaleUid", "saleTargetMismatch", "saleEchoMissing",
                           "saleActionMissing", "actionCountMismatch", "soldUidPresent", "saleEstimateMismatch",
                           "handSaleEvidenceMismatch"))
    if strict_timeline:
        structural.add("settlementMismatch")
    structural.add("alphaModelMismatch")
    structural.add("retainedSummonsMismatch")
    continuous = bool(eligible and not errors.intersection(structural))
    accepted = continuous and not errors
    return dict(session=session, gameLog=game, preAttachWarnings=prelude,
                operatorAssisted="operatorAssisted" in errors,
                device=device, version=_identity(req.get("clientVersion")), build=_identity(req.get("buildId")),
                alphaModel=verified_model,
                source="archive" if raw else "replay" if replay else "desktop", mode=req.get("mode"), modeId=mode_id,
                joint=joint, start=opening.get("decision"), midMatch=not fresh and bool(entries),
                firstRound=min(ordered, default=None), lastRound=max(ordered, default=None),
                startedAt=stamp(start_t), endedAt=stamp(end_t), durationSec=duration, observedSec=observed,
                terminal=status.get("state"), outcome=end_result.get("outcome"), passedRounds=end_result.get("passedRounds"),
                settlement=settlement,
                controlled=controlled, continuous=continuous, accepted=accepted, passedSamples=int(accepted),
                actions=counts["prep"], deviceActions=sum(gestures.values()), deviceReady=len(clicks),
                tacticPicks=tactic_picks, tacticHandoffs=counts["tactic handoff"],
                tacticTimes=(_tactic_times(rows) if eligible and release >= (0,8,4) and not errors.intersection(
                    {"tacticChain","tacticCounts","workerMismatch","deviceLogUnreadable","deviceInputMalformed"})
                    else []),
                supplyPicks=supply_picks, supplyHandoffs=counts["supply handoff"],
                verifiedMoves=sum(verified_moves.values()) if strict_moves and eligible else None,
                readyReceipts=sum(r["readyReceipt"] for r in rounds),
                protected=protected, earlyLayout=early, shortLayouts=short, handGuardReady=hand_ready,
                candidateChanges=changes, openingMoves=openings,
                cutoffs=counts["prep cutoff"], recoveries=counts["prep recovery"], stops=counts["stop"],
                minimumMarginSec=min(margins, default=None), timedRounds=len(margins),
                acceptedRounds=sum(not r["flags"] for r in rounds) if eligible else 0,
                rounds=rounds, flags=sorted(errors))


def audit_sessions(directories):
    reports, names, starts = [], set(), set()
    seen_commands, seen_runs = set(), set()
    for directory in directories:
        report = audit_session(directory, seen_commands=seen_commands, seen_runs=seen_runs)
        session, at = report["session"], report["startedAt"]
        duplicate = bool((session and session in names) or (at and at in starts) or "reusedRun" in report["flags"])
        report["duplicate"] = duplicate
        if duplicate:
            report["flags"].append("duplicateSample")
            report.update(accepted=False, passedSamples=0)
        if session:
            names.add(session)
        if at:
            starts.add(at)
        reports.append(report)
    unique = [r for r in reports if not r["duplicate"]]
    return dict(inputs=len(reports), unique=len(unique), controlled=sum(r["controlled"] for r in unique),
                passedSamples=sum(r["accepted"] for r in unique), sessions=reports)


def _valid_ready_input(name, detail, device):
    """Verify Maa's executed input in the bundled 1280 × 720 coordinate space."""
    if (device not in ("pc", "adb") or name not in ("Battle.ClickReady", "Battle.ConfirmReady")
            or not isinstance(detail, dict) or detail.get("name") != name
            or detail.get("success") is not True or not positive(detail.get("action_id"))):
        return False
    action, payload = detail.get("action"), obj(detail.get("detail"))
    if name == "Battle.ClickReady" and device == "pc":
        if type(payload.get("duration")) is not int or payload["duration"] != 100:
            return False
        if action == "LongPressKey":
            keys = payload.get("keycode")
            return (isinstance(keys, list) and len(keys) == 1 and type(keys[0]) is int
                    and keys[0] == 67 and "point" not in payload)
        if action != "LongPress":
            return False
    elif action != "Click":
        return False
    # ClickReady targets ReadyOnce. Its own recognition box can be [0,0,1,1].
    # Only the actual input point identifies the pressed control.
    point = payload.get("point")
    if ("keycode" in payload or not isinstance(point, list) or len(point) != 2
            or any(type(v) is not int for v in point)
            or any(type(payload.get(k, v)) is not int or payload.get(k, v) != v
                   for k, v in (("contact", 0), ("pressure", 1)))):
        return False
    x, y = point
    if name == "Battle.ConfirmReady":
        return 889 <= x < 1050 and 441 <= y < 526  # Battle.ReadyPrompt, confirmation text
    if device == "pc":
        return point == [1197, 102]  # resource_pc/pipeline/BATTLE.json
    return 1115 <= x < 1263 and 93 <= y < 137  # Prep.ReadyText


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--single", action="store_true", help="One compact JSON object for a local client record")
    parser.add_argument("sessions", type=Path, nargs="+")
    args = parser.parse_args()
    if args.single:
        if len(args.sessions) != 1:
            parser.error("Provide exactly one session directory")
        print(json.dumps(audit_session(args.sessions[0]), ensure_ascii=False, allow_nan=False))
    else:
        print(json.dumps(audit_sessions(args.sessions), indent=2, ensure_ascii=False, allow_nan=False))
