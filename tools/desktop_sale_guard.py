"""Protect the final board sale or direct withdrawal click of one joint command."""
from functools import wraps
from math import isfinite
from time import perf_counter


def _number(value):
    return type(value) in (int, float) and isfinite(value)


class _Removal:
    def __init__(self, live, session, node):
        self.live, self.session, self.node = live, session, node
        self.row, self.cmd = live.row, live.command
        self.uid, self.game, self.rnd = self.cmd["uid"], live.state.game, live.state.round
        self.origin = live.track._loc_by_uid(self.uid)
        if not self.origin or self.origin["area"] != "board" or self.origin["piece"].uid != self.uid:
            raise RuntimeError("未核实场上操作来源")
        self.port = session.live.active
        operator = self.port.live
        if node == "Board.ClickSell":
            if (operator is not live or live._removal.rnd != self.rnd
                    or live._removal.piece is not self.origin["piece"]):
                raise RuntimeError("当前出售与场上干员不一致")
        elif (operator.track is not live.track or operator.uid != self.uid
              or operator.options["expected_round"] != self.rnd):
            raise RuntimeError("当前撤下与场上干员不一致")
        self.deadline, self.limit = live._joint_ready_bounds()
        self.began = live.clock._pending_at
        self.reserve = self.row["reserveSec"]
        boss = self.rnd in (live.gd.boss_round, live.gd.hidden_round)
        floor = live.clock.layout_reserve(0, boss=boss)
        self.after = floor
        if "replacementWindow" in self.row:
            window = self.row["replacementWindow"]
            if window["uid"] != self.uid or window["reserveSec"] != self.reserve:
                raise RuntimeError("补位预算与当前指令不一致")
            self.after = window["afterSec"]
        elif "rosterWindow" in self.row:
            window = self.row["rosterWindow"]
            self.after += window["legSec"] + window["hudSec"]
        if (not _number(self.began)
                or not _number(self.reserve) or not _number(self.after) or not floor <= self.after < self.reserve):
            raise RuntimeError("场上操作来源或时间预算异常")
        self.task = self.error = self.record = None
        self.tail = 0
        self.check()

    def check(self):
        live = self.live
        live.guard.check()
        deadline = live.prep_deadline()
        loc = live.track._loc_by_uid(self.uid)
        if (self.session.desktop_wait_owner is not live or live.tasker.screen_recognizers is not self.session
                or self.session.live.active is not self.port or self.row["reserveSec"] != self.reserve
                or live.state.game != self.game or live.state.round != self.rnd or live.state.reconnecting
                or live.row is not self.row or live.command is not self.cmd or self.cmd["uid"] != self.uid
                or not loc or loc.get("key") != self.origin["key"] or loc["piece"] is not self.origin["piece"]
                or not _number(deadline) or live.clock._pending_at != self.began):
            raise RuntimeError("场上操作的指令、来源或时限已变化")
        self.deadline = min(deadline, self.deadline)
        now = perf_counter()
        elapsed = now - self.began
        # The original reserve covered this whole leg. Do not charge the
        # already spent recognition time again or consume the next leg.
        need = max(self.reserve - elapsed, self.after + self.tail)
        if elapsed < 0 or self.deadline <= max(self.began + self.reserve, now + self.after + self.tail):
            raise RuntimeError("场上操作后余时不足，已取消点击")
        return dict(spentMs=round(elapsed * 1000), leftMs=int((self.deadline-now)*1000),
                    requiredMs=round(need*1000))

    def inspect(self, ctx, args, start, result):
        from harness.screen.native import Frame
        from harness.screen.read import screen_integer
        if self.task is not None or args.node_name != self.node:
            raise RuntimeError("场上操作识别顺序异常")
        frame = Frame(ctx, args.image)
        rnd = screen_integer(frame, "Round.Number", r"回合([0-9]+)")
        if rnd != self.rnd or (self.node == "Board.ClickSell" and result.detail["before"]["round"] != rnd):
            raise RuntimeError("场上操作回合无法核实")
        text = frame.text("Screen.PrepSeconds", min_score=.95)
        self.seconds = int(text) if text.isascii() and text.isdecimal() and len(text) <= 3 else None
        if self.seconds is None:
            if not self.live.guard.pc:
                raise RuntimeError("场上操作无法读取倒计时")
        elif not 0 < self.seconds <= self.limit:
            raise RuntimeError("场上操作倒计时异常")
        else:
            self.deadline = min(self.deadline, start + self.seconds)
        node = ctx.get_node_data(self.node)
        action = node["action"]
        if action["type"] not in ("Click", "LongPress") or node["pre_delay"] != 0 or node["repeat"] != 1:
            raise RuntimeError("场上操作的点击方式异常")
        self.tail = (node["post_delay"] + action["param"].get("duration", 0)) / 1000
        self.task = ctx.get_task_job().job_id
        self.check()

    def cancel(self, ctx, exc):
        self.error = exc
        # Do not join a running callback. The worker drains the stop job.
        try:
            self.session.desktop_pending_stop = ctx.tasker.post_stop()
        except Exception:
            self.error = RuntimeError("场上操作未能确认停止，请立即核对游戏")

    def starting(self, ctx, details):
        if self.error or details.get("name") != self.node:
            return
        try:
            if (not self.task or details.get("task_id") != self.task or self.record is not None
                    or type(details.get("action_id")) is not int or details["action_id"] <= 0):
                raise RuntimeError("场上操作与识别任务不一致")
            self.record = dict(node=self.node, round=self.rnd, hudSec=self.seconds,
                               localOnly=self.seconds is None, actionId=details["action_id"],
                               afterSec=self.after, **self.check())
        except Exception as exc:
            self.cancel(ctx, exc)


