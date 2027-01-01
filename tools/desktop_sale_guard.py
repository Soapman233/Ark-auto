"""Bind joint board removals and hand sales to the current operator and turn."""
from contextlib import contextmanager
from copy import deepcopy
from functools import wraps
import json
from math import isfinite
from threading import Lock
from time import perf_counter
import desktop_sale_evidence as evidence


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _positive(value):
    return type(value) is int and value > 0


_sale_lock = Lock()


def _origin(loc):
    if not isinstance(loc, dict):
        return None
    piece, area = loc.get("piece"), loc.get("area")
    name = getattr(piece, "id", None)
    if (getattr(piece, "kind", None) != "chess" or not isinstance(name, str) or not name
            or not _positive(getattr(piece, "uid", None))):
        return None
    if area == "hand" and type(loc.get("idx")) is int and 0 <= loc["idx"] < 10:
        return area, loc["idx"], name
    if area == "board" and isinstance(loc.get("key"), str) and loc["key"]:
        return area, loc["key"], name
    return None


def _roster(track):
    """Include the hidden overflow queue. A refill can preserve an older UID."""
    pieces = (*getattr(track,"hand",()), *getattr(track,"temp",()),
              *getattr(track,"board",{}).values())
    return {p.uid:p.id for p in pieces if p and p.kind=="chess" and _positive(p.uid)}


def _remember_ambiguous(live, game, origin, uid):
    prior = live._desktop_sale_sources.get((game, *origin))
    if prior and (prior[0] is not live.track or uid not in prior[1]):
        live._desktop_sale_uncertain.add((game, uid))


def before_roster(live):
    if not getattr(live, "_desktop_sale_sources", None):
        return None
    with _sale_lock:
        g, old = live.state.game, _roster(live.track)
        risks = {u:name for u,name in old.items() if (g,u) in live._desktop_sale_uncertain
                 or (g,u) in live._desktop_sale_attempts}
        if risks:
            return g, live.track, old, risks


def observe_roster(live, previous=None):
    """Keep a newly reconstructed identity suspect even if it moves before the next sale."""
    if not getattr(live, "_desktop_sale_sources", None):
        return
    with _sale_lock:
        game, track = live.state.game, live.track
        if previous is not None:
            g, prior_track, old, risks = previous
            if g != game or track is not prior_track:
                raise RuntimeError("重扫期间出售来源已变化，请手动核对干员")
            current = _roster(track)
            # Multiple identical cards moving together can make the tracker
            # discard every old UID. Retain the uncertainty only for fresh
            # candidates in this scan. Existing peers have known identities.
            lost = {name for uid,name in risks.items() if uid not in current}
            live._desktop_sale_uncertain.update((game,uid) for uid,name in current.items()
                                                if uid not in old and name in lost)
        for g, area, slot, name in live._desktop_sale_sources:
            if g != game:
                continue
            p = track.hand[slot] if area=="hand" else track.board.get(slot)
            if p and p.kind=="chess" and p.id==name and (game,p.uid) not in live._desktop_sale_attempts:
                _remember_ambiguous(live,game,(area,slot,name),p.uid)


def confirmed_delivery(live, ticket, proof):
    """Called only after verified debit, sold shop slot and a new bench card.

    A reward or cascade can insert a second operator. Do not attribute an
    uncertain replacement to either order. Never clear an older suspect UID.
    """
    if not getattr(live, "_desktop_sale_sources", None) or proof.get("route") != "bench":
        return
    with _sale_lock:
        hand, game = ticket.hand, live.state.game
        if (ticket is not live._pending_debit or ticket.turn[0]!=game or ticket.reward
                or ticket.picks or hand.cascade or hand.track is not live.track
                or hand.route!="bench" or hand.empty is not True or not 0 <= hand.slot < 10
                or not _number(proof.get("confidence")) or not .8 <= proof["confidence"] <= 1.
                or proof.get("emptyBefore") is not True or proof.get("upgraded") is not False
                or type(proof.get("slot")) is not int or proof["slot"]!=hand.slot
                or not _positive(proof.get("uid")) or proof["uid"]!=hand.uid or hand.uid in hand.uids
                or proof.get("id")!=hand.operator or (game,hand.uid) in live._desktop_sale_uncertain):
            return
        p = live.track.hand[hand.slot]
        if not p or p.kind!="chess" or p.id!=hand.operator or p.uid!=hand.uid:
            return
        for (g, _, _, name), (track, peers) in live._desktop_sale_sources.items():
            if g==game and name==p.id and track is live.track:
                peers.add(p.uid)


