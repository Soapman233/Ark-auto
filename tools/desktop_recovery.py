"""One bounded recovery at the outer ArkHarness Live.Step boundary.

Install after ladder_recovery. Neither a partial layout nor a rejected sale is
an action to retry. The next normal policy call must see a newly scanned board.
"""

from contextlib import contextmanager
from functools import wraps
import json
from math import isfinite
import re
from time import perf_counter

from desktop_core_guard import reconnect_conflicts
import desktop_spectator
from desktop_rescan_budget import full_budget as _budget
from ladder_recovery import _PICKER_MISSING


_AREAS = ("board", "hand", "temp")
_MIN_READY = 5.0  # Native check_prep_time stops at three seconds.
_READY_PANELS = ("Scene.CloseOperator", "Scene.CloseMatchInfo", "Scene.CloseEnemyPreview",
                 "Scene.CloseEquipmentFull", "Scene.CloseBond")
_READY_CLOSE = "desktopReadyClose"
_READY_ABORT = "Desktop.ReadyAborted"
_INFO_ABORT = "Desktop.InspectionAborted"
_WAIT_PANELS = {"Scene.CloseOperator":"Screen.OperatorDetailsVisible",
                "Scene.CloseMatchInfo":"Screen.MatchInfoPanel",
                "Scene.CloseEnemyPreview":"Screen.EnemyPanel"}
_WAIT_NODES = ("Battle.WaitBattle", "Battle.WaitingForTeam", "Battle.Wave", "Battle.JointDefense")


@contextmanager
def _unhinted(live):
    reader = live.reader
    hints = reader.mode_id_hint, reader.stage_hint
    reader.mode_id_hint = reader.stage_hint = None
    try:
        yield
    finally:
        reader.mode_id_hint, reader.stage_hint = hints


def _reason(live, error, layout_error, sale_error):
    state = live.state
    cmd = getattr(live, "command", None) or {}
    if live.facts.get("command") != cmd.get("name"):
        return None
    if (isinstance(error, sale_error) and error.stale_area == "hand" and cmd.get("name") == "sell"
            and state.end_round is state.layout_step is state.layout_before is None
            and set(state.dirty_areas) == {"hand"}):
        request = getattr(live, "_removal", None)
        if (request and not hasattr(request, "receipt") and request.rnd == state.round
                and request.stage == state.stage_id and request.loc.get("area") == "hand"
                and request.piece.uid == cmd.get("uid") and request.piece.kind == "chess"
                and request.loc.get("piece") is request.piece):
            return "hand_sale_mismatch"
    if (not isinstance(error, layout_error) or cmd.get("name") != "end"
            or type(error.__cause__) is not RuntimeError or str(error.__cause__) != _PICKER_MISSING
            or error.areas != ("board",) or state.end_round != state.round or state.dirty_areas):
        return None
    # A hand deployment, a summon, or an optional post-layout adjustment has
    # different recovery semantics. Only a known board-to-board move qualifies.
    step, baseline, end = state.layout_step, state.layout_before, getattr(live, "end", None)
    if (not step or not baseline or not baseline.get("holdings") or not end
            or end.rnd != state.round or end.stage != state.stage_id
            or any(k in end.receipts for k in ("ready", "layout", "squadLayout"))
            or any(x.get("round") != state.round or x.get("stageId") != state.stage_id
                   for x in (step, baseline)) or step.get("handSlot") is not None):
        return None
    for tile in (step.get("source"), step.get("target")):
        if (not isinstance(tile, (list, tuple)) or len(tile) != 2
                or any(type(v) is not int or v < 0 for v in tile)):
            return None
    source = live.track.board.get("%s,%s" % tuple(step["source"]))
    if not source or source.uid != step.get("uid") or source.id != step.get("id") or source.kind != "chess":
        return None
    for action in error.receipts:
        receipt = action.get("receipt") or {}
        if (receipt.get("submitted") is not True or receipt.get("stageId") != state.stage_id
                or receipt.get("round", state.round) != state.round):
            return None
    return "layout_picker_missing"


def _eligible(live):
    state, facts, req = live.state, live.facts, live.req
    rnd, joint = state.round, req.get("mode") == "joint"
    previous = (live.observed or {}).get("match", {})
    return (live.a.start == "attach" and facts.get("start") == "current"
            and facts.get("screen") == "preparation" and not facts.get("limit")
            and req.get("device") in ("pc", "adb") and (req["device"] == "pc") == live.guard.pc
            and req.get("mode") in ("solo", "joint") and joint == live.a.multi == (live.clock is not None)
            and (state.mode_id in live.multi_modes if joint else
                 bool(re.fullmatch(r"mode_single_(1[0-9]|20)", state.mode_id or "")))
            and state.band_id and req.get("commander") == state.band_id
            and req.get("modeId") in (None, state.mode_id)
            and state.stage_id and req.get("stageId") in (None, state.stage_id)
            and previous.get("stageId") == state.stage_id
            and type(rnd) is int and rnd > 0 and previous.get("round") == state.prep_round == state.holdings_round == rnd
            and not any(facts.get(k) for k in ("rewardVisible", "rewardPending", "equipmentReward"))
            and not (state.reconnecting or state.shop_level_uncertain)
            and all(x is None for x in (state.pending_action, state.pending_opening, state.pending_upgrade_round,
                                        state.pending_equipment_reward, state.pending_mimic_recruit)))


def _ready_reserve(live):
    if live.clock is None:
        return 0
    boss = live.state.round in (live.gd.boss_round, live.gd.hidden_round)
    return live.clock.layout_reserve(0, boss=boss)


def _remaining(live, guard):
    guard()
    if live.stop_event is not None and live.stop_event.is_set():
        return 0
    if live.clock is None:
        return float("inf")
    deadline = live.prep_deadline()
    if (live.state.clock_round != live.state.round or type(deadline) not in (float, int)
            or not isfinite(deadline)):
        return 0
    return deadline - perf_counter()


def _frame(live, guard, *, unsent=False):
    """All operations here are passive. Do not let match hints satisfy OCR."""
    from desktop_hud import deployment_frame, rank_frame
    state = live.state
    started = perf_counter()
    available = _remaining(live, guard)
    if available <= _MIN_READY:
        return None
    read = deployment_frame if unsent else rank_frame
    aligned = read(live, started=started, available=available, minimum=_MIN_READY)
    if unsent and not aligned:
        return None
    if aligned is None:
        if live.observe() != "preparation":
            return None
        snap = live._observation
    else:
        snap, view, band = aligned
        live._observation = snap
    if (snap.get("screen") != "preparation" or snap.get("round") != state.round
            or snap.get("canReady") is not True):
        return None
    if live.clock is not None:
        seconds = snap.get("prepSeconds")
        limit = live.gd.mode["rounds"][str(state.round)]["prepTime"]
        if type(seconds) is not int or not _MIN_READY < seconds <= limit:
            return None
        # ArkHarness only shortens the already armed timer for this round.
        live.start_prep_timer(state.round, started, seconds)
    if _remaining(live, guard) <= _MIN_READY or (aligned is not None and not view):
        return None
    if aligned is None:
        with _unhinted(live):
            view = live.read_observation(entry="ReadScreen")
    own, match = view["self"], view["match"]
    shop = own.get("shop") or {}
    count, cap = own.get("deployCount"), own.get("deployCap")
    if (view["config"].get("modeId") != state.mode_id or match.get("round") != state.round
            or match.get("stageId") != state.stage_id or own.get("canReady") is not True
            or own.get("bandId") not in (None, state.band_id)
            or any(shop.get(k) for k in ("rewardOffer", "rewardPending", "levelPreview", "rewardPhase"))
            or type(count) is not int or type(cap) is not int or not 0 < count <= cap
            or type(own.get("funds")) is not int or own["funds"] < 0
            or type(own.get("lp")) is not int or own["lp"] < 1
            or any(own[k] != live.observed["self"].get(k) for k in ("funds", "lp", "deployCap"))
            or _remaining(live, guard) <= _MIN_READY
            or (live.command_band() if aligned is None else band) != state.band_id):
        return None
    return view


