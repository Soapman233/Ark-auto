"""Last checks of the two native multiplayer Ready inputs on the issuing task."""
from contextlib import contextmanager
from datetime import datetime
import json
from math import isfinite
import time
from desktop_ready import CLICK_TIMEOUT_MS, PROMPT_MAX_SEC, TERMINAL

ONCE = "Battle.ReadyOnce"
CLICK = "Battle.ClickReady"
CONFIRM = "Battle.ConfirmReady"
_STEPS = (ONCE, CLICK, CONFIRM)
_RECO = "Node.Recognition.Succeeded"
_ACTION = "Node.Action.Starting"


def _id(value):
    return type(value) is int and value > 0


class ReadyTerminals:
    """Optional native failure evidence, scoped to the current Ready tasks.

    A nested task need not emit its own Tasker notification. Neither success
    channel replaces the mandatory ReadySubmitted node or the input proofs.
    """

    def __init__(self, zone, window, *, strict_echo=False):
        self.zone, self.window = zone, window
        self.failures, self.ambiguous = set(), set()
        self.tasks, self.done = {}, {}
        self.strict_echo = strict_echo
        self.inputs, self.echoes = {}, {}
        self.invalid = False
        self.index = 0

    def observe(self, line, path):
        # The caller has already bound the worker PID. Ignore unrelated
        # recognition misses, which are normal while waiting for combat.
        if b"Battle." not in line:
            return
        end = b"task end: [cb_detail=" in line
        failed = b"[msg=Tasker.Task.Failed]" in line
        task = end or failed or b"[msg=Tasker.Task.Succeeded]" in line
        done = b"PipelineTask node done [result=" in line
        action = b"::run_action]" in line and b"[result=" in line
        if task:
            if b"Battle.ReadyBattle" not in line:
                return
        elif not (done or action or b"[msg=Node.Action." in line):
            return
        elif not any(x in line for x in (b"Battle.ReadyOnce", b"Battle.ClickReady",
                                          b"Battle.ConfirmReady", b"Battle.ReadySubmitted")):
            return
        duplicate = False

        def unique(pairs):
            nonlocal duplicate
            row = dict(pairs)
            duplicate |= len(row) != len(pairs)
            return row

        try:
            when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=self.zone).timestamp()
            if self.window and not self.window[0] <= when <= self.window[1]:
                return
            self.index += 1
            sequence = when, path, self.index
            sep = b"[cb_detail=" if end else b"[result=" if action or done else b"[details="
            payload = line.split(sep, 1)[1].rstrip()
            if done:
                payload = payload.rsplit(b" [task_id_=", 1)[0]
            if not payload.endswith(b"]"):
                raise ValueError("Incomplete Ready record")
            row = json.loads(payload[:-1], object_pairs_hook=unique)
            if duplicate:
                # A repeated owner or node name can hide the conflict itself.
                self.invalid = True
            if task:
                if row.get("entry") != "Battle.ReadyBattle":
                    return
                owner = row["task_id"]
                if not _id(owner):
                    raise ValueError("Bad Ready owner")
                key = owner, "end" if end else "success"
                if (failed or duplicate or key in self.tasks or type(row.get("status")) is not int
                        or row["status"] != 3000 or row.get("reason") != "completed"):
                    self.failures.add(owner)
                else:
                    self.tasks[key] = sequence
                return
            if self.strict_echo and b"[msg=Node.Action.Succeeded]" in line:
                detail = row.get("action_details")
                if (row.get("name") in (CLICK, CONFIRM)
                        or isinstance(detail, dict) and detail.get("name") in (CLICK, CONFIRM)):
                    aid = row.get("action_id")
                    if (not _id(aid) or aid in self.echoes or row.get("reason") != "completed"
                            or not isinstance(detail, dict) or detail.get("success") is not True
                            or row.get("name") not in (CLICK, CONFIRM)):
                        self.invalid = True
                    else:
                        self.echoes[aid] = sequence, row
            if row.get("name") not in (*_STEPS, TERMINAL):
                return
            aid = row["action_id"]
            if not _id(aid):
                raise ValueError("Bad Ready action")
            if (duplicate or b"[msg=Node.Action.Failed]" in line
                    or row.get("reason") == "failed"
                    or (row.get("action_details") or {}).get("success") is False):
                self.ambiguous.add(aid)
            if self.strict_echo and action and row["name"] in (CLICK, CONFIRM):
                self.inputs[aid] = sequence, row
            if done and (row["name"] == TERMINAL or self.strict_echo and row["name"] in (CLICK, CONFIRM)):
                self.done[aid] = sequence
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError, OSError, RecursionError):
            self.invalid = True

    def _echo_matches(self, aid, starts):
        """An optional Maa notification must echo one input on the same task."""
        def precedes(a, b):
            # Files can be visited in either order after rotation.
            return a[0] <= b[0] and (a[1] != b[1] or a[2] < b[2])

        def encoded(value):
            return json.dumps(value, sort_keys=True, allow_nan=False)

        if aid not in self.inputs or aid not in self.done or len(starts.get(aid, ())) != 1:
            return False
        at, echo = self.echoes[aid]
        sent, result = self.inputs[aid]
        start = starts[aid][0][1]
        try:
            return (precedes(sent, at) and precedes(at, self.done[aid])
                    and encoded(echo["action_details"]) == encoded(result)
                    and all(encoded(echo[k]) == encoded(start[k])
                            for k in ("name", "action_id", "task_id", "reco_id", "parent"))
                    # Some archived starts omit the native task ancestry.
                    # When recorded, the echo must preserve it, including null.
                    and all(k not in start or encoded(echo[k]) == encoded(start[k])
                            for k in ("context_id", "parent_task_id", "task_parent")))
        except (KeyError, ValueError, RecursionError):
            return False

    def finish(self, ready, errors):
        # Rotation may deliver the task end first. Resolve only after joining
        # the task IDs from the mandatory starts and completed native nodes.
        starts = ready[2]
        for aid in self.echoes:
            if not self._echo_matches(aid, starts):
                self.ambiguous.add(aid)
                errors.add("readySequence")
        for aid, entries in starts.items():
            for _, start in entries:
                owner = start.get("task_id")
                if not _id(owner) or start.get("name") != TERMINAL:
                    continue
                prior = self.done.get(aid)
                for channel in ("end", "success"):
                    nxt = self.tasks.get((owner, channel))
                    if nxt is None:
                        continue
                    if prior is not None and (nxt[0] < prior[0] or nxt[1] == prior[1] and nxt[2] <= prior[2]):
                        self.failures.add(owner)
                    prior = nxt
        for aid, entries in list(starts.items()):
            if aid in self.ambiguous or any(_id(s.get("task_id")) and s["task_id"] in self.failures
                                             for _, s in entries):
                del starts[aid]
                errors.add("readySequence")
        if self.invalid:
            errors.add("readySequence")