def check_sale(live, uid, *, reserve=False, expected_game=None):
    """One possible dispatch per tracked unit per game in this worker.

    A native click can escape before a failed task, a missing receipt or
    optimistic bookkeeping. Neither a new command nor a rescan proves that
    it was safe to retry. This set is intentionally local to the live run.
    """
    with _sale_lock:
        game = live.state.game
        if (type(game) is not int or game < 0 or not _positive(uid)
                or reserve and (type(expected_game) is not int or game != expected_game)):
            raise RuntimeError("无法核实本局出售编号，请手动核对干员")
        spent = getattr(live, "_desktop_sale_attempts", None)
        if spent is None:
            live._desktop_sale_attempts = spent = set()
        if (game, uid) in spent:
            raise RuntimeError("该干员本局已有出售请求，已阻止重复出售，请手动核对手牌和场上干员")
        if not getattr(live, "_desktop_sale_sources", None) and not reserve:
            return
        if not hasattr(live, "_desktop_sale_sources"):
            live._desktop_sale_sources = {}
            live._desktop_sale_uncertain = set()
        loc = live.track._loc_by_uid(uid)
        origin = _origin(loc)
        if origin is not None and loc["piece"].uid==uid:
            _remember_ambiguous(live,game,origin,uid)
        elif reserve:
            raise RuntimeError("出售来源与本次干员不符，已停止操作")
        if (game,uid) in live._desktop_sale_uncertain:
            raise RuntimeError("原出售位置出现同名干员，新编号来源不明，请手动核对手牌和场上干员")
        if reserve:
            peers = {u for u,name in _roster(live.track).items() if name==origin[-1] and u!=uid}
            live._desktop_sale_sources[(game,*origin)] = live.track, peers
            spent.add((game, uid))


@contextmanager
def pc_hand_rounds(guard):
    """HandSale.Open can fill a missing observation from expected_round.

    Treat that field as a prediction only. Require fresh evidence on both
    the opening screenshot and the final named sell button screenshot.
    """
    from harness.screen.hand_sale import HandSaleRecognition
    from harness.screen.native import Frame
    from harness.screen.read import screen_integer
    from desktop_spectator import require_own
    original = HandSaleRecognition.analyze

    @wraps(original)
    def checked(recognition, ctx, args):
        if getattr(recognition, "_desktop_round_blocked", False):
            return None
        result = original(recognition, ctx, args)
        if result is None or recognition.inspect:
            return result
        try:
            kind = json.loads(args.custom_recognition_param)
            if kind == "dismiss":
                return result
            if kind not in ("open", "sell"):
                raise RuntimeError("手牌出售操作未识别，已停止输入")
            frame = Frame(ctx, args.image)
            require_own(frame)
            rnd = screen_integer(frame, "Round.Number", r"回合([0-9]+)")
            if (not _positive(rnd) or rnd > 15 or not _positive(recognition.expected_round)
                    or rnd != recognition.expected_round
                    or kind == "open" and result.detail.get("round") != rnd):
                raise RuntimeError("手牌出售回合无法核实，未点击出售")
            guard.check()
        except (AttributeError, KeyError, RuntimeError, TypeError, ValueError) as error:
            # The callback can be polled again during the same task.
            recognition._desktop_round_blocked = True
            recognition.reason = str(error)
            return None
        return result

    HandSaleRecognition.analyze = checked
    try:
        yield
    finally:
        if HandSaleRecognition.analyze is checked:
            HandSaleRecognition.analyze = original


