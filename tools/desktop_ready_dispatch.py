"""Last checks of the two native multiplayer Ready inputs on the issuing task."""
from contextlib import contextmanager
from math import isfinite
import time
from desktop_ready import CLICK_TIMEOUT_MS, PROMPT_MAX_SEC

ONCE = "Battle.ReadyOnce"
CLICK = "Battle.ClickReady"
CONFIRM = "Battle.ConfirmReady"
_STEPS = (ONCE, CLICK, CONFIRM)
_RECO = "Node.Recognition.Succeeded"
_ACTION = "Node.Action.Starting"


def _id(value):
    return type(value) is int and value > 0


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
    """Only the PC WindowInput instance of this Ready task is decorated."""
    if controller is None:
        yield
        return
    if controller.held:
        raise RuntimeError("PC 仍有未释放的触点，未提交就绪")
    denied = set()
    saved = vars(controller).copy()

    def wrap(kind, down, original):
        def checked(*args):
            contact = kind, args[0]
            if down and dispatch.relay is not None:
                try:
                    dispatch.before_press(kind, args)
                except Exception as exc:
                    dispatch.error = dispatch.error or exc
                    # The SDK can deliver Up even when Down was refused.
                    if dispatch.presses < len(dispatch.records):
                        denied.add(contact)
                    return False
            elif not down and contact in denied:
                denied.remove(contact)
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