def ready_context(live, last):
    """Evidence from the second complete read, never an inferred board layout."""
    own = last["self"]
    return dict(modeId=last["config"]["modeId"], stageId=last["match"]["stageId"],
                round=last["match"]["round"], bandId=live.state.band_id,
                canReady=own["canReady"], deployed=own["deployCount"], cap=own["deployCap"],
                funds=own["funds"], lp=own["lp"])


def _before_scan(live):
    state = live.state
    own = live.track.to_screen(include_overflow=True)["self"]
    return dict(state=dict(round=state.round, stage_id=state.stage_id, mode_id=state.mode_id,
                           band_id=state.band_id),
                track=dict(hand=own["hand"], board={f'{p["row"]},{p["col"]}': p for p in own["board"]}))


def _record_conflicts(live, before, last, report):
    # Both frames and portraits were verified in this same Live.Step. UIDs
    # belong to the current tracker. Never restore the prior identity by force.
    own = live.track.to_screen(include_overflow=True)["self"]
    current = {**last, "self": dict(own, bandId=live.state.band_id)}
    conflicts = reconnect_conflicts(before, current, live.gd.raw["chess"], live.style)
    if conflicts:
        live.core_conflicts = {**(getattr(live, "core_conflicts", None) or {}), **conflicts}
        # Only a discrepancy observed in a reserve slot in this tracker
        # may later expire when its UID leaves all inventory areas.
        known = getattr(live, "_reserve_origins", {})
        for uid, name in conflicts.items():
            known.pop(uid, None)
            if any(p and p.get("uid") == uid for p in own["hand"]):
                known[uid] = (live.track, live.state.game, live.state.mode_id, live.state.band_id, name)
        live._reserve_origins = known
        report["coreConflicts"] = conflicts


def _recover(live, error, reason, guard):
    state = live.state
    key = (state.game, state.round)
    if not _eligible(live) or getattr(live, "_desktop_recovery", None) == key:
        return False
    live._desktop_recovery = key
    first = _frame(live, guard)
    if not first or _remaining(live, guard) <= _MIN_READY:
        return False
    state.check_prep_time("desktop recovery")
    report = dict(reason=reason, command=live.command, inputReplayed=False, error=str(error))
    if reason == "layout_picker_missing":
        report.update(interruptedStep=state.layout_step, completed=list(error.receipts))
    if live.clock is not None:
        live.clock.clear_pending()
    trial = getattr(live, "trial", None)
    if trial and trial.active:
        trial.abort("Interrupted preparation invalidated the proposed action history")
    live._refresh_base = live._inventory_verified = live._collapsed = None
    live.reader.preparation_frame = (None, None)
    live._shop_open = bool(first["self"]["shop"].get("slots"))
    def full_board():
        return first["self"]["deployCount"] == first["self"]["deployCap"] == live.track.deployed_chess_count()

    budget = _budget(live)
    short = _remaining(live, guard) <= budget
    if short and not full_board():
        return False
    # Persist the pending scan BEFORE invalidating any interrupted-layout data.
    live.mark_holdings_dirty(*_AREAS)
    live.save()
    before = None
    if not short:
        # Latch a smaller budget after disk I/O or calibration. Never
        # restart the optional scan after crossing this boundary.
        short = _remaining(live, guard) <= budget
        if not short:
            board = live.board_calibration(state.stage_id)
            if board.get("stageId") != state.stage_id:
                return False
            short = _remaining(live, guard) <= budget
        if short:
            if not full_board():
                return False
            report["budgetTransition"] = "before_scan"
    if not short:
        before = _before_scan(live)
        scan = report["scan"] = live.refresh_holdings(first, board, force=True)
        if (live.facts.get("holdingsApplied") is not True or state.dirty_areas
                or scan.get("boardSource") != "screen" or set(scan.get("reads", ())) != set(_AREAS)):
            return False
    last = _frame(live, guard)
    if (not last or (state.game, state.round) != key or any(first["self"][k] != last["self"][k]
                        for k in ("deployCount", "deployCap", "funds", "lp"))
            or live.track.deployed_chess_count() != last["self"]["deployCount"]
            or _remaining(live, guard) <= _MIN_READY or not _eligible(live)):
        return False
    state.check_prep_time("desktop recovery commit")
    if before is not None:
        _record_conflicts(live, before, last, report)
        # A completed long scan or shorter HUD timer may have consumed the
        # next decision's budget. Reuse only this freshly verified full board.
        if live.clock is not None and _remaining(live, guard) <= _ready_reserve(live) and full_board():
            short = True
            report["budgetTransition"] = "after_scan"
    # The next deployment or Ready entry must not resume an earlier swipe.
    live.tasker.screen_recognizers.pending_facing = None
    if short:
        # Only the native round-checked Ready adapter may touch the button.
        # If the scan was skipped, all holdings remain dirty for the next round.
        report["verifiedBoard"] = ready_context(live, last)
        left = _remaining(live, guard)
        if left <= _MIN_READY:
            return False
        receipt = live.ready_battle(last)
        if (not isinstance(receipt, dict) or receipt.get("submitted") is not True
                or type(receipt.get("startedRound")) is not int or receipt["startedRound"] != state.round):
            raise RuntimeError("Unverified recovery ready receipt")
        report.update(ready=receipt, continuation="ready")
        live.facts["screen"] = "battle"
    else:
        report["continuation"] = "redecide"
    if reason == "hand_sale_mismatch" and live.backend.turn == key and live.backend.counts["sells"] > 0:
        # AlphaArk increments on prediction. A rejected hand sale was never sent.
        live.backend.counts["sells"] -= 1
    state.layout_before = state.layout_step = state.end_round = None
    live.save()
    timing = dict(timeLeftSec=round(left, 3)) if short else {}
    live.log(dict(screen="preparation", round=state.round, decision="prep recovery", result=report, **timing))
    if short:
        # Match Prep.Ready -> Live.BattleWait. A new snapshot immediately
        # after the click may still show the previous preparation HUD.
        guard()
        live.io_battle()
    return True