class _Removal:
    def __init__(self, live, session, node):
        self.live, self.session, self.node = live, session, node
        self.row, self.cmd = live.row, live.command
        self.request, self.command_id = deepcopy(self.cmd), self.row.get("commandId")
        self.controller = getattr(session, "desktop_pc_controller", None)
        if (live.guard.pc != (self.controller is not None)
                or not isinstance(self.command_id, str) or not self.command_id.strip()):
            raise RuntimeError("无法核实场上操作的控制器或指令")
        self.uid, self.game, self.rnd = self.cmd["uid"], live.state.game, live.state.round
        origin = live.track._loc_by_uid(self.uid)
        if not origin or origin["area"] != "board" or origin["piece"].uid != self.uid:
            raise RuntimeError("未核实场上操作来源")
        self.source, self.piece = origin["key"], origin["piece"]
        self.port = session.live.active
        operator = self.port.live
        if node == "Board.ClickSell":
            check_sale(live, self.uid)
            if (operator is not live or live._removal.rnd != self.rnd
                    or live._removal.piece is not self.piece):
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
        self.task = self.error = self.match = self.relay = None
        self.records, self.presses = [], 0
        self.tail = 0
        self.check()

    @property
    def record(self):
        return self.records[0] if self.records else None

    def check(self):
        live = self.live
        live.guard.check()
        deadline = live.prep_deadline()
        loc = live.track._loc_by_uid(self.uid)
        if (self.session.desktop_wait_owner is not live or live.tasker.screen_recognizers is not self.session
                or self.session.live.active is not self.port or self.row["reserveSec"] != self.reserve
                or live.state.game != self.game or type(live.state.round) is not int
                or live.state.round != self.rnd or live.state.reconnecting
                or live.row is not self.row or live.command is not self.cmd or self.cmd["uid"] != self.uid
                or self.cmd != self.request or self.row.get("commandId") != self.command_id
                or not loc or loc.get("area") != "board" or loc.get("key") != self.source
                or loc["piece"] is not self.piece or self.piece.uid != self.uid
                or getattr(self.session, "desktop_pc_controller", None) is not self.controller
                or self.controller is not None and getattr(live, "controller", None) is not self.controller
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
        if self.task is not None or args.node_name != self.node:
            raise RuntimeError("场上操作识别顺序异常")
        frame = Frame(ctx, args.image)
        box = result if isinstance(result, tuple) else getattr(result, "box", None)
        if (not isinstance(box, (tuple,list)) or len(box) != 4
                or any(type(n) is not int for n in box)
                or not 0 <= box[0] < box[0]+box[2] <= 1280
                or not 0 <= box[1] < box[1]+box[3] <= 720):
            raise RuntimeError("场上操作目标区域异常")
        self.relay = tuple(box)
        self.hud(frame, start, result)
        node = ctx.get_node_data(self.node)
        action = node["action"]
        if action["type"] not in ("Click", "LongPress") or node["pre_delay"] != 0 or node["repeat"] != 1:
            raise RuntimeError("场上操作的点击方式异常")
        self.tail = (node["post_delay"] + action["param"].get("duration", 0)) / 1000
        self.task = ctx.get_task_job().job_id
        self.check()

    def hud(self, frame, start, result):
        from harness.screen.read import screen_integer
        from desktop_spectator import require_own
        require_own(frame)
        operation = "手牌出售" if self.node == "HandSale.Click" else "场上操作"
        rnd = screen_integer(frame, "Round.Number", r"回合([0-9]+)")
        if type(rnd) is not int or rnd != self.rnd or (self.node == "Board.ClickSell" and result.detail["before"]["round"] != rnd):
            raise RuntimeError(operation + "回合无法核实")
        text = frame.text("Screen.PrepSeconds", min_score=.95)
        self.seconds = int(text) if text.isascii() and text.isdecimal() and len(text) <= 3 else None
        if self.seconds is None:
            if not self.live.guard.pc:
                raise RuntimeError(operation + "无法读取倒计时")
        elif not 0 < self.seconds <= self.limit:
            raise RuntimeError(operation + "倒计时异常")
        else:
            self.deadline = min(self.deadline, start + self.seconds)
        probe = getattr(self, "_sale_probe", None)
        if probe is not None:
            probe.hud(frame, rnd, self.seconds)

    def matched(self, ctx, details):
        if self.error or details.get("name") != self.node or self.relay is None:
            return
        try:
            reco = details.get("reco_id")
            proof = details.get("reco_details") or {}
            if (self.match is not None or not _positive(reco) or not _positive(details.get("task_id"))
                    or details["task_id"] != self.task or proof.get("name") != self.node
                    or not _positive(proof.get("reco_id")) or proof["reco_id"] != reco
                    or proof.get("box") != list(self.relay) or any(type(n) is not int for n in proof["box"])):
                raise RuntimeError("场上操作与原生识别不一致")
            self.check()
            # ADB has no touch-down hook. This is the last callback that
            # can still replace the action with DoNothing before dispatch.
            if self.controller is None and self.node in ("HandSale.Click", "Board.ClickSell"):
                check_sale(self.live, self.uid, reserve=True, expected_game=self.game)
            self.match = reco
        except Exception as exc:
            # At recognition success Maa has not copied the action yet. This
            # veto also works on ADB, where we cannot intercept touch_down.
            self.error = exc
            try:
                if ctx.override_pipeline({self.node:dict(action="DoNothing", next=[], pre_delay=0, post_delay=0)}):
                    return
            except Exception:
                pass
            self.cancel(ctx, exc)

    def before_press(self, kind, args):
        if self.error or self.record is None or self.presses or kind != "touch" or len(args) != 4:
            raise RuntimeError("PC 场上操作未授权或已按下")
        contact, x, y, _ = args
        left, top, width, height = self.relay
        if (any(type(n) is not int for n in (contact,x,y)) or contact != 0
                or not left <= x < left+width or not top <= y < top+height):
            raise RuntimeError("PC 场上操作位置与识别不符")
        # Action.Starting can precede the native controller by an arbitrary
        # delay. Keep the release path open after a forwarded press.
        self.record.update(self.check(), pcPressChecked=True)
        if self.node in ("HandSale.Click", "Board.ClickSell"):
            check_sale(self.live, self.uid, reserve=True, expected_game=self.game)
        self.presses += 1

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
            if (not _positive(self.task) or not _positive(details.get("task_id"))
                    or details["task_id"] != self.task or self.record is not None
                    or not _positive(details.get("reco_id")) or details["reco_id"] != self.match
                    or not _positive(details.get("action_id"))):
                raise RuntimeError("场上操作与识别任务不一致")
            self.records.append(dict(node=self.node, round=self.rnd, hudSec=self.seconds,
                                     localOnly=self.seconds is None, actionId=details["action_id"],
                                     taskId=self.task, recognitionId=self.match,
                                     afterSec=self.after, **self.check()))
        except Exception as exc:
            self.cancel(ctx, exc)


_BLOCKED = "Desktop.HandSaleBlocked"


class _HandSale(_Removal):
    """The button and base name alone cannot distinguish a newly merged elite."""
    def __init__(self, live, session, recognition):
        self.live, self.session, self.recognition = live, session, recognition
        self.node = "HandSale.Click"
        self.port = session.live.active
        self.controller = getattr(session, "desktop_pc_controller", None)
        self.request = request = live._removal
        self.piece, self.slot = request.piece, request.loc["idx"]
        self.uid, self.cid = self.piece.uid, self.piece.id
        check_sale(live, self.uid)
        self.game, self.rnd, self.stage = live.state.game, request.rnd, request.stage
        self.direct = live.state.end_round is None
        # A resumed end-of-turn plan has its own row and no model sale command.
        self.owner = live if self.direct else live.end
        self.row = self.owner.row
        self.intent = live.state.pending_action
        self.command_id = self.row.get("commandId")
        self.deadline, self.limit = live._joint_ready_bounds()
        self.after = live.clock.layout_reserve(0, boss=self.rnd in (live.gd.boss_round, live.gd.hidden_round))
        self.began = live.clock._pending_at if self.direct else perf_counter()
        self.reserve = self.row.get("reserveSec") if self.direct else self.after
        if (not isinstance(self.intent, dict) or not _positive(self.uid)
                or type(self.slot) is not int or not 0 <= self.slot < 10
                or not _positive(self.rnd) or not _number(self.began) or not _number(self.reserve)
                or not _number(self.after) or not 0 < self.after <= self.reserve
                or self.direct and (not isinstance(self.command_id, str) or not self.command_id.strip())
                or getattr(request, "_hand_sale_started", False)):
            raise RuntimeError("手牌出售缺少有效指令、位置或时限，已停止操作")
        self.task = self.error = self.match = self.relay = None
        self.records, self.presses = [], 0
        self.tail = 0
        self.opened = False
        self.check()
        request._hand_sale_started = True

    def check(self):
        live, session, req = self.live, self.session, self.request
        live.guard.check()
        state, rec = live.state, self.recognition
        loc = live.track._loc_by_uid(self.uid)
        expected = live.slots["hand"]["centersByView"]["normal"][self.slot]
        if (session.desktop_wait_owner is not live or live.tasker.screen_recognizers is not session
                or session.live.active is not self.port or self.port.live is not live
                or session._recognizers["ArkHandSale"].active is not rec
                or live.req.get("mode") != "joint" or not live.a.multi or state.reconnecting
                or state.pending_action is not self.intent or self.intent.get("action") != "sell"
                or self.intent.get("round") != self.rnd or "hand" not in self.intent.get("areas", ())
                or getattr(session, "desktop_pc_controller", None) is not self.controller
                or live.guard.pc != (self.controller is not None)
                or self.controller is not None and live.controller is not self.controller
                or state.game != self.game or state.stage_id != self.stage or state.round != self.rnd
                or type(state.round) is not int or state.clock_round != self.rnd
                or live._removal is not req or req.tasker is not live.tasker or req.piece is not self.piece
                or req.rnd != self.rnd or req.stage != self.stage or hasattr(req, "receipt")
                or self.piece.kind != "chess" or self.piece.uid != self.uid or self.piece.id != self.cid
                or not loc or loc.get("area") != "hand" or loc.get("idx") != self.slot
                or loc.get("piece") is not self.piece or req.loc.get("piece") is not self.piece
                or req.loc.get("area") != "hand" or req.loc.get("idx") != self.slot
                or rec.source != (*expected, 1, 1) or rec.expected_round != self.rnd or rec.inspect
                or self.owner.row is not self.row or self.row.get("commandId") != self.command_id):
            raise RuntimeError("手牌出售的会话、干员或位置已变化，已停止操作")
        if self.direct:
            if (state.end_round is not None or live.command.get("name") not in ("sell", "g.sell")
                    or type(live.command.get("uid")) is not int or live.command["uid"] != self.uid
                    or live.clock._pending_at != self.began
                    or self.row.get("reserveSec") != self.reserve):
                raise RuntimeError("手牌出售的目标或预算已变化，已停止操作")
        elif (live.end is not self.owner or state.end_round != self.rnd
              or live.end.rnd != self.rnd or live.end.stage != self.stage):
            raise RuntimeError("回合末手牌出售与当前整备不符，已停止操作")
        deadline = live.prep_deadline()
        if not _number(deadline):
            raise RuntimeError("手牌出售缺少整备时限")
        self.deadline = min(self.deadline, deadline)
        now = perf_counter()
        need = max(self.reserve - (now - self.began), self.after + self.tail)
        if now < self.began or self.deadline <= now + need:
            raise RuntimeError("手牌出售后余时不足，已停止操作")
        return dict(spentMs=round((now-self.began)*1000), leftMs=int((self.deadline-now)*1000),
                    requiredMs=round(need*1000))

    def analyze(self, ctx, args, original):
        from harness.screen.native import Frame
        from harness.screen.read import chess_identity
        kind = None
        start = perf_counter()
        try:
            kind = json.loads(args.custom_recognition_param)
            if kind == _BLOCKED:
                return (0, 0, 1, 1) if self.error else None
            if self.error:
                return None
            self.check()
            if kind == "sell":
                probe = self._sale_probe = evidence.Capture(ctx, args.image)
                result = probe.original(self.recognition, original, ctx, args)
            else:
                result = original(ctx, args)  # includes pc_hand_rounds when installed
            if getattr(self.recognition, "_desktop_round_blocked", False):
                raise RuntimeError(self.recognition.reason)
            if result is None:
                return None
            frame = Frame(ctx, args.image)
            if kind == "open":
                self.hud(frame, start, result)
                if self.opened or result.detail.get("round") != self.rnd or tuple(result.box) != self.recognition.source:
                    raise RuntimeError("手牌出售来源不一致，未打开详情")
                self.opened = True
            elif not self.opened or kind not in ("sell", "dismiss"):
                raise RuntimeError("手牌出售识别顺序异常")
            elif kind == "sell":
                self.inspect(ctx, args, start, result)
                identity = probe.identity(chess_identity, self.live.reader, frame)
                if (self.recognition.identity_mismatch or identity.get("id") != self.cid
                        or identity.get("candidateIds") != [self.cid]):
                    raise RuntimeError("手牌详情与预计干员或阶级不符，未点击出售，请核对手牌")
            else:
                # Keep the original no-sale recovery path for a different name.
                self.hud(frame, start, result)
            if kind == "sell":
                self.sale_evidence = probe.scores()
                missing = evidence.unverified(self.sale_evidence)
                if missing:
                    raise RuntimeError(f"手牌出售前无法核实{missing}，未点击出售，请核对详情")
            self.check()
            return result
        except Exception as exc:
            self.error = exc
            if kind in (None, "open"):
                self.cancel(ctx, exc)
            return None
        finally:
            self._sale_probe = None


def _install(module, entry, node, key, command):
    run = module.run_task
    if getattr(run, "_desktop_sale_guard", False) is True:
        return

    @wraps(run)
    def checked(tasker, name, override=None):
        session = getattr(tasker, "screen_recognizers", None)
        live = getattr(session, "desktop_wait_owner", None)
        hand = key == "ArkHandSale"
        if name != entry:
            return run(tasker, name, override)
        if hand:
            if (not getattr(session, "desktop_dispatch_required", False)
                    and (not live or live.req.get("mode") != "joint")):
                return run(tasker, name, override)
            recognition = getattr(session._recognizers.get(key), "active", None)
            if recognition is not None and recognition.inspect:
                return run(tasker, name, override)
            if not live or tasker is not live.tasker or recognition is None or override:
                raise RuntimeError("手牌出售缺少当前操作或识别任务")
            try:
                gate = _HandSale(live, session, recognition)
            except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
                raise RuntimeError("无法绑定当前手牌出售请求，未打开详情") from exc
            override = {"HandSale.Open": {"next": [node, _BLOCKED, "HandSale.Dismiss"]},
                        _BLOCKED: dict(recognition="Custom", custom_recognition="ArkHandSale",
                                       custom_recognition_param=_BLOCKED, action="StopTask",
                                       pre_delay=0, post_delay=0, max_hit=1)}
        # Layout batches use nested tasks. Only direct commands on the
        # owning device tasker have their own per-decision budget.
        elif live is None and getattr(session, "desktop_dispatch_required", False) is True:
            raise RuntimeError("场上操作缺少当前会话")
        elif (command == "sell" and (getattr(session, "desktop_dispatch_required", False)
              or getattr(live, "req", {}).get("mode") == "joint")
              and (tasker is not live.tasker or not isinstance(live.command, dict)
                   or live.command.get("name") not in ("sell", "g.sell"))):
            raise RuntimeError("场上出售缺少可核验的独立指令，未打开详情")
        elif (live is None or tasker is not live.tasker
                or live.command.get("name") not in (command, "g." + command)
                or command == "move" and live.command.get("to", {}).get("area") != "hand"):
            return run(tasker, name, override)
        else:
            gate = _Removal(live, session, node)
            recognition = session._recognizers[key].active
        from maa.context import ContextEventSink
        from desktop_ready_dispatch import window_checks
        previous = vars(recognition).get("analyze")
        original = recognition.analyze

        def analyze(ctx, args):
            if hand:
                return gate.analyze(ctx, args, original)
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
                if msg == "Node.Recognition.Succeeded":
                    gate.matched(context, details)
                elif msg == "Node.Action.Starting":
                    gate.starting(context, details)

        listener = Listener()
        handle = tasker.add_context_sink(listener)
        if handle is None:
            raise RuntimeError("场上操作无法绑定最终核验")
        try:
            recognition.analyze = analyze
            with window_checks(gate.controller, gate):
                job = run(tasker, name, override)
        finally:
            if previous is None:
                vars(recognition).pop("analyze", None)
            else:
                recognition.analyze = previous
            tasker.remove_context_sink(handle)
        if gate.error:
            raise RuntimeError(str(gate.error)) from gate.error
        if (gate.record or gate.presses) and not job.finished(node):
            raise RuntimeError("场上操作已请求，结果未确认，请核对后再操作")
        if job.finished(node):
            owner = gate.owner if hand else live
            if (not gate.record or owner.row is not gate.row or live.state.game != gate.game
                    or live.state.round != gate.rnd or job.nodes[-1].action.action_id != gate.record["actionId"]
                    or gate.controller is not None and gate.presses != 1
                    or job.nodes[-1].recognition.reco_id != gate.match):
                raise RuntimeError("场上操作缺少最终核验")
            if hand:
                # This binds the native click, not the financial result. Keep
                # the model's earlier timeLeftSec separate from the final HUD.
                proof = dict(gate.record, scores=gate.sale_evidence, operatorId=gate.cid,
                             uid=gate.uid, slot=gate.slot, commandId=gate.command_id, identityVerified=True)
                if gate.direct:
                    gate.row["handSaleEvidence"] = proof
                else:
                    gate.row.setdefault("endHandSales", []).append(proof)
            else:
                gate.row["removalClock"] = gate.record
            if gate.deadline < live.prep_deadline():
                live.start_prep_timer(gate.rnd, gate.began, gate.deadline - gate.began)
        return job

    checked._desktop_sale_guard = True
    module.run_task = checked


def install():
    from harness.screen import hand_sale, sell, withdraw
    _install(hand_sale, "HandSale.Run", "HandSale.Click", "ArkHandSale", "sell")
    _install(sell, "Board.Sell", "Board.ClickSell", "ArkSell", "sell")
    _install(withdraw, "Withdraw.Board", "Withdraw.Click", "ArkWithdraw", "move")