class Dispatch:
    """One synchronous task, one armed recognition per step, never a retry."""

    steps = _STEPS

    def __init__(self, check, clock, nested):
        self.check, self.clock, self.nested = check, clock, nested
        self.source = self.task = self.pending = self.matched = None
        self.previous = self.first_at = self.clicked_at = None
        self.error = None
        self.stop_job = None
        self.records = []
        self.relay = None
        self.presses = 0

    def arm(self, name, source):
        if (self.error or self.pending or not _id(source)
                or self.source is not None and self.source != source
                or name != (ONCE if self.first_at is None else CLICK if not self.records else CONFIRM)
                or len(self.records) >= 2):
            raise RuntimeError("多人就绪核验次序或任务异常，停止提交")
        self.source = source
        self.pending = name, self.clock()

    def _validate(self, phase, d):
        name = d["name"]
        task, caller, reco = d.get("task_id"), d.get("parent_task_id"), d.get("reco_id")
        if (not self.pending or name != self.pending[0] or not _id(task) or not _id(reco)
                or (self.task is not None and task != self.task)
                or (self.nested and (not _id(caller) or caller != self.source or task == caller))
                or (not self.nested and (task != self.source or caller not in (None, 0)))):
            raise RuntimeError("就绪识别与原生任务不对应")
        self.task = task
        if phase == _RECO:
            if self.matched is not None:
                raise RuntimeError("重复识别本次就绪操作")
            self.matched = reco
        else:
            aid = d.get("action_id")
            if (self.matched != reco or not _id(aid)
                    or self.previous is not None and (aid <= self.previous[0] or reco <= self.previous[1])):
                raise RuntimeError("就绪输入与识别记录不对应")
        now, budget = self._budget(*self.pending)
        if phase == _ACTION:
            self.previous = aid, reco
            if name != ONCE:
                self.relay = self.pending
            self.pending = self.matched = None
            if name == ONCE:
                self.first_at = now
            else:
                if name == CLICK:
                    self.clicked_at = now
                self.records.append(dict(taskId=task, actionId=aid, recognitionId=reco, **budget))

    def _budget(self, name, armed):
        # A focus check and a clock re-read can themselves cost time.
        end = self.check()
        now = self.clock()
        if (type(end) not in (int, float) or not isfinite(end) or now < armed
                or int((end-now)*1000) <= 3000):
            raise RuntimeError("就绪即将超时，已取消当前输入")
        if name == CLICK and not 0 <= round((now-self.first_at)*1000) < CLICK_TIMEOUT_MS:
            raise RuntimeError("第二次就绪识别已超时，取消点击")
        if name == CONFIRM and not 0 <= now-self.clicked_at <= PROMPT_MAX_SEC:
            raise RuntimeError("就绪确认框已过期，取消点击")
        return now, dict(remainingMs=int((end-now)*1000), waitMs=round((now-armed)*1000))

    def before_press(self, kind, args):
        if self.error or self.presses+1 != len(self.records):
            raise RuntimeError("拒绝重复就绪输入")
        name, armed = self.relay
        if kind == "key":
            ok = name == CLICK and args == (67,)
        else:
            contact, x, y, _ = args
            ok = contact == 0 and ((x, y) == (1197, 102) if name == CLICK
                                   else 889 <= x < 1050 and 441 <= y < 526)
        if not ok:
            raise RuntimeError("PC 就绪输入与目标不一致")
        _, budget = self._budget(name, armed)
        self.records[-1].update(budget)
        self.presses += 1

    def on_event(self, context, phase, details):
        if phase not in (_RECO, _ACTION) or details.get("name") not in self.steps:
            return
        if self.error is not None:
            return
        try:
            self._validate(phase, details)
        except Exception as exc:
            # Exceptions in a Maa notification never cross the ctypes boundary.
            # The action is still replaceable at Recognition.Succeeded. Once
            # Action.Starting fires it has already been copied by the executor.
            self.error = exc
            if phase == _RECO:
                try:
                    if context.override_pipeline({details["name"]:dict(action="DoNothing", next=[],
                                                                       pre_delay=0, post_delay=0)}):
                        return
                except Exception:
                    pass
            try:
                self.stop_job = context.tasker.post_stop()  # Never wait on the running callback.
            except Exception as stop:
                self.error = RuntimeError(f"原生就绪任务无法确认停止，请立即检查游戏。{stop}")

    def finish(self, job, receipt):
        actual = [(n.name, n.action.action_id, n.recognition.reco_id)
                  for n in job.nodes if n.completed and n.name in (CLICK, CONFIRM)]
        names = [CLICK, CONFIRM] if receipt["confirmedPrompt"] else [CLICK]
        if (self.error or self.pending or len(self.records) != len(names)
                or actual != [(key, r["actionId"], r["recognitionId"]) for key,r in zip(names,self.records)]):
            raise RuntimeError("就绪原生输入未通过最终核验")
        receipt["inputChecks"] = self.records