def _install(bridge, guard, layout_error, sale_error):
    from desktop_move_guard import DeploymentNotSent
    dispatch = bridge.dispatch
    if getattr(dispatch, "_desktop_recovery", False) is True:
        return

    @wraps(dispatch)
    def checked(live, entry, facts):
        if entry != "Live.Step":
            return dispatch(live, entry, facts)
        # Keep the wait guard scoped to this worker's joint step, including
        # the recovery which can run after the original router has unbound.
        session = getattr(getattr(live, "tasker", None), "screen_recognizers", None)
        joint = (session is not None and (getattr(live,"req",None) or {}).get("mode") == "joint"
                 and live.a.multi and live.clock is not None)
        if joint:
            session.desktop_wait_owner = live
        try:
            return dispatch(live, entry, facts)
        except DeploymentNotSent as error:
            from desktop_deployment_recovery import recover
            if joint and recover(live,error,guard):
                return "Live.Yield"
            raise
        except (layout_error, sale_error) as error:
            reason = _reason(live, error, layout_error, sale_error)
            if reason and _recover(live, error, reason, guard):
                return "Live.Yield"
            raise
        finally:
            if joint:
                session.desktop_wait_owner = None

    checked._desktop_recovery = True
    bridge.dispatch = checked


def _prompt_action(click, pc, session, context):
    """A dimmed prompt needs the exact Ready action of this session and task."""
    if (not click or click.success is not True or getattr(click, "name", None) != "Battle.ClickReady"
            or type(pc) is not bool):
        return False
    kind = getattr(click.action, "value", click.action)
    if kind not in (("LongPress", "LongPressKey") if pc else ("Click",)):
        return False
    # Compare the loaded resource with the task's effective node as well.
    # A per-task override must not switch the target or the input method.
    for source in (getattr(session, "resource", None), context):
        if not callable(getattr(source, "get_node_data", None)):
            return False
        node = source.get_node_data("Battle.ClickReady") or {}
        action = node.get("action") or {}
        param = action.get("param") or {}
        if (node.get("repeat") != 1 or node.get("pre_delay") != 0 or action.get("type") != kind
                or (pc and param.get("duration") != 100)):
            return False
        if kind == "LongPressKey":
            if param.get("key") != [67]:
                return False
        else:
            if (param.get("target") != ([1197, 102, 1, 1] if pc else "Battle.ReadyOnce")
                    or param.get("target_offset") != [0, 0, 0, 0]):
                return False
    if not pc:
        return True
    result = getattr(click, "result", None)
    return (getattr(result, "duration", None) == 100 and
            (getattr(result, "keycode", None) == [67] if kind == "LongPressKey"
             else getattr(result, "point", None) == [1197, 102]))


_READY_STEPS = ("Battle.ReadyOnce", "Battle.ClickReady")


def _nested_ready_nodes(flow, context, expected, marker):
    """Maa exposes the outer task history to a nested screen callback.

    A latest node can come from a *previous* task. Require both this child
    context's hit counts and the unique marks emitted by its two HUD reads.
    No input, polling or replay is allowed during this lookup.
    """
    counts = [context.get_hit_count(name)
              for name in (*_READY_STEPS, "Battle.ConfirmReady", "Battle.ResumeReady")]
    if not marker or not all(type(c) is int for c in counts) or counts != [1, 1, 0, 0]:
        return ()
    nodes = [context.tasker.get_latest_node(name) for name in _READY_STEPS]
    for i, (node, name) in enumerate(zip(nodes, _READY_STEPS)):
        if (not node or node.completed is not True or node.name != name or not node.recognition
                or not node.action or node.action.name != name or node.action.success is not True
                or any(type(n) is not int or n <= 0 for n in
                       (node.node_id, node.recognition.reco_id, node.action.action_id))):
            return ()
        stamps = [d for d in flow.recognition_data(node.recognition)
                  if "readyRound" in d or "desktopReadyOrigin" in d]
        if (stamps != [dict(readyRound=expected, desktopReadyOrigin=f"{marker}/{i}")]
                or type(stamps[0]["readyRound"]) is not int):
            return ()
    first, second = nodes
    if (first.node_id >= second.node_id or first.recognition.reco_id >= second.recognition.reco_id
            or first.action.action_id + 1 != second.action.action_id
            or getattr(first.action.action, "value", first.action.action) != "DoNothing"):
        return ()
    return nodes


def _own_ready_prompt(flow, context, argv, verified, expected, session, pc, *, nested_marker=None):
    """A dimmed confirmation can hide Round.Number after a successful click.

    Reuse only this task's very recent ReadyOnce + ClickReady evidence. Never
    authorize a detached dialog or a retry on the basis of the previous HUD.
    """
    from desktop_ready import PROMPT_MAX_SEC
    if not verified:
        return False
    task_id, at = verified
    if not task_id or argv.task_detail.task_id != task_id:
        return False
    if nested_marker is not None:
        if argv.task_detail.nodes or not 0 <= perf_counter() - at <= PROMPT_MAX_SEC:
            return False
        nodes = _nested_ready_nodes(flow, context, expected, nested_marker)
    else:
        nodes = [n for n in argv.task_detail.nodes if n.completed]
    if (len(nodes) < 2 or [n.name for n in nodes[-2:]] != ["Battle.ReadyOnce", "Battle.ClickReady"]
            or sum(n.name == "Battle.ClickReady" for n in nodes) != 1):
        return False
    click = nodes[-1].action
    if not _prompt_action(click, pc, session, context):
        return False
    for node in nodes[-2:]:
        numbers = [d["readyRound"] for d in flow.recognition_data(node.recognition) if "readyRound" in d]
        if numbers != [expected]:
            return False
    # Native ReadyPrompt requires both “确认准备吗” and the unique confirmation button.
    if not flow.Frame(context, argv.image).hit("Battle.ReadyPrompt"):
        return False
    return 0 <= perf_counter() - at <= PROMPT_MAX_SEC


def _ready_window(deadline, floor):
    # A deadline may be absent in an offline flow. Never extend a live one.
    if deadline is not None and (type(deadline) not in (int, float) or not isfinite(deadline)
                                 or deadline - perf_counter() <= floor):
        raise RuntimeError("多人就绪前剩余时间不足，已停止输入")


def _joint_mode(frame, expected):
    """Round numbers and Ready buttons also appear in training and solo games."""
    from harness.core.modes import MODE_BY_LABEL
    desktop_spectator.require_own(frame)
    # PC's mode label starts left of the mobile crop. The native PC geometry
    # is bound to this frame, including during nested Maa tasks. Pick one
    # reader before OCR. Never try another crop after an unexpected title.
    roi = getattr(frame, "roi", None)
    if callable(roi) and roi("Screen.Funds") == [1192, 534, 30, 26]:
        rows = frame.rows("Screen.Mode")
    else:
        rows = frame.rows("Screen.Mode", roi=[140, 16, 94, 35], only_rec=True)
    if (not isinstance(expected, str) or len(rows) != 1 or not .95 <= rows[0].score <= 1
            or MODE_BY_LABEL.get("".join(rows[0].text.split())) != expected):
        raise RuntimeError("未核实本局多人模式，已停止接管")


