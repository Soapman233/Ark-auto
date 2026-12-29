"""Validate the interval from a joint tactic recognition to its actual dispatch."""
from datetime import datetime
import json
from math import isfinite
import re
from desktop_ready_dispatch import Dispatch, _id
from desktop_tactic_clock import FLOORS, STEPS


def _unambiguous(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("Repeated tactic evidence field")
    return row


class TacticReceipts:
    """Bind the two actual clicks to same-process Maa recognition, start and completion."""

    def __init__(self, zone, *, reject_failed_task=False, window=None, strict=False, ordered=False):
        self.zone = zone
        self.rows = {}
        self.failed = False
        self.ordered = ordered
        self.strict = strict or ordered
        self.reject_failed_task = reject_failed_task or self.strict
        self.successful_actions = set()
        self.successful_tasks = set()
        self.window = window
        self.failed_tasks = set()
        self.failed_actions = set()
        self.terminals = {}
        self.task_ends = {}
        self.other_tasks = set()
        self.other_actions = set()
        self._line = 0

    def _terminal(self, line, path):
        """Optional Maa notifications may veto a success, never create one."""
        end = b"task end: [cb_detail=" in line
        task_failed = b"[msg=Tasker.Task.Failed]" in line
        action_failed = b"[msg=Node.Action.Failed]" in line
        task = end or task_failed or b"[msg=Tasker.Task.Succeeded]" in line
        if not (task or action_failed or b"[msg=Node.Action.Succeeded]" in line):
            return
        stamp = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=self.zone).timestamp()
        if self.window and not self.window[0] <= stamp <= self.window[1]:
            return
        raw = line.rstrip().split(b"[cb_detail=" if end else b"[details=", 1)[1]
        if not raw.endswith(b"]"):
            raise ValueError("Incomplete tactic terminal")
        node = json.loads(raw[:-1], object_pairs_hook=_unambiguous if self.strict else None)
        if (task and node.get("entry") != "Desktop.TacticSubmit"
                or not task and node.get("name") not in STEPS[1:]):
            # One process has one native ID space. An unrelated node is
            # harmless unless it claims this task's or this click's own ID.
            if self.ordered:
                key = node.get("task_id" if task else "action_id")
                if _id(key):
                    (self.other_tasks if task else self.other_actions).add(key)
            return
        owner = node["task_id"]
        if not _id(owner):
            raise ValueError("Bad tactic task identity")
        # Rotated segments may be read newest first. A later success must
        # never overwrite an explicit failure belonging to the same task.
        failed = node.get("reason") == "failed"
        if task:
            if task_failed or failed or node.get("status") == 4000:
                self.failed_tasks.add(owner)
            elif self.strict:
                self.successful_tasks.add(owner)
        else:
            aid = node["action_id"]
            if not _id(aid):
                raise ValueError("Bad tactic callback identity")
            if action_failed or failed or (node.get("action_details") or {}).get("success") is False:
                self.failed_actions.add((owner, aid, node["name"]))
            elif self.strict:
                self.successful_actions.add((owner, aid, node["name"]))
        if self.ordered:
            # A standalone task may report both the engine's task end and
            # Tasker.Task.Succeeded, usually in the same millisecond. A
            # nested context.run_task may report neither.
            if task:
                key = ("end" if end else "success"), owner
                if type(node.get("status")) is not int or node["status"] != 3000:
                    raise ValueError("Bad tactic task status")
            else:
                key = "action", aid
                if node["action_details"]["success"] is not True:
                    raise ValueError("Bad tactic action status")
            if key in self.terminals or node.get("reason") != "completed":
                raise ValueError("Duplicate or unsuccessful tactic terminal")
            self.terminals[key] = (stamp, path, self._line, node)

    def observe(self, line, path):
        # Caller has already checked the PID. Keep file-local order even when
        # multiple notifications share a millisecond, including rotated logs.
        if self.failed:
            return
        self._line += 1
        try:
            if self.reject_failed_task:
                self._terminal(line, path)
            if not (b'Desktop.TacticPick' in line or b'Desktop.TacticConfirm' in line):
                return
            if b"[msg=Node.Recognition.Succeeded]" in line:
                phase = "recognition"
            elif b"[msg=Node.Action.Starting]" in line:
                phase = "start"
            elif b"PipelineTask node done [result=" in line:
                phase = "done"
            elif b"::run_action]" in line and b"[result=" in line:
                phase = "click"
            else:
                return
            owner = None
            if phase == "done":
                raw, suffix = line.split(b"[result=", 1)[1].rsplit(b"] [task_id_=", 1)
                suffix = suffix.rstrip()
                if not re.fullmatch(rb"[1-9][0-9]*\]", suffix):
                    raise ValueError("Missing task owner")
                owner = int(suffix[:-1])
            else:
                prefix, raw = line.rstrip().split(b"[result=" if phase == "click" else b"[details=", 1)
                if not raw.endswith(b"]"):
                    raise ValueError("Incomplete tactic record")
                raw = raw[:-1]
            node = json.loads(raw, object_pairs_hook=_unambiguous if self.strict else None)
            if node["name"] not in STEPS[1:]:
                return
            if phase == "click" and (re.findall(rb"\[data\.repeat=([^\]]*)\]", prefix) != [b"1"]
                                     or re.findall(rb"\[i=([^\]]*)\]", prefix) not in ([], [b"0"])):
                raise ValueError("Repeated tactic")
            key = phase, node["reco_id" if phase == "recognition" else "action_id"]
            if not _id(key[1]) or key in self.rows:
                raise ValueError("Bad tactic identity")
            at = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=self.zone).timestamp()
            self.rows[key] = (at, path, self._line, node, owner)
        except (IndexError, KeyError, TypeError, ValueError, OverflowError, AttributeError, OSError):
            # Extra non-tactic terminal lines are inspected solely for ID
            # conflicts. They do not become required tactic evidence.
            if not self.ordered or b"Desktop.Tactic" in line:
                self.failed = True

    @staticmethod
    def _matching_success(node, start, action):
        def agrees(a, b, fields):
            return all(k not in a or k in b and json.dumps(a[k], sort_keys=True) == json.dumps(b[k], sort_keys=True)
                       for k in fields)
        detail = node["action_details"]
        return (_id(node.get("reco_id")) and node["reco_id"] == start["reco_id"]
                and agrees(node, start, ("parent", "context_id", "parent_task_id", "task_parent"))
                and agrees(detail, start, ("task_id", "reco_id", "action_id", "name"))
                and agrees(detail, action, ("action", "box", "detail")))

    def valid(self, events):
        """The audit has already projected Starting task and recognition IDs onto run_action."""
        if self.failed:
            return False
        try:
            clicks = sorted(((at, e) for at, e in events if e["name"] in STEPS[1:]),
                            key=lambda pair: (pair[0], pair[1]["action_id"]))
            if len(clicks) % 2 or len(self.rows) != 4 * len(clicks):
                return False
            if self.strict:
                # A success for a different action cannot replace a missing click.
                # A conflicting step name cannot hide a failed input of this task.
                linked = {(e["task_id"],e["action_id"],e["name"]) for _,e in clicks}
                owners = {owner for owner,_,_ in linked}
                if (len(owners)*2 != len(clicks) or self.failed_tasks or self.failed_actions
                        or not self.successful_tasks <= owners
                        or not self.successful_actions <= linked
                        or self.other_tasks & owners or any(aid in self.other_actions for _,aid,_ in linked)):
                    return False
            remaining = self.rows.copy()
            last, order, node_ids = None, {}, set()
            for i, (at, event) in enumerate(clicks):
                aid, rid, task = event["action_id"], event["reco_id"], event["task_id"]
                name = STEPS[1 + i % 2]
                if event["name"] != name or not all(map(_id, (aid, rid, task))):
                    return False
                if task in self.failed_tasks or (task, aid, name) in self.failed_actions:
                    return False
                if i % 2 and task != clicks[i-1][1]["task_id"]:
                    return False
                parts = []
                phases = ["recognition", "start", "click", "action", "done"]
                if name == STEPS[2]:
                    phases.extend(("end", "success"))
                for phase in phases:
                    if phase in ("action", "end", "success"):
                        terminal = self.terminals.get((phase, aid if phase == "action" else task))
                        if terminal is None:
                            continue
                        stamp, path, number, row = terminal
                        if last is None or stamp < last or number <= order.get(path, -1):
                            return False
                        last, order[path] = stamp, number
                        if phase == "action":
                            if not self._matching_success(row, parts[1], parts[2]):
                                return False
                        else:
                            self.task_ends[task] = stamp
                        continue
                    stamp, path, number, row, owner = remaining.pop((phase, rid if phase == "recognition" else aid))
                    if (last is not None and stamp < last or number <= order.get(path, -1)
                            or row["name"] != name or phase == "click" and stamp != at):
                        return False
                    last, order[path] = stamp, number
                    for key, value in (("action_id", aid), ("reco_id", rid), ("task_id", task)):
                        if key in row and (not _id(row[key]) or row[key] != value):
                            return False
                    parts.append(row)
                reco, start, action, done = parts
                parent = start["parent"]
                nid = done["node_id"]
                if (owner != task or done["completed"] is not True or not _id(nid) or nid in node_ids
                        or parent["kind"] != "node" or not _id(parent["id"]) or parent["id"] != nid
                        or done["reco_id"] != rid or start["reco_id"] != rid or start["task_id"] != task
                        or reco["task_id"] != task or action["action"] != "Click" or action["success"] is not True
                        or reco.get("parent_task_id", 0) != start.get("parent_task_id", 0)
                        or reco.get("context_id") != start.get("context_id")):
                    return False
                node_ids.add(nid)
                if "reco_details" in reco:
                    detail = reco["reco_details"]
                    if (detail["name"] != name or not _id(detail["reco_id"]) or detail["reco_id"] != rid
                            or detail["box"] != action["box"]):
                        return False
            return not remaining
        except (IndexError, KeyError, TypeError, ValueError, AttributeError):
            return False


