"""Validate the interval from a joint tactic recognition to its actual dispatch."""
from math import isfinite
from desktop_ready_dispatch import Dispatch, _id
from desktop_tactic_clock import FLOORS, STEPS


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
        self.deadline = check.window.deadline
        self.last = check.window.checked_at

    def arm(self, name, source, box):
        index = len(self.records)
        win = self.check.window
        if (self.error or self.pending or not _id(source) or index >= 2 or name != self.steps[index]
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
        if (self.check.rejected or not live.a.multi or live.state.reconnecting
                or _origin(live) != self.origin or live._tactic_attempt != self.attempt
                or live.facts.get("screen") != "tacticSelection"
                or live.row.get("commandId") != self.command or not self.command
                or live.command != {"name":"card", "slot":self.slot}
                or live.offer.get("id") != self.card or live.offer.get("soldOut") is not False
                or win.checked_at != armed or win.deadline != self.deadline):
            raise RuntimeError("战术选项或对局已变化，停止点击")
        now = self.clock()
        if not isfinite(now) or not isfinite(self.deadline) or now < max(armed, self.last):
            raise RuntimeError("战术点击时钟异常")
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
        if (self.error or self.pending or not valid_inputs(receipt)
                or actual != [(key, r["actionId"], r["recognitionId"]) for key,r in zip(self.steps,self.records)]):
            raise RuntimeError("战术提交缺少同任务的限时点击回执")
