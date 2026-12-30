"""Distinguish a new round's blank HUD from a submitted MuMu Ready.

Call immediately after Live.io_snapshot, before Live.Battle can advance
state.round. This probe can observe only. It never submits or retries Ready.
"""
from math import isfinite
from threading import get_ident
from time import perf_counter

MODE = "mode_multi_funny"
STAGE = "act3autochess_m01"
MAX_SECONDS = 4
UNKNOWN = "多人等待画面未核实，已停止接管，请检查本轮就绪状态"
BREAKS = frozenset(("disconnect","reconnect","manual takeover","operator observed roster",
                    "match resumed","match reattached","interrupted action","prep interrupted",
                    "ready unverified","prep cutoff","deployment unverified","stop","match end",
                    "unresolved mimic recruit"))


def is_break(row):
    result = row.get("result")
    screens = ("disconnect","leaveConfirm","abandonConfirm")
    return (row.get("decision") in BREAKS or row.get("screen") in screens
            or isinstance(result,dict) and result.get("screen") in screens)


def invalidate_scan(owner):
    owner._scan_check = owner._scan_identity = owner._failed_scan = None
    if getattr(owner,"facts",None) is not None:
        owner.facts["readyBeforeScan"] = False


def segment(owner):
    s = owner.state
    return (getattr(owner,"_desktop_ready_epoch",0),s.game,getattr(s,"mode_id",None),
            getattr(s,"stage_id",None),s.round)


def interrupt(owner, row):
    """Invalidate credit, never the one-attempt lock for this game and round."""
    owner._desktop_ready_epoch = getattr(owner,"_desktop_ready_epoch",0) + 1
    owner._desktop_verified_ready = owner._desktop_recovered_battle = None
    invalidate_scan(owner)
    if row.get("decision") != "reconnect":
        return
    s = owner.state
    after = (row.get("result") or {}).get("after")
    if (isinstance(after, dict) and after.get("screen") == "battle"
            and type(after.get("round")) is int and after["round"] == row.get("round") == s.round
            and not s.reconnecting):
        # A recovered battle can only wait. It never merits a Ready receipt.
        owner._desktop_recovered_battle = segment(owner)


def before_phase(owner):
    """Live.io_phase writes state.round before waiting. Validate its source first."""
    if (owner.facts.get("screen") not in ("battle","readyWaiting","settlement")
            or not _current_joint(owner)):
        return
    owner.guard.check()
    if getattr(owner.state,"stage_id",None) != STAGE:
        raise RuntimeError("多人地图与当前模拟不一致，已停止接管，请核对地图和回合")
    s, snap = owner.state, owner._observation
    screen = owner.facts["screen"]
    rnd = snap.get("round")
    if (s.reconnecting or screen != snap.get("screen") or type(s.round) is not int
            or not 1 <= s.round <= 15 or owner.clock is None
            or rnd is not None and (type(rnd) is not int or rnd != s.round)):
        raise RuntimeError("多人战斗回合与本轮不一致，未改写回合，请手动核对")
    if screen == "settlement":
        return
    own = (getattr(owner,"_ready_attempt",None) == (s.game,s.round)
           and getattr(owner,"_desktop_verified_ready",None) == (s.game,s.mode_id,s.round))
    leader = (screen == "battle" and snap.get("leaderBattle") is True
              and s.round == getattr(owner.gd,"boss_round",None) and own)
    recovered = screen == "battle" and getattr(owner,"_desktop_recovered_battle",None) == segment(owner)
    if (rnd is None and not leader or not (own or recovered) or snap.get("canReady") is not False
            or s.pending_action is not None or getattr(s,"pending_mimic_recruit",None) is not None
            or any(getattr(owner,k,None) is not None for k in
                   ("_desktop_first_prep","_desktop_after_battle","_draft_binding","_tactic_pending","_supply_pending"))):
        raise RuntimeError(UNKNOWN)


def _current_joint(owner):
    req, facts = owner.req, owner.facts
    return (facts.get("start") == "current"
            and facts.get("multi") is True and owner.a.multi and not owner.guard.pc
            and req.get("device") == "adb" and req.get("token") == "127.0.0.1:16384"
            and req.get("mode") == "joint" and owner.state.mode_id == MODE)