def valid_inputs(proof, events=None):
    """Require two ordered, budgeted clicks originating from the same native task."""
    rows = proof.get("inputChecks")
    checks = proof.get("checks")
    if (not isinstance(rows, list) or len(rows) != 2 or not isinstance(checks, list)
            or len(checks) != 3 or events is not None and len(events) != 2):
        return False
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not all(_id(row.get(k)) for k in
                ("taskId", "actionId", "recognitionId", "remainingMs")):
            return False
        wait, left = row.get("waitMs"), row["remainingMs"]
        if (type(wait) is not int or wait < 0 or not FLOORS[i] < left <= checks[i]["leftMs"]
                or abs(checks[i]["leftMs"] - left - wait) > 1):
            return False
        if i == 1:
            if checks[i]["checkedMs"] + wait > checks[i+1]["observedMs"] + 1:
                return False
        elif (row["taskId"] != rows[0]["taskId"] or row["actionId"] <= rows[0]["actionId"]
              or row["recognitionId"] <= rows[0]["recognitionId"]):
            return False
        if events is not None:
            event = events[i-1]
            if any(not _id(event.get(native)) or event[native] != row[key] for native, key in
                   (("action_id", "actionId"), ("reco_id", "recognitionId"), ("task_id", "taskId"))):
                return False
    return True