def _joint_ready_clock(flow, frame, mode, started, deadline, previous, *, limit=215, observe=None):
    """Each Ready HUD can only shorten the remaining window."""
    _joint_mode(frame, mode)
    seconds = flow.integer(frame.text("Screen.PrepSeconds", min_score=.95))
    if type(limit) is not int or not 0 < limit <= 215 or type(seconds) is not int or not 0 <= seconds <= limit:
        raise RuntimeError("无法核实当前整备倒计时，未提交就绪")
    if observe is not None:
        observe(seconds)
    if previous is not None and seconds > previous:
        raise RuntimeError("整备倒计时回退，未提交就绪")
    _ready_window(deadline, 3)
    deadline = started + seconds if deadline is None else min(deadline, started + seconds)
    _ready_window(deadline, 3)
    return seconds, deadline


def _ready_navigation(session, options, *, waiting=False):
    # JumpBack restarts the native navigation timeout on every hit. Limit each
    # recognized close to one attempt, preserving the native box and action.
    # Do not resume a previous placement while trying to submit Ready.
    session.pending_facing = None
    options["Scene.ResumeFacing"] = dict(enabled=False)
    for name in (_WAIT_PANELS if waiting else _READY_PANELS):
        node = session.resource.get_node_data(name) or {}
        pattern = node.get("recognition") or {}
        anchors = (pattern.get("param") or {}).get("all_of")
        if (pattern.get("type") != "And" or not anchors or node.get("inverse")
                or (node.get("action") or {}).get("type") != "Click"
                or node.get("repeat") != 1 or node.get("pre_delay")
                or node.get("next") or node.get("on_error")):
            options[name] = dict(enabled=False)
            continue
        gate = dict(recognition="Custom", custom_recognition="ArkNavigation",
                    custom_recognition_param={_READY_CLOSE: name})
        options[name] = dict(recognition="And", all_of=[*anchors, gate], max_hit=1)
    # Propagate a callback rejection without waiting for a timeout. Try this
    # passive terminal last so successful paths need no extra screen reads.
    options[_READY_ABORT] = dict(recognition="Custom", custom_recognition="ArkNavigation",
                                 custom_recognition_param=_READY_ABORT, action="DoNothing",
                                 pre_delay=0, post_delay=0, next=[])
    nodes = _WAIT_NODES if waiting else ("Scene.Navigate", "Scene.PrepAccess", "Battle.ReadyOnce",
                                         "Battle.ClickReady", "Battle.ConfirmReady")
    for name in nodes:
        native = session.resource.get_node_data(name)
        current = dict(options.get(name, {}))
        current["next"] = [*current.get("next", native["next"]), _READY_ABORT]
        options[name] = current
    if not waiting:
        # Native ReadyOnce defaults to 20 seconds if the button disappears.
        from desktop_ready import CLICK_TIMEOUT_MS
        ready = options["Battle.ReadyOnce"]
        ready["timeout"] = min(CLICK_TIMEOUT_MS, ready.get("timeout", CLICK_TIMEOUT_MS))


class _WaitPanelClock:
    """Keep the earliest HUD deadline within one WaitBattle task and round."""
    def __init__(self, session, owner):
        self.session, self.owner, self.state = session, owner, owner.state
        self.identity = self._identity()
        self.task = self.rnd = self.seconds = self.deadline = None

    def _identity(self):
        return (getattr(self.owner, "_desktop_ready_epoch", 0),
                *(getattr(self.state, k, None) for k in ("game", "mode_id", "stage_id", "band_id", "round")))

    def check(self):
        if (getattr(self.session, "desktop_wait_owner", None) is not self.owner
                or self.owner.state is not self.state or self.identity != self._identity()
                or getattr(self.state, "reconnecting", False)):
            raise RuntimeError("等待战斗时对局发生变化，已停止接管")

    def observe(self, argv, rnd, started, seconds):
        self.check()
        task = getattr(getattr(argv, "task_detail", None), "task_id", None)
        if type(task) is not int or task <= 0 or self.task not in (None, task):
            raise RuntimeError("多人遮挡面板的等待任务已变化，已停止接管")
        gd = getattr(self.owner, "gd", None)
        limit = getattr(gd, "mode", {}).get("rounds", {}).get(str(rnd), {}).get("prepTime")
        if (type(rnd) is not int or type(limit) is not int or not 0 < limit <= 215
                or getattr(gd, "mode_id", self.state.mode_id) != self.state.mode_id
                or (self.rnd is not None and rnd < self.rnd)
                or (seconds is not None and (type(seconds) is not int or not 0 <= seconds <= limit))):
            raise RuntimeError("多人面板回合或整备时限与本局不符，已停止接管")
        if self.rnd != rnd:
            self.deadline = self.seconds = None
        elif self.seconds is not None and (seconds is None or seconds > self.seconds):
            raise RuntimeError("多人面板倒计时丢失或回退，已停止接管")
        self.task, self.rnd, self.seconds = task, rnd, seconds
        if seconds is None:  # A current battle can hide the HUD.
            return started
        end = started + seconds
        self.deadline = end if self.deadline is None else min(self.deadline, end)
        return min(started, self.deadline - seconds)


def _close_ready_panel(flow, context, argv, expected, guard, deadline, *, mode, waiting=False, limit=215,
                       clock=None):
    guard()
    _ready_window(deadline, _MIN_READY)
    start = perf_counter()
    frame = flow.Frame(context, argv.image)
    _joint_mode(frame, mode)
    rnd = flow.integer(frame.text("Round.Number"), r"回合([0-9]+)")
    seconds = flow.integer(frame.text("Screen.PrepSeconds", min_score=.95))
    rounds = (expected, expected+1) if waiting and expected < 15 else (expected,)
    # Waiting for the current wave can legitimately hide the prep clock.
    active = (waiting and rnd == expected and seconds is None
              and any(frame.hit(k) for k in ("Battle.MultiReadyWaiting", "Battle.InProgress", "Battle.LeaderActive")))
    if (type(rnd) is not int or rnd not in rounds
            or any(frame.hit(k) for k in ("Recovery.Notice", "Battle.ReadyPrompt", "Board.FacingCancelIcon"))
            or (not active and (type(seconds) is not int or not _MIN_READY < seconds <= limit
                                or seconds - (perf_counter()-start) <= _MIN_READY))):
        raise RuntimeError("未核实多人回合或倒计时，未关闭面板")
    guard()
    if clock is not None:
        start = clock.observe(argv, rnd, start, seconds)
    if seconds is not None:
        deadline = start+seconds if deadline is None else min(start+seconds, deadline)
    _ready_window(deadline, _MIN_READY)
    if waiting:
        return None  # The previous round's prep clock is disarmed during battle.
    # An unexpectedly short HUD reading applies to subsequent clicks too.
    return deadline