def _scope(owner):
    return owner.facts.get("screen") == "readyWaiting" and _current_joint(owner)


def _identity(owner):
    s, snap = owner.state, owner._observation
    rnd = snap.get("round")
    if (not _scope(owner) or s.stage_id != STAGE or owner.clock is None
            or snap.get("screen") != "readyWaiting" or snap.get("canReady") is not False
            or type(rnd) is not int or type(s.round) is not int or not 1 <= s.round <= rnd <= 14
            or rnd > s.round + 1 or s.reconnecting or s.pending_action is not None
            or any(getattr(owner, key, None) is not None for key in
                   ("_desktop_after_battle", "_desktop_first_prep", "_draft_binding",
                    "_supply_pending", "_tactic_pending"))):
        raise RuntimeError(UNKNOWN)
    attempt = getattr(owner, "_ready_attempt", None)
    verified = getattr(owner, "_desktop_verified_ready", None)
    if rnd == s.round:
        if attempt != (s.game, rnd) or verified != (s.game, MODE, rnd):
            raise RuntimeError("本轮没有已核实的多人就绪回执，未进入战斗等待")
    elif (attempt != (s.game, s.round) or verified != (s.game, MODE, s.round)
          or s.clock_round not in (None, s.round, rnd) or s.end_round is not None):
        raise RuntimeError(UNKNOWN)
    return s.game, s.round, rnd, attempt, verified


_SCENE = "Screen.Scene"
_BOND = "Screen.BondPanel"
_DETAIL = "Screen.OperatorDetailsVisible"
_DIRECTION = "Scene.DirectionPicker"
_ICON = "Board.FacingCancelIcon"
_NODES = (_SCENE, _BOND, _DETAIL, _ICON)


def _task(ctx):
    return ctx.get_task_job().job_id, ctx.tasker.resource.hash


def _bind_probe(frame, rnd, *, unsent=False):
    """Only a new worker Frame, before screen_snapshot has run any recognizer."""
    import desktop_shop_gate as gate
    try:
        hook = frame.node._ladder_hook
        image = frame.image
        if (type(rnd) is not int or not (1 if unsent else 2) <= rnd <= 14 or frame.results
                or hasattr(frame, "_ladder_vision") or image.shape != (720, 1280, 3)
                or image.dtype.name != "uint8" or not image.flags.c_contiguous):
            return None
        task = _task(frame.context)
        if type(task[0]) is not int or task[0] <= 0 or not isinstance(task[1], str) or not task[1]:
            return None
        profile = gate.active(frame.context)
        if profile:
            return frame.context, image, frame.results, get_ident(), hook.cache(frame), profile, task, unsent
    except gate.ERRORS:
        pass
    return None


def _witnesses(frame, binding, snap):
    if binding and snap.get("screen") == "preparation" and snap.get("canReady") is True:
        return tuple(frame.results.get(name) for name in _NODES)
    if (binding and not binding[-1] and snap.get("screen") == "readyWaiting"
            and snap.get("canReady") is False and getattr(frame.results.get(_SCENE), "hit", None) is False):
        return tuple(frame.results.get(name) for name in _NODES)


def _no_picker(icon, profile):
    """DirectionPicker requires this exact icon. A partial template run is inconclusive."""
    import desktop_shop_gate as gate
    direction = profile[_DIRECTION]["recognition"]
    if (direction["type"] != "And" or direction["param"]["all_of"] != ["Rest.Text", _ICON]
            or icon.hit is not False or not gate.complete(icon, _ICON, profile)):
        return False
    params = profile[_ICON]["recognition"]["param"]
    threshold, = params["threshold"]
    matches = icon.raw_detail["all"]
    return (len(matches) == len(icon.all_results) == len(params["template"]) == 2
            and all(type(row["score"]) in (float, int) and 0 <= row["score"] < threshold
                    and row["score"] == match.score and row["box"] == list(match.box)
                    for row, match in zip(matches, icon.all_results)))