class TacticDispatch(Dispatch):
    steps = STEPS[1:]

    def __init__(self, check, clock, nested):
        super().__init__(check, clock, nested)
        self.relay = ()  # Reject even the first PC press if no action event arrived.
        e = check.expected
        self.origin, self.slot, self.card = e["origin"], e["slot"], e["id"]
        self.attempt = e["game"], e["round"]
        self.command = check.live.row["commandId"]
        self.window = check.window
        self.window.verify_anchor()
        self.prep_timer = getattr(check.live, "_prep_timer", None)
        self.prep_end = getattr(check.live.state, "_deadline", None)
        self.intent = getattr(check.live.state, "pending_action", None)
        self.pc = getattr(check.live.guard, "pc", False) is True
        self.deadline = check.window.deadline
        self.last = check.window.checked_at

    def on_event(self, context, phase, details):
        # An explicit failure of our own pick invalidates the confirmation,
        # even if another frame still contains the same confirmation box.
        if self.error is None and self.task is not None and details.get("task_id") == self.task:
            failed = (phase in ("Tasker.Task.Failed", "Tasker.Task.Succeeded")
                      and details.get("entry") == "Desktop.TacticSubmit"
                      and (phase == "Tasker.Task.Failed" or details.get("reason") == "failed"
                           or details.get("status") == 4000))
            if phase in ("Node.Action.Failed", "Node.Action.Succeeded"):
                action = details.get("action_details")
                if (phase == "Node.Action.Failed" or details.get("reason") == "failed"
                        or isinstance(action, dict) and action.get("success") is False):
                    # A conflicting name cannot make this task's own action
                    # ID safe to ignore.
                    failed = any(details.get("action_id") == row["actionId"] for row in self.records)
            if failed:
                self.check.rejected = RuntimeError("战术原生任务或点击已失败，禁止继续确认")
                # If a recognition is already armed, let Dispatch invoke its
                # normal override / non-blocking stop at the next callback.
                if not self.pending:
                    self.error = self.check.rejected
        super().on_event(context, phase, details)

    def arm(self, name, source, box):
        index = len(self.records)
        win = self.check.window
        win.verify_anchor()
        if (self.error or self.check.rejected or self.pending or win is not self.window or not _id(source)
                or index >= 2 or name != self.steps[index] or self.pc and self.presses != index
                or self.source is not None and source != self.source or len(win.checks) != index + 2
                or win.deadline > self.deadline or win.checked_at < self.last):
            raise RuntimeError("战术点击任务、时限或次序不符")
        self.source, self.box = source, tuple(box)
        self.deadline = win.deadline
        self.pending = name, win.checked_at

    def _budget(self, name, armed):
        from desktop_draft import _origin
        live = self.check.live
        live.guard.check()
        win = self.check.window
        win.verify_anchor()
        if (self.check.rejected or not live.a.multi or live.state.reconnecting
                or _origin(live) != self.origin or live._tactic_attempt != self.attempt
                or live.facts.get("screen") != "tacticSelection"
                or live.row.get("commandId") != self.command or not self.command
                or live.command != {"name":"card", "slot":self.slot}
                or live.offer.get("id") != self.card or live.offer.get("soldOut") is not False
                or win is not self.window or win.checked_at != armed or win.deadline != self.deadline):
            raise RuntimeError("战术选项或对局已变化，停止点击")
        # Live starts the target round's preparation clock *before* decision
        # and checkpoint writes. state.round still denotes the prior round
        # until io_draft_submit commits. Neither clock grants extra time.
        state = live.state
        end = getattr(state, "_deadline", None)
        if (not isinstance(self.prep_timer, tuple) or len(self.prep_timer) != 2
                or self.prep_timer[0] != self.attempt or getattr(live, "_prep_timer", None) != self.prep_timer
                or getattr(state, "clock_round", None) != self.attempt[1]
                or not all(type(x) in (int, float) and isfinite(x) for x in (self.prep_timer[1], self.prep_end, end))
                or end > self.prep_end or not isinstance(self.intent, dict)
                or getattr(state, "pending_action", None) is not self.intent
                or self.intent.get("action") != "tactic" or self.intent.get("round") != state.round):
            raise RuntimeError("战术整备起点、回合或待提交操作已变化，停止点击")
        now = self.clock()
        if not isfinite(now) or not isfinite(self.deadline) or now < max(armed, self.last, self.prep_timer[1]):
            raise RuntimeError("战术点击时钟异常")
        if end - now <= 3:
            raise RuntimeError("战术整备余时不足，停止点击")
        self.prep_end = end
        self.last = now
        left = int((self.deadline - now) * 1000)
        if left <= FLOORS[STEPS.index(name)]:
            raise RuntimeError("战术选择余时不足，停止点击")
        return now, dict(remainingMs=left, waitMs=round((now-armed)*1000))

    def before_press(self, kind, args):
        if self.error or self.presses+1 != len(self.records) or kind != "touch":
            raise RuntimeError("拒绝重复或未知的战术输入")
        a, b, w, h = self.box
        contact, x, y, _ = args
        if contact != 0 or not (a <= x < a+w and b <= y < b+h):
            raise RuntimeError("战术输入与已选目标不符")
        _, budget = self._budget(*self.relay)
        self.records[-1].update(budget)
        self.presses += 1

    def finish(self, job, receipt):
        actual = [(n.name, n.action.action_id, n.recognition.reco_id)
                  for n in job.nodes if n.completed and n.name in self.steps]
        receipt["inputChecks"] = self.records
        if (self.error or self.check.rejected or self.pending or not valid_inputs(receipt)
                or actual != [(key, r["actionId"], r["recognitionId"]) for key,r in zip(self.steps,self.records)]):
            raise RuntimeError("战术提交缺少同任务的限时点击回执")