def _verify_next_prep(owner, link, frame, snapshot):
    """The next Live.Step must still see the preparation that ended WaitBattle."""
    game, mode, rnd, _, first = link
    state = owner.state
    if (state.game != game or state.mode_id != mode or state.round != rnd-1
            or snapshot.get("screen") != "preparation" or snapshot.get("canReady") is not True
            or type(snapshot.get("round")) is not int or snapshot["round"] != rnd):
        raise RuntimeError("多人战斗后整备回合不连续，已停止接管")
    _joint_mode(frame, mode)
    limit = owner.gd.mode["rounds"].get(str(rnd), {}).get("prepTime")
    second = snapshot.get("prepSeconds")
    if (type(limit) is not int or not 0 < limit <= 215 or (first is None and second is None)
            or any(type(n) is not int or not 0 <= n <= limit for n in (first, second) if n is not None)):
        raise RuntimeError("多人战斗后无法核实整备倒计时，已停止接管")
    if first is not None and second is not None and second > first:
        raise RuntimeError("多人战斗后整备倒计时回退，已停止接管")


def _standard_adb(owner):
    req = getattr(owner, "req", None) or {}
    return (req.get("device") == "adb" and req.get("mode") == "joint"
            and (getattr(owner.state, "mode_id", None) or req.get("modeId")) == "mode_multi_funny")


def _check_decision(frame, scene):
    # Native screen_snapshot tests this anchor only when no main scene won.
    if scene == "decisionCollapsed" or (scene == "preparation" and frame.hit("Screen.ReturnToDecision")):
        raise RuntimeError("检测到折叠决策，已停止。请核对本轮选择和到账情况，回到整备后重新读取本局")


def _own_hud(frame, *, check_ready):
    desktop_spectator.require_own(frame)
    # The engine can prefer the preparation anchor when both labels match.
    if check_ready and frame.text("Battle.CancelReadyText") == "取消准备":
        raise RuntimeError("检测到本轮已就绪，未继续接管，请核对游戏画面")


def _inspect_joint_info(flow, task, tasker, entry, override, owner, guard):
    """Bind both match-info clicks to the current view, even on native retries."""
    session = tasker.screen_recognizers
    binding = session._recognizers["ArkNavigation"]
    nav = binding.active
    analyze = nav.analyze
    rejected = None

    def check(context, argv):
        nonlocal rejected
        try:
            kind = json.loads(argv.custom_recognition_param)
            if kind == _INFO_ABORT:
                return (0, 0, 1, 1) if rejected is not None else None
            if rejected is not None:
                return None
            guard()
            if session.desktop_wait_owner is not owner or binding.active is not nav:
                raise RuntimeError("多人接管任务已变化，未继续查看对局信息")
            # Panel.OpenMatchInfo evaluates matchInfo and preparation on
            # the same capture. Screen the former once, before any click.
            if kind in ("matchInfo", "closeMatchInfo"):
                _own_hud(flow.Frame(context, argv.image), check_ready=kind == "matchInfo")
            result = analyze(context, argv)
            guard()
            return result
        except Exception as exc:
            rejected = exc
            return None

    # Generic JumpBack actions have no ownership check. A changed panel
    # must not be dismissed or a pending placement resumed while attaching.
    options = dict(override or {})
    for name in (*_READY_PANELS, "Scene.ResumeFacing"):
        options[name] = dict(enabled=False)
    options["Panel.OpenMatchInfo"] = dict(options.get("Panel.OpenMatchInfo", {}), max_hit=1)
    # End the passive poll immediately after a veto, without another input.
    wait = dict(options.get("Panel.WaitMatchInfo", {}))
    wait["next"] = [*wait.get("next", session.resource.get_node_data("Panel.WaitMatchInfo")["next"]), _INFO_ABORT]
    options["Panel.WaitMatchInfo"] = wait
    options[_INFO_ABORT] = dict(recognition="Custom", custom_recognition="ArkNavigation",
                                custom_recognition_param=_INFO_ABORT, action="DoNothing",
                                pre_delay=0, post_delay=0, next=[])
    guard()
    nav.analyze = check
    try:
        job = task(tasker, entry, options)
    finally:
        nav.analyze = analyze
    guard()
    if rejected is not None:
        raise rejected
    return job


def _observe_next_prep(flow, task, tasker, entry, override, owner, guard, *, check_folded=False):
    """Reuse the ordinary Observe.Scene capture, with no extra poll or input."""
    import desktop_pc_continuity as continuity
    key = continuity.binding(owner)
    rejoined = None
    link = getattr(owner, "_desktop_after_battle", None)
    nav = tasker.screen_recognizers._recognizers["ArkNavigation"].active
    analyze = nav.analyze
    checked = ended = False
    second = None
    rejected = None

    def check(context, argv):
        nonlocal checked, ended, rejected, second, rejoined
        result = analyze(context, argv)
        if result and json.loads(argv.custom_recognition_param) == "snapshot":
            try:
                snapshot = result.detail["snapshot"]
                if rejoined is not None:
                    raise ValueError("重连后整备核对出现多个画面，请重新检测")
                rejoined = continuity.observe(owner, key, flow, context, argv, nav, result.detail)
                # These exits must retain the native reconnect and result routes.
                ended = snapshot.get("screen") in ("matchCompleted", "matchInterrupted")
                if link is None and snapshot.get("screen") in desktop_spectator.PANELS:
                    attaching = (getattr(owner, "facts", None) or {}).get("start") == "attach"
                    _own_hud(flow.Frame(context, argv.image),
                             check_ready=attaching and snapshot["screen"] == "preparation")
                if check_folded and snapshot.get("screen") in ("decisionCollapsed", "preparation"):
                    _check_decision(flow.Frame(context, argv.image), snapshot["screen"])
                if link is not None and not ended and snapshot.get("screen") != "disconnect":
                    _verify_next_prep(owner, link, flow.Frame(context, argv.image), snapshot)
                    second = snapshot.get("prepSeconds")
                    checked = True
            except Exception as exc:
                rejected = exc
        return result

    guard()
    started_observing = perf_counter() if key is not None else None
    nav.analyze = check
    try:
        job = task(tasker, entry, override)
    finally:
        nav.analyze = analyze
    guard()
    if rejected is not None:
        # observe_snapshot converts RuntimeError to "unknown". Keep the exact
        # reason visible to Live.run and the desktop report.
        raise ValueError(str(rejected)) from rejected
    if rejoined is not None:
        if not job.finished("Observe.Observed"):
            raise ValueError("重连后整备核对未完成，请重新检测")
        continuity.finish_rejoin(owner, key, rejoined, started_observing)
    if link is not None and (checked or ended) and job.finished("Observe.Observed"):
        _, _, rnd, started, seconds = link
        if checked and seconds is not None:
            # Live.io_snapshot applies the second HUD next. The native timer
            # can only shorten this bound, even if the second HUD was blank.
            owner.start_prep_timer(rnd, started, seconds)
        if checked:
            from desktop_prep_link import remember
            remember(owner, link, second)
        # A disconnect, failed task or empty recognition is not a handoff.
        # Preserve the original bounds until a later verified observation.
        owner._desktop_after_battle = None
    return job