def _scene_trace(scene, names):
    """Require the expected ordered native children and their actual receipts."""
    import desktop_shop_gate as gate
    children = gate.children(scene)
    raw = scene.raw_detail
    return (str(scene.algorithm) == "Or" and names and len(raw) == len(children) == len(names)
            and all(row["name"] == child.name == name and row["reco_id"] == child.reco_id
                    and row["algorithm"] == str(child.algorithm)
                    and row["box"] == (list(child.box) if child.box is not None else None)
                    and child.hit is (scene.hit if index == len(names)-1 else False)
                    for index, (child, row, name) in enumerate(zip(children, raw, names))))


def _probe_obstruction(frame, binding, witnesses):
    """Skip only complete misses inside the clone. Leave the original Frame intact."""
    import desktop_shop_gate as gate
    import ladder_vision
    if not binding or not witnesses:
        return frame.hit(gate.O)
    ctx, image, results, tid, memo, profile, task, unsent = binding
    scene, bond, detail, icon = witnesses

    def validate():
        if (get_ident() != tid or frame.context is not ctx or frame.image is not image
                or frame.results is not results or getattr(frame, "_ladder_vision", None) is not memo
                or not memo.matches(frame) or _task(ctx) != task
                or any(results.get(k) is not x for k,x in zip(_NODES,witnesses))):
            raise RuntimeError(UNKNOWN)

    def misses():
        if gate.O in results or not _no_picker(icon, profile):
            return None
        if not unsent and scene.name == _SCENE and scene.hit is False and detail is None:
            # A blank HUD still made screen_snapshot check the facing icon.
            # No operator-detail read was made. Keep it and every other branch.
            names = frame.data(_SCENE)["recognition"]["param"]["any_of"]
            return {_DIRECTION} if _scene_trace(scene, names) else None
        if (not ladder_vision._prep_labels(scene, _SCENE) or detail.hit is not False
                or not gate.complete(detail, _DETAIL, profile)):
            return None
        skip = {_DIRECTION, _DETAIL}
        if unsent:
            return skip
        if (gate.children(scene)[0] is not bond or bond.hit is not False
                or not gate.complete(bond, _BOND, profile)):
            return None
        first = scene.raw_detail[0]
        if (first["name"] != _BOND or first["reco_id"] != bond.reco_id
                or first["algorithm"] != str(bond.algorithm) or first["box"] is not None):
            return None
        if scene.name == _SCENE:
            skip.add(_BOND)
        else:
            # Ladder's one-off Or still ran the two direct snapshot checks.
            # Never reuse its nested bond result. Only accept the known shape.
            names = [_BOND, "Screen.Drag", "Screen.PrepHud"]
            if not _scene_trace(scene, names):
                return None
        return skip

    def reduced():
        skip = misses()
        if not skip:
            return None
        # active() pins all 22 native definitions, including the whole Or.
        heads = profile[gate.O]["recognition"]["param"]["any_of"]
        if heads[:-1] != gate.PREFIX:
            return None
        clone = ctx.clone()
        if clone is ctx or _task(clone) != task or gate.active(clone) != profile:
            return None
        tail = [n for n in heads[:-1] if n not in skip]
        plan = [*tail, dict(recognition="And", all_of=[gate.E, gate.C])]
        result = clone.run_recognition(gate.O, image, {gate.O: dict(any_of=plan)})
        if result is not None and result.hit is True:
            return True
        proof = {**profile, gate.O: {"recognition": {"type": "Or", "param": {"any_of": [*tail, heads[-1]]}}}}
        if (result is not None and result.hit is False and gate.complete(result, gate.O, proof)
                and _task(clone) == task and gate.active(ctx) == profile and misses() == skip):
            return False
        return None

    validate()
    try:
        blocked = reduced()
    except gate.ERRORS:
        blocked = None
    validate()
    return frame.hit(gate.O) if blocked is None else blocked