def _install(module, entry, node, key, command):
    run = module.run_task
    if getattr(run, "_desktop_sale_guard", False) is True:
        return

    @wraps(run)
    def checked(tasker, name, override=None):
        session = getattr(tasker, "screen_recognizers", None)
        live = getattr(session, "desktop_wait_owner", None)
        # Layout batches use nested tasks. Only direct commands on the
        # owning device tasker have their own per-decision budget.
        if name == entry and live is None and getattr(session, "desktop_dispatch_required", False) is True:
            raise RuntimeError("场上操作缺少当前会话")
        if (name != entry or live is None or tasker is not live.tasker
                or live.command.get("name") not in (command, "g." + command)
                or command == "move" and live.command.get("to", {}).get("area") != "hand"):
            return run(tasker, name, override)
        from maa.context import ContextEventSink
        gate = _Removal(live, session, node)
        recognition = session._recognizers[key].active
        previous = vars(recognition).get("analyze")
        original = recognition.analyze

        def analyze(ctx, args):
            if gate.error:
                return None
            start = perf_counter()
            result = original(ctx, args)
            if result is not None:
                try:
                    gate.inspect(ctx, args, start, result)
                except Exception as exc:
                    gate.cancel(ctx, exc)
                    return None
            return result

        class Listener(ContextEventSink):
            def on_raw_notification(self, context, msg, details):
                if msg == "Node.Action.Starting":
                    gate.starting(context, details)

        listener = Listener()
        handle = tasker.add_context_sink(listener)
        if handle is None:
            raise RuntimeError("场上操作无法绑定最终核验")
        try:
            recognition.analyze = analyze
            job = run(tasker, name, override)
        finally:
            if previous is None:
                vars(recognition).pop("analyze", None)
            else:
                recognition.analyze = previous
            tasker.remove_context_sink(handle)
        if gate.error:
            raise RuntimeError(str(gate.error)) from gate.error
        if job.finished(node):
            if (not gate.record or live.row is not gate.row or live.state.game != gate.game
                    or live.state.round != gate.rnd or job.nodes[-1].action.action_id != gate.record["actionId"]):
                raise RuntimeError("场上操作缺少最终核验")
            gate.row["removalClock"] = gate.record
            if gate.deadline < live.prep_deadline():
                live.start_prep_timer(gate.rnd, gate.began, gate.deadline - gate.began)
        return job

    checked._desktop_sale_guard = True
    module.run_task = checked


def install():
    from harness.screen import sell, withdraw
    _install(sell, "Board.Sell", "Board.ClickSell", "ArkSell", "sell")
    _install(withdraw, "Withdraw.Board", "Withdraw.Click", "ArkWithdraw", "move")