def _install_ready(flow, guard):
    """Check the round before each Ready click, including its confirmation."""
    task = flow.run_task
    if getattr(task, "_desktop_round_guard", False) is True:
        return

    @wraps(task)
    def run(tasker, entry, override=None):
        if entry == "Recovery.Route":
            import desktop_pc_continuity as continuity
            owner = getattr(getattr(tasker, "screen_recognizers", None), "desktop_wait_owner", None)
            return continuity.recover(flow, task, tasker, entry, override, owner, guard)
        if entry == "Panel.InspectMatchInfo":
            owner = getattr(getattr(tasker, "screen_recognizers", None), "desktop_wait_owner", None)
            if (getattr(owner, "req", None) or {}).get("mode") == "joint":
                return _inspect_joint_info(flow, task, tasker, entry, override, owner, guard)
            return task(tasker, entry, override)
        if entry == "Observe.Scene":
            owner = getattr(getattr(tasker, "screen_recognizers", None), "desktop_wait_owner", None)
            folded = _standard_adb(owner)
            if ((getattr(owner, "req", None) or {}).get("mode") == "joint"
                    or folded or getattr(owner, "_desktop_after_battle", None) is not None):
                return _observe_next_prep(flow, task, tasker, entry, override, owner, guard, check_folded=folded)
            return task(tasker, entry, override)
        waiting = entry == "Battle.WaitBattle"
        if waiting:
            owner = getattr(tasker.screen_recognizers, "desktop_wait_owner", None)
            if owner is None:
                return task(tasker, entry, override)
        elif entry not in ("Battle.ReadyBattle", "Battle.StartBattle"):
            return task(tasker, entry, override)
        # ArkHarness binds the task-specific recognizer until run_task returns.
        # Mutate only that instance, never callbacks for other navigation tasks.
        nav = tasker.screen_recognizers._recognizers["ArkNavigation"].active
        expected = nav.started_round if waiting else nav.expected_round
        if waiting and (type(expected) is not int or expected != owner.state.round or not 1 <= expected <= 15):
            raise RuntimeError("等待战斗结果的回合与本局不一致")
        if expected is None:
            return task(tasker, entry, override)
        if type(expected) is not int or expected < 1:
            raise ValueError("Invalid expected ready round")
        guard()
        analyze = nav.analyze
        rejected = verified = proof = None
        session = tasker.screen_recognizers
        joint = not waiting and getattr(session, "desktop_expected_ready", None) is not None
        panel_clock = _WaitPanelClock(session, owner) if waiting else None
        closed = set()
        closed_at = None
        hud_seconds = []
        first_prep_at = hud_gap_ms = None
        backdrops = []
        blurred = False
        prompt_gap = None
        click_budget = prep_started = next_prep = None
        # A dimmed prompt consumes verified. Preserve the last input time
        # separately for the read-only leader transition, never to re-arm it.
        click_task = input_at = terminal_deadline = None
        mode = (getattr(owner.state, "mode_id", None) if waiting
                else getattr(session, "desktop_ready_mode", None))
        deadline = getattr(session, "desktop_ready_deadline", None) if joint else None
        limit = getattr(session, "desktop_ready_limit", 215) if joint else 215
        recheck = getattr(session, "desktop_ready_check", None) if joint else None
        prompt_used = False
        nested_marker = None
        dispatch = None
        diagnostic = None
        settle = None
        ordered = False
        prep_proof = None
        if joint:
            import desktop_ready
            import desktop_ready_dispatch as inputs
            from desktop_ready_failure import Attempt
            trace = getattr(session, "desktop_ready_trace", None)
            if type(trace) is Attempt:
                diagnostic = trace
                diagnostic.enter(expected, mode)
            if session.desktop_expected_ready != expected:
                raise RuntimeError("多人就绪请求回合不符")
            leader = getattr(nav, "boss_timing", None)
            leader_data = getattr(leader, "data", None)
            boss_id = leader_data.get("bossId") if isinstance(leader_data, dict) else None
            _ready_window(deadline, 3)
            if entry == "Battle.ReadyBattle" and getattr(tasker, "context", None) is not None:
                from harness.screen.session import _NestedTasks
                if isinstance(tasker, _NestedTasks):
                    from secrets import token_hex
                    nested_marker = token_hex(16)

        def observe_clock(value):
            # Rest.Active runs on each input frame. Compare those callback
            # start times, not OCR completion times or a previous shop scan.
            nonlocal first_prep_at, hud_gap_ms
            if not hud_seconds:
                first_prep_at = prep_started
                return
            hud_gap_ms = round((prep_started-first_prep_at)*1000)
            pair = [hud_seconds[0], value]
            if diagnostic is not None:
                diagnostic.hud = dict(hudSeconds=pair, hudGapMs=hud_gap_ms)
            # Keep the more specific rising and exhausted clock failures.
            if 3 < value <= pair[0] and not desktop_ready.consistent_hud(pair, hud_gap_ms):
                raise RuntimeError("两次整备倒计时与识别间隔不符，未提交就绪，请核对当前画面")

        def check_terminal():
            if (deadline is None or terminal_deadline is None
                    or not perf_counter() + .001 <= min(deadline, terminal_deadline)):
                raise RuntimeError("多人就绪回执超时，未能核实本轮就绪，不重复提交")

        def before_input(floor):
            nonlocal deadline
            guard()
            if settle is not None:
                if dispatch is not None and dispatch.presses:
                    settle.consumed = True
                settle.check(session)
            if recheck is not None:
                current = recheck()
                if current is not None:
                    deadline = current if deadline is None else min(current, deadline)
            _ready_window(deadline, floor)
            return deadline

        def confirm(task_id):
            # OCR and the same-task lookup can finish well after a fresh
            # prompt was first seen. Consume it once, at the input boundary.
            nonlocal prompt_used, input_at, terminal_deadline, prompt_gap
            before_input(3)
            check_terminal()
            now = perf_counter()
            if (prompt_used or not verified or click_task != task_id or verified[0] != task_id
                    or not 0 <= now - verified[1] <= desktop_ready.PROMPT_MAX_SEC
                    or click_budget is None or click_budget - round((now-verified[1])*1000) <= 3000):
                raise RuntimeError("本次就绪确认框已过期或已处理，不重复提交")
            if blurred:
                prompt_gap = round((now-verified[1])*1000)
                if not 0 < prompt_gap <= 2000:
                    raise RuntimeError("就绪提示时序异常，未重复确认")
            prompt_used = True
            input_at = now
            terminal_deadline = now + desktop_ready.TERMINAL_TIMEOUT_MS / 1000
            if dispatch is not None:
                dispatch.arm(inputs.CONFIRM, task_id)

        def check(context, argv):
            nonlocal rejected, verified, proof, closed_at, deadline, click_budget, prep_started, next_prep
            nonlocal click_task, input_at, terminal_deadline, blurred, prep_proof
            # Consume on the very next callback, even on an error or a retry.
            previous_prep, prep_proof = prep_proof, None
            kind = json.loads(argv.custom_recognition_param)
            if dispatch is not None and dispatch.error is not None:
                return (0, 0, 1, 1) if kind == _READY_ABORT else None
            if (joint or waiting) and kind == _READY_ABORT:
                if rejected is None:
                    try:
                        guard()
                        if joint and click_task is not None:
                            check_terminal()
                            # Native terminal and prompt both missed. A narrow
                            # teammate strip must still end this exact poll.
                            desktop_ready.reject_spectator(getattr(argv, "image", None))
                        elif not verified:
                            _ready_window(deadline, 3)
                            if closed_at is not None and perf_counter()-closed_at > 1.25:
                                if not waiting or any(flow.Frame(context, argv.image).hit(_WAIT_PANELS[n]) for n in closed):
                                    raise RuntimeError("多人面板未关闭，已停止重复输入")
                                closed_at = None
                    except Exception as exc:
                        rejected = exc
                return (0, 0, 1, 1) if rejected else None
            if rejected is not None:
                return None
            if (joint or waiting) and isinstance(kind, dict) and _READY_CLOSE in kind:
                try:
                    if joint and getattr(session, "desktop_unsent_ready", None) is not None:
                        raise RuntimeError("保留阵容就绪前出现遮挡，未关闭面板或提交就绪")
                    name = kind[_READY_CLOSE]
                    if name not in (_WAIT_PANELS if waiting else _READY_PANELS) or name in closed or verified:
                        raise RuntimeError("多人面板状态异常，未重复关闭")
                    deadline = _close_ready_panel(flow, context, argv, expected, guard, deadline,
                                                  mode=mode, waiting=waiting, limit=limit, clock=panel_clock)
                    if joint:
                        before_input(_MIN_READY)
                        # This verified panel close is itself an input. Later
                        # steps still require both fresh Ready observations.
                        if settle is not None:
                            settle.consumed = True
                    closed.add(name)
                    closed_at = perf_counter()
                    return (0, 0, 1, 1)
                except Exception as exc:
                    rejected = exc
                    return None
            if waiting:
                if kind == "preparation":
                    prep_started = perf_counter()
                started = perf_counter() if isinstance(kind,dict) and "battleRound" in kind else None
                result = analyze(context, argv)
                # Only a native later-round preparation or draft can trip
                # this check. Boss transitions, team waiting, end panels and
                # unreadable draft rounds retain their native semantics.
                if result and isinstance(kind,dict) and "battleRound" in kind:
                    rnd = result.detail["snapshot"].get("round")
                    if rnd is not None and (type(rnd) is not int or rnd != expected+1 or rnd > 15):
                        rejected = RuntimeError("多人战斗后回合不连续，已停止接管")
                    elif result.detail["snapshot"].get("screen") == "preparation":
                        try:
                            frame = flow.Frame(context, argv.image)
                            _joint_mode(frame, mode)
                            if rnd is None or result.detail["snapshot"].get("canReady") is not True:
                                raise RuntimeError("多人战斗后整备回合不连续，已停止接管")
                            seconds = flow.integer(frame.text("Screen.PrepSeconds", min_score=.95))
                            at = prep_started if prep_started is not None else started
                            if closed:
                                at = panel_clock.observe(argv, rnd, at, seconds)
                            next_prep = (getattr(owner.state, "game", None), mode, rnd, at, seconds)
                        except Exception as exc:
                            rejected = exc
                return result
            if joint and kind == desktop_ready.PROOF:
                try:
                    guard()
                    if (type(click_task) is not int or click_task <= 0
                            or type(argv.task_detail.task_id) is not int or argv.task_detail.task_id != click_task):
                        raise RuntimeError("多人就绪回执任务已变化，不重复提交")
                    check_terminal()
                    # If both the prompt and the boss HUD hide the round,
                    # only the original task's leader may attest to the
                    # transition. receipt() and Dispatch.finish still require
                    # the actual successful click and any confirmation.
                    same_leader = (isinstance(boss_id, str) and boss_id.strip()
                                   and leader is nav.boss_timing and leader.data is leader_data
                                   and leader_data.get("bossId") == boss_id
                                   and leader_data.get("modeId") == mode)
                    elapsed = perf_counter() - input_at if input_at is not None else None
                    proof = desktop_ready.observe_boundary(flow, context, argv, expected,
                                                           leader=leader if same_leader else None,
                                                           elapsed=elapsed)
                    if proof is None:
                        return None
                    _joint_mode(flow.Frame(context, argv.image), mode)
                    if len(hud_seconds) != 2 or click_budget is None:
                        raise RuntimeError("多人就绪缺少两次倒计时核对")
                    check_terminal()
                    proof.update(modeId=mode, hudSeconds=list(hud_seconds), hudGapMs=hud_gap_ms,
                                 clickBudgetMs=click_budget)
                except Exception as exc:
                    # This terminal has no action. Exit the poll immediately,
                    # then propagate the failure before returning to ArkHarness.
                    rejected = exc
                return (0, 0, 1, 1)
            if joint and kind == "preparation":
                # Rest.Active is checked on the same capture before the Ready
                # text and round, so account for that recognition latency too.
                prep_started = perf_counter()
                if ordered and getattr(session, "desktop_unsent_ready", None) is not None:
                    result, prep_proof = desktop_pc_settle.observe_prep(analyze, context, argv)
                    return result
            if kind != "rememberRound":
                return analyze(context, argv)
            try:
                result = analyze(context, argv)
                guard()
                _ready_window(deadline, 3)
                if joint:
                    confirming = len(hud_seconds) == 2
                    # Nested Maa tasks expose the *outer* task detail, often
                    # without nodes. Track the two Rest.Active checks here;
                    # receipt() still requires actual, ordered native nodes.
                    if hud_seconds and (not verified or verified[0] != argv.task_detail.task_id):
                        raise RuntimeError("多人就绪任务已变化，已停止输入")
                    if confirming:
                        if (prompt_used or prep_started is not None
                                or not 0 <= perf_counter()-verified[1] <= desktop_ready.PROMPT_MAX_SEC):
                            raise RuntimeError("未核实本次就绪确认框，已停止输入")
                        # A visible different round can never use the dimmed
                        # prompt fallback. Reject before any further OCR.
                        if result is not None and result.detail.get("readyRound") != expected:
                            raise RuntimeError("Ready round changed or unreadable")
                        modal = flow.Frame(context, argv.image)
                        if not modal.hit("Battle.ReadyPrompt"):
                            raise RuntimeError("未核实本次就绪确认框，已停止输入")
                        desktop_ready.reject_spectator(argv.image)
                        try:
                            _joint_mode(modal, mode)
                        except RuntimeError as error:
                            # Only the fully blurred PC dialog can obscure both
                            # identifiers. Never replace a spectator/focus veto.
                            if (str(error) != "未核实本局多人模式，已停止接管"
                                    or result is not None or len(backdrops) != 2
                                    or not desktop_ready.blurred_prompt(modal, backdrops, argv.task_detail, dispatch)):
                                raise
                            # Keep the mandatory same-task, successful native
                            # click lookup below. A backdrop alone grants nothing.
                            blurred = True
                    else:
                        if (not result or result.detail.get("readyRound") != expected
                                or prep_started is None):
                            raise RuntimeError("多人就绪前回合或操作顺序不符，已停止输入")
                        hud=flow.Frame(context, argv.image)
                        anchor=getattr(session, "desktop_unsent_ready", None)
                        previous=hud_seconds[0] if hud_seconds else None
                        if anchor is not None:
                            # An incomplete formation may be kept only while
                            # both actual pre-click captures still show it.
                            if (anchor["modeId"]!=mode or anchor["round"]!=expected
                                    or not (desktop_pc_settle.board_visible(hud, argv, previous_prep)
                                            if previous_prep is not None else hud.hit("Scene.BoardVisible"))
                                    or hud.hit("Scene.Obstruction")
                                    or hud.hit("Recovery.Notice")
                                    or flow.integer(hud.text("Screen.DeployCollapsed",min_score=.75))
                                        !=anchor["cap"]-anchor["deployed"]):
                                raise RuntimeError("保留阵容就绪前部署人数或界面已变化，未提交就绪")
                            if previous is None:
                                previous=anchor["seconds"]
                        seconds, deadline = _joint_ready_clock(flow, hud, mode,
                            prep_started, deadline, previous, limit=limit, observe=observe_clock)
                        if (mode == "mode_multi_abyss" and nested_marker is None
                                and getattr(getattr(guard, "__self__", None), "pc", False) is True
                                and getattr(session, "desktop_pc_controller", None) is not None
                                and getattr(session, "desktop_dispatch_required", False) is True
                                and hud.roi("Screen.Funds") == [1192, 534, 30, 26]):
                            backdrops.append(desktop_ready.backdrop(argv.image))
                        if nested_marker is not None:
                            index = len(hud_seconds)
                            if tuple(context.get_hit_count(n) for n in _READY_STEPS) != (index, 0):
                                raise RuntimeError("多人就绪子任务顺序异常，已停止输入")
                            result.detail["desktopReadyOrigin"] = f"{nested_marker}/{index}"
                        prep_started = None
                        hud_seconds.append(seconds)
                        before_input(3)
                        if len(hud_seconds) == 2:
                            now = perf_counter()
                            if not 0 <= (now - verified[1])*1000 < options["Battle.ReadyOnce"]["timeout"]:
                                raise RuntimeError("就绪按钮复核已超时，已停止输入")
                            click_budget = int((deadline - now) * 1000)
                            if click_budget <= 3000:
                                raise RuntimeError("多人就绪前剩余时间不足，已停止输入")
                if result is None and _own_ready_prompt(flow, context, argv, verified, expected, session,
                                                        getattr(getattr(guard, "__self__", None), "pc", False),
                                                        nested_marker=nested_marker):
                    if joint:
                        confirm(argv.task_detail.task_id)
                    else:
                        before_input(3)
                    verified = None
                    # Keep the actual readyRound from ClickReady in the native
                    # receipt. This callback attests only to prompt continuity.
                    return (0, 0, 1, 1)
                if not result or result.detail.get("readyRound") != expected:
                    raise RuntimeError("Ready round changed or unreadable")
                if joint and confirming:
                    confirm(argv.task_detail.task_id)
                verified = argv.task_detail.task_id, perf_counter()
                if joint and len(hud_seconds) == 2 and not confirming:
                    click_task, input_at = verified
                    terminal_deadline = input_at + desktop_ready.TERMINAL_TIMEOUT_MS / 1000
                if dispatch is not None and not confirming:
                    dispatch.arm(inputs.ONCE if len(hud_seconds) == 1 else inputs.CLICK, verified[0])
                return result
            except Exception as exc:
                # Maa callbacks cannot reliably propagate Python exceptions.
                rejected = exc
                return None

        # ReadyOnce and ResumeReady already use RememberRound. ClickReady and
        # ConfirmReady must check it again on the actual input frame.
        options = dict(override or {})
        if not waiting:
            for name, anchors in (("Battle.ClickReady", ["Rest.Active", "Prep.ReadyText"]),
                                  ("Battle.ConfirmReady", ["Battle.ReadyPrompt"])):
                options[name] = dict(options.get(name, {}), recognition="And",
                                     all_of=[*anchors, "Battle.RememberRound"])
        if joint:
            desktop_ready.require_proof(options)
        if joint or waiting:
            _ready_navigation(session, options, waiting=waiting)
        nav.analyze = check
        try:
            if joint:
                if entry == "Battle.ReadyBattle" and diagnostic is not None:
                    import desktop_pc_settle
                    if not override and getattr(tasker, "context", None) is None:
                        ordered = desktop_pc_settle.order_checks(session, options)
                    settle = desktop_pc_settle.prepare(session, options, expected, mode)
                    if settle is not None:
                        diagnostic.settle = settle.data
                with inputs.watch(tasker, lambda: before_input(3), perf_counter) as dispatch:
                    if diagnostic is not None:
                        diagnostic.dispatch = dispatch
                        diagnostic.started = True
                    result = task(tasker, entry, options)
                    if diagnostic is not None:
                        diagnostic.result = result
            else:
                result = task(tasker, entry, options)
            if rejected is not None:
                raise rejected
            if waiting:
                guard()
                if closed:
                    panel_clock.check()
                from desktop_draft import record_draft_exit
                record_draft_exit(owner, expected, result)
                pending = getattr(owner, "_desktop_first_prep", None)
                if (next_prep is not None or pending is not None) and result.finished("Scene.BattleExit"):
                    # An intervening preparation cutoff may bypass the shop.
                    owner._desktop_first_prep = None
                    owner._desktop_after_battle = next_prep
            if joint:
                guard()
                receipt = desktop_ready.receipt(flow, result, proof, expected)
                if dispatch is not None:
                    dispatch.finish(result, receipt)
                if settle is not None:
                    if dispatch is None or not dispatch.presses:
                        raise RuntimeError("无法核实本次就绪输入")
                    settle.consumed = True
                    settle.check(session)
                    receipt["pcSettle"] = dict(settle.data)
                check_terminal()
                if prompt_gap is not None:
                    if receipt.get("confirmedPrompt") is not True or len(receipt.get("inputChecks", ())) != 2:
                        raise RuntimeError("就绪确认缺少本次输入回执")
                    receipt.update(promptSource="verifiedBackdrop", promptGapMs=prompt_gap)
                session.desktop_ready_deadline = deadline
                session.desktop_ready_proof = receipt
            return result
        finally:
            if settle is not None:
                settle.close()
            nav.analyze = analyze

    run._desktop_round_guard = True
    flow.run_task = run


def install(guard):
    from harness.core.execution import SaleNotSent
    from harness.screen import flow, live_bridge
    from harness.screen.board.layout import LayoutUnverified
    _install(live_bridge, guard, LayoutUnverified, SaleNotSent)
    _install_ready(flow, guard)