@contextmanager
def window_checks(controller, dispatch):
    """Check the current PC task without swallowing releases for forwarded presses."""
    if controller is None:
        yield
        return
    if controller.held:
        raise RuntimeError("PC 仍有未释放的触点，未继续操作")
    forwarded = set()
    saved = vars(controller).copy()

    def wrap(kind, down, original):
        def checked(*args):
            contact = kind, args[0]
            if down and dispatch.relay is not None:
                try:
                    dispatch.before_press(kind, args)
                except Exception as exc:
                    dispatch.error = dispatch.error or exc
                    return False
            # An SDK Up can arrive even when Down was refused before any
            # dispatch record existed. A rejected duplicate Down must not
            # prevent the release of an earlier forwarded press.
            if down:
                forwarded.add(contact)
            elif contact in forwarded:
                forwarded.remove(contact)
            elif dispatch.relay is not None:
                return False
            # A forwarded press must be released even if focus or time was lost.
            return original(*args)
        return checked

    names = ("key_down", "touch_down", "key_up", "touch_up")
    try:
        for name in names:
            kind, edge = name.split("_")
            setattr(controller, name, wrap(kind, edge == "down", getattr(controller, name)))
        yield
    finally:
        for name in names:
            if name in saved:
                setattr(controller, name, saved[name])
            else:
                vars(controller).pop(name, None)


@contextmanager
def watch(port, check, clock, *, factory=Dispatch):
    """Install only during the guarded call. Test ports may lack notifications."""
    session = getattr(port, "screen_recognizers", None)
    nested = getattr(port, "context", None) is not None
    host = getattr(port.context, "tasker", None) if nested else port
    if not callable(getattr(type(host), "add_context_sink", None)):
        if getattr(session, "desktop_dispatch_required", False):
            raise RuntimeError("缺少原生就绪核验接口")
        yield None
        return
    from maa.context import ContextEventSink
    dispatch = factory(check, clock, nested)

    class Listener(ContextEventSink):
        def on_raw_notification(self, context, msg, details):
            dispatch.on_event(context, msg, details)

    listener = Listener()
    key = host.add_context_sink(listener)
    if key is None:
        raise RuntimeError("无法绑定就绪核验")
    try:
        controller = getattr(session, "desktop_pc_controller", None)
        with window_checks(controller, dispatch):
            yield dispatch
        if controller is not None and dispatch.presses != len(dispatch.records):
            raise RuntimeError("没有收到 PC 就绪按下记录")
    finally:
        host.remove_context_sink(key)
        if dispatch.stop_job is not None:
            session.desktop_pending_stop = dispatch.stop_job
        if dispatch.error is not None:
            raise RuntimeError(str(dispatch.error)) from dispatch.error


def drain(session):
    """Only the outer worker thread may join a stopped nested Maa task."""
    job = getattr(session, "desktop_pending_stop", None)
    if job is None:
        return
    until = time.monotonic() + 2
    while not job.done and time.monotonic() < until:
        time.sleep(.01)
    if not job.done or not job.wait().succeeded:
        raise RuntimeError("就绪任务停止未完成，请检查游戏窗口")
    session.desktop_pending_stop = None