def _read(frame, rnd):
    from harness.screen.read import integer
    from harness.screen.state import screen_snapshot
    from desktop_recovery import _check_decision, _joint_mode

    binding = _bind_probe(frame, rnd)
    snap = screen_snapshot(frame)
    witnesses = _witnesses(frame, binding, snap)
    _check_decision(frame, snap.get("screen"))
    if (type(snap.get("round")) is not int or snap["round"] != rnd
            or frame.hit("Recovery.Notice") or frame.hit("Result.EndPanel")
            or _probe_obstruction(frame, binding, witnesses) or frame.hit("Battle.ReadyPrompt")):
        raise RuntimeError(UNKNOWN)
    _joint_mode(frame, MODE)
    scene = snap["screen"]
    if scene == "battle" and frame.hit("Battle.InProgress"):
        return snap
    if scene == "readyWaiting" and not frame.hit("Prep.ReadyText"):
        if frame.hit("Battle.MultiReadyWaiting"):
            return snap
        if frame.hit("Rest.Text") and not frame.hit("Battle.CancelReadyText"):
            return None  # The new round label may precede the button by a frame.
    if (scene != "preparation" or snap.get("canReady") is not True
            or not frame.hit("Rest.Text") or not frame.hit("Prep.ReadyText")
            or frame.hit("Battle.CancelReadyText") or frame.stage_id() not in (None, STAGE)):
        raise RuntimeError(UNKNOWN)
    snap["prepSeconds"] = integer(frame.text("Screen.PrepSeconds", min_score=.95))
    return snap


def _fresh(owner, rnd):
    from harness.screen.native import Frame
    from harness.screen.session import run, task_recognition

    class Probe:
        calls = 0
        error = snapshot = None

        def analyze(self, context, argv):
            self.calls += 1
            try:
                self.snapshot = _read(Frame(context, argv.image), rnd)
            except Exception as exc:
                self.error = exc
            return (0, 0, 1, 1)

    check = Probe()
    name = "Desktop.VerifyWaiting"
    node = dict(recognition="Custom", custom_recognition="ArkNavigation",
                custom_recognition_param=name, action="DoNothing", pre_delay=0, post_delay=0, next=[])
    with task_recognition(owner.tasker, "ArkNavigation", check):
        job = run(owner.tasker, name, {name: node})
    if check.error:
        raise check.error
    if check.calls != 1 or not job.finished(name):
        raise RuntimeError(UNKNOWN)
    return check.snapshot


def verify_waiting(owner):
    if not _scope(owner):
        return
    owner.guard.check()
    key = _identity(owner)
    game, old, rnd, _, _ = key
    started = owner._snapshot_at
    s = owner.state
    deadline = s._deadline if s.clock_round == rnd else None

    def check():
        owner.guard.check()
        if (key != _identity(owner) or type(started) not in (int, float)
                or not 0 <= perf_counter() - started <= MAX_SECONDS):
            raise RuntimeError(UNKNOWN)

    first = None
    for index in range(3):
        check()
        snap = _fresh(owner, rnd)
        check()
        if snap is None and index == 0:
            continue
        if not snap or type(snap.get("round")) is not int or snap["round"] != rnd:
            raise RuntimeError(UNKNOWN)
        if rnd == old:
            if snap.get("screen") not in ("battle", "readyWaiting") or snap.get("canReady") is not False:
                raise RuntimeError(UNKNOWN)
            # Only the verified current round may keep Live.Battle's native route.
            return
        seconds = snap.get("prepSeconds")
        limit = owner.gd.mode["rounds"].get(str(rnd), {}).get("prepTime")
        if (snap.get("screen") != "preparation" or snap.get("canReady") is not True
                or type(seconds) is not int or type(limit) is not int or not 3 < seconds <= limit <= 215
                or started + seconds - perf_counter() <= 3 or first is not None and seconds > first):
            raise RuntimeError(UNKNOWN)
        if first is None:
            first = seconds
            continue
        if deadline is not None and (not isfinite(deadline) or deadline - perf_counter() <= 3):
            raise RuntimeError(UNKNOWN)
        # Charge the entire transition to this HUD. Keep the native timer's
        # earlier bound and require PrepLink's normal third read before play.
        owner.start_prep_timer(rnd, started, seconds)
        if (s.clock_round != rnd or s._deadline is None or not isfinite(s._deadline)
                or s._deadline > started + seconds or deadline is not None and s._deadline > deadline):
            raise RuntimeError(UNKNOWN)
        check()
        s.check_prep_time("joint waiting")
        owner._desktop_first_prep = (game, MODE, rnd, seconds)
        owner._observation = snap
        owner.facts["screen"] = "preparation"
        return
    raise RuntimeError(UNKNOWN)
