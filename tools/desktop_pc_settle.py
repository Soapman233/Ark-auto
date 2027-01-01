"""PC joint Ready timing and task-local native checks for PC and ADB.

Only the initial no-op of Battle.ReadyBattle can use elapsed input time.
The independent check ordering never changes an action, timeout or target.
"""
from functools import wraps
from hashlib import sha256
import json
from threading import get_ident
from time import perf_counter_ns

ENTRY = "Battle.ReadyBattle"
DELAY_MS = 800
_NS = 1_000_000
_EDGES = {"touch_down", "touch_move", "touch_up", "key_down", "key_up"}
_OTHER = {"click", "swipe", "click_key", "input_text", "scroll",
          "relative_move", "inactive", "connect", "start_app", "stop_app"}

# Native PC keyboard resource. Include the parent Ors, the two Ands and all
# their children, including both alternatives under Screen.PrepHud. A dynamic
# ROI, changed template/regex or different branch order requires a new replay.
_PROFILE = ("Screen.Scene", "Screen.CommandDetails", "Screen.PrepHud", "Rest.Text",
            "Prep.ReadyText", "Screen.ShopFundsNotice", "Command.Panel", "Command.View",
            "Command.Title", "Scene.Obstruction", "Shop.Expanded", "Shop.RefreshText",
            "Shop.CollapseText", "Shop.ConfirmLevelText")
_PC_HASH = "a38f52fb1ab981861c8c0c1f19cbb0f39158fbe2a9cd8586d040ae8258f4e781"
_TIMER_HASH = "eb1a0b34f63c0f90cee8dc4df99199cbb87be3fe08f458fcd3e3722384558d6d"
_ADB_PROFILE = _PROFILE + ("Scene.DirectionPicker", "Board.FacingCancelIcon")
_ADB_HASH = "323c177f51ec847e53f93c2ca96c4bcfb54be0548fab19066b4981aafa953d68"
_DIRECTION = ("Scene.DirectionPicker", "Board.FacingCancelIcon", "Rest.Text")
_PC_DIRECTION = "87155d3cc2a3c8dc2fc48c2117dc1dfb3e1d9055bcd17a81abbf896bbf90730f"


def order_checks(session, options):
    """For this top-level Ready task only, test the rare popup before its background."""
    tracker = getattr(session, "desktop_pc_inputs", None)
    adb = tracker is None
    names = _ADB_PROFILE if adb else _PROFILE
    if (not adb and type(tracker) is not _Inputs) or any(name in options for name in _ADB_PROFILE):
        return False
    try:
        live = session.desktop_wait_owner
        if (session is not live.tasker.screen_recognizers or session.desktop_dispatch_required is not True
                or live.req["mode"] != "joint"):
            return False
        if adb:
            if (live.guard.pc is not False or live.req["device"] != "adb"
                    or getattr(session, "desktop_pc_controller", None) is not None):
                return False
        elif (live is not tracker.live or live.guard.pc is not True or live.req["device"] != "pc"
              or live.controller is not tracker.controller or session.desktop_pc_controller is not live.controller):
            return False
        profile = {}
        for name in names:
            raw = session.resource.get_node_data(name)
            profile[name] = {key: raw[key] for key in ("enabled", "inverse", "recognition")}
        data = json.dumps(profile, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        branches = profile["Scene.Obstruction"]["recognition"]["param"]["any_of"]
        digest = sha256(data).hexdigest()
        if adb:
            if digest != _ADB_HASH:
                return False
        else:
            import desktop_pc_timer as timer
            if timer._profile(session.resource, _DIRECTION)[1] != _PC_DIRECTION:
                return False
            if digest != _PC_HASH and (
                    branches[2] != timer.GUARD or any(name in options for name in timer.TIMER_PROFILE)
                    or timer._profile(session.resource, _PROFILE + timer.TIMER_PROFILE)[1] != _TIMER_HASH):
                return False
    except (AttributeError, IndexError, KeyError, RuntimeError, TypeError, ValueError):
        return False
    # With no command panel, Screen.Scene still reads the adjacent PrepHud.
    # Keep each And's original box source and all eight obstructions.
    options["Screen.CommandDetails"] = dict(all_of=["Command.Panel", "Screen.PrepHud"], box_index=1)
    confirm = dict(recognition="And", all_of=["Shop.ConfirmLevelText", "Shop.Expanded"], box_index=1)
    options["Scene.Obstruction"] = dict(any_of=[*branches[:-1], confirm])
    # Rest.Text is also read by Rest.Active and the board check. This
    # independent veto needs it only when the cancel icon is present.
    options["Scene.DirectionPicker"] = dict(all_of=["Board.FacingCancelIcon", "Rest.Text"], box_index=1)
    return True


# In these two active pipelines, ReadyOnce and ClickReady both require
# Rest.Active -> Prep.ReadyText -> RememberRound, in a single native And.
# BoardVisible is precisely And(Shop.ExpandText, Screen.PrepHud).
_HUD_PROFILE = ("Rest.Active", "Battle.RememberRound", "Battle.ReadyOnce", "Battle.ClickReady",
                "Screen.Scene", "Screen.PrepHud", "Rest.Text", "Prep.ReadyText", "Screen.ShopFundsNotice",
                "Shop.Expanded", "Shop.RefreshText", "Shop.CollapseText", "Scene.BoardVisible", "Shop.ExpandText")
_HUD_HASHES = ("6ae004d605e54756c540df7b9a2513f99ae75fb4a6bca9f02d41733cfde75bf3",
               "52a868609a86cf8d7278bf11aa6bf45af39b5a35efcbbaab3b75cd9e42794f16")


def _identity(context, argv, node):
    """A task can capture identical pixels twice. Bind the exact recognition step as well."""
    from desktop_pc_timer import _profile
    try:
        task = argv.task_detail
        handle = context._handle
        resource = context.tasker.resource.hash
        step = context.get_hit_count("Battle.ReadyOnce")
        clicks = context.get_hit_count("Battle.ClickReady")
        image = argv.image
        if (task.entry != ENTRY or type(task.task_id) is not int or task.task_id <= 0
                or argv.node_name != node or argv.custom_recognition_name != "ArkNavigation"
                or type(handle) is not int or handle <= 0 or not isinstance(resource, str) or not resource
                or type(step) is not int or step not in (0, 1) or type(clicks) is not int or clicks
                or image.shape != (720, 1280, 3) or image.dtype.name != "uint8"):
            return None
        digest = _profile(context, _HUD_PROFILE)[1]
        if digest in _HUD_HASHES:
            return get_ident(), handle, task.task_id, step, resource, digest, image.tobytes()
    except (AttributeError, IndexError, KeyError, RuntimeError, TypeError, ValueError):
        return None


class _PrepReads:
    """Observe the original navigation callback without changing its reads or the shared context."""
    def __init__(self, context, image):
        self.context, self.image, self.reads = context, image, []

    def __getattr__(self, name):
        return getattr(self.context, name)

    def run_recognition(self, name, image, *args, **kwargs):
        result = self.context.run_recognition(name, image, *args, **kwargs)
        known = name in ("Rest.Text", "Screen.Scene") and getattr(result, "name", None) == name
        self.reads.append(result if known and image is self.image and not args and not kwargs else None)
        return result

    def run_recognition_direct(self, kind, params, image, *args, **kwargs):
        result = self.context.run_recognition_direct(kind, params, image, *args, **kwargs)
        # ladder_vision may use an Or of named scene references. Never rely
        # on an inline recognition that just happens to carry the same name.
        refs = getattr(params, "any_of", None)
        known = (str(kind) == "Or" and isinstance(refs, list) and all(type(s) is str for s in refs)
                 and refs.count("Screen.PrepHud") == 1)
        self.reads.append(result if known and image is self.image and not args and not kwargs else None)
        return result


def observe_prep(analyze, context, argv):
    """Retain no recognition, image buffer or native object after Rest.Active."""
    key = _identity(context, argv, "Rest.Active")
    if key is None:
        return analyze(context, argv), None
    probe = _PrepReads(context, argv.image)
    result = analyze(probe, argv)
    try:
        from ladder_vision import _prep_labels
        rest, scene = probe.reads
        pause, ready = _prep_labels(scene, "Screen.Scene")
        if (result == (0, 0, 1, 1) and rest.name == pause.name == "Rest.Text" and rest.hit is True
                and str(rest.algorithm) == "OCR" and rest.raw_detail == pause.raw_detail
                and ready.name == "Prep.ReadyText" and rest.reco_id > 0 and scene.reco_id > 0
                and all(leaf.reco_id > 0 and leaf.raw_detail["best"]["score"] >= .95
                        for leaf in (pause, ready))
                and key[-1] == argv.image.tobytes()):
            return result, key
    except (AttributeError, IndexError, KeyError, RuntimeError, TypeError, ValueError):
        pass
    return result, None


def board_visible(hud, argv, prior):
    if (prior is not None and hud.image is argv.image
            and prior == _identity(hud.context, argv, "Battle.RememberRound")):
        return hud.hit("Shop.ExpandText")
    return hud.hit("Scene.BoardVisible")


def _segment(live):
    from desktop_phase_watch import segment
    state = getattr(live, "state", None)
    if (state is None or getattr(state, "reconnecting", False)
            or type(getattr(state, "game", None)) is not int or state.game < 0
            or type(getattr(state, "round", None)) is not int or not 1 <= state.round <= 15):
        return None
    return segment(live)


class _Inputs:
    """One per WindowInput. A changed, failed or overlapping call loses credit."""
    def __init__(self, controller):
        self.controller = controller
        self.generation = 0
        self.active = self.last = self.pending = None
        self.hooks = {}
        for name in sorted(_EDGES | _OTHER):
            method = getattr(controller, name, None)
            if callable(method):
                self.hooks[name] = self._hook(name, method)

    def _hook(self, name, method):
        @wraps(method)
        def wrapped(*args, **kwargs):
            self.generation += 1
            generation, pending = self.generation, self.pending
            self.last = self.pending = None
            if name not in _EDGES or not args or type(args[0]) is not int:
                # A native swipe or click can call the individual edges on
                # this same instance. An outer failure invalidates them too.
                ok = False
                try:
                    ok = method(*args, **kwargs)
                    return ok
                finally:
                    if ok is not True or name not in ("swipe","click"):
                        self.last = self.pending = None
            kind, edge = name.split("_")
            token = kind, args[0]
            segment = _segment(self.live)
            ok = method(*args, **kwargs)
            if generation == self.generation and ok is True and segment and segment == _segment(self.live):
                if edge == "down":
                    if pending is None and ((kind == "key" and not self.controller.held)
                            or token == ("touch", 0) and self.controller.held == {0}):
                        self.pending = (token, segment)
                elif edge == "move":
                    if pending == (token, segment) and self.controller.held == {0}:
                        self.pending = pending
                elif pending == (token, segment) and not self.controller.held:
                    self.last = (segment, perf_counter_ns(), kind)
            return ok
        return wrapped

    def capture(self):
        plan = self.active
        if plan is None or plan.attempted:
            return self.original_capture()
        # Never let a retry substitute for a failed first capture. Measure the
        # start, but publish the timestamp only after receiving actual pixels.
        plan.attempted = True
        start = perf_counter_ns()
        frame = self.original_capture()
        if (getattr(frame, "size", 0) and self.active is plan
                and self.last is plan.release):
            plan.first = start
            plan.data["firstCaptureMs"] = (start-plan.started)//_NS
        return frame


def install(live):
    """Attach only to the current, already connected PC controller."""
    session = live.tasker.screen_recognizers
    controller = live.controller
    if (getattr(session, "desktop_pc_controller", None) is not controller
            or not isinstance(getattr(controller, "held", None), set)
            or getattr(live.guard, "pc", False) is not True
            or (live.req.get("mode"), live.req.get("device")) != ("joint", "pc")):
        return
    tracker = getattr(controller, "_desktop_inputs", None)
    if tracker is None:
        tracker = _Inputs(controller)
        if not _EDGES.issubset(tracker.hooks) or not callable(getattr(controller, "screencap", None)):
            return
        tracker.original_capture = controller.screencap
        tracker.hooks["screencap"] = tracker.capture
        for name, method in tracker.hooks.items():
            setattr(controller, name, method)
        controller._desktop_inputs = tracker
    if type(tracker) is not _Inputs:
        return
    if tracker.active is not None:
        raise RuntimeError("就绪取图尚未完成，不能更换控制器")
    tracker.generation += 1
    tracker.live, tracker.pending, tracker.last = live, None, None
    session.desktop_pc_inputs = tracker


class _Wait:
    def __init__(self, tracker, release, now, age):
        self.tracker, self.release, self.started = tracker, release, now
        self.first = None
        self.attempted = self.consumed = False
        self.data = dict(input=release[2], priorMs=age, postDelayMs=max(0, DELAY_MS-age))

    def check(self, session):
        t = self.tracker
        if (self.first is None or t.active is not self
                or session.desktop_pc_controller is not t.controller
                or session.desktop_pc_inputs is not t or t.live is not session.desktop_wait_owner
                or t.live.controller is not t.controller or t.live.tasker.screen_recognizers is not session
                or _segment(t.live) != self.release[0]
                or not self.consumed and t.last is not self.release):
            raise RuntimeError("就绪前输入或取图状态已变化，已停止提交")
        if (not valid(self.data) or self.data["firstCaptureMs"] != (self.first-self.started)//_NS):
            raise RuntimeError("未核实上次操作结束后的等待时间，已停止提交")

    def close(self):
        if self.tracker.active is self:
            self.tracker.active = None


def valid(record):
    if (type(record) is not dict or set(record) != {"input","priorMs","postDelayMs","firstCaptureMs"}
            or record["input"] not in ("touch","key")
            or any(type(record[k]) is not int for k in ("priorMs","postDelayMs","firstCaptureMs"))):
        return False
    prior, delay = record["priorMs"], record["postDelayMs"]
    return (0 < prior <= 215000 and delay == max(0, DELAY_MS-prior)
            and delay <= record["firstCaptureMs"] <= 215000)


def prepare(session, options, rnd, mode):
    """Keep the resource default on a first request or any uncertain binding."""
    t = getattr(session, "desktop_pc_inputs", None)
    if type(t) is not _Inputs or t.last is None or t.active is not None or ENTRY in options:
        return None
    live, ctrl, release = t.live, t.controller, t.last
    observed = getattr(live, "observed", None) or {}
    if not isinstance(observed, dict) or not all(isinstance(observed.get(k), dict)
                                                 for k in ("config", "match", "self")):
        return None
    if (session is not live.tasker.screen_recognizers or session.desktop_pc_controller is not ctrl
            or getattr(session, "desktop_wait_owner", None) is not live or live.controller is not ctrl
            or getattr(session,"desktop_dispatch_required",False) is not True
            or live.guard.pc is not True or live.req.get("device") != "pc" or live.req.get("mode") != "joint"
            or ctrl.held or any(getattr(ctrl,n,None) is not hook for n,hook in t.hooks.items())
            or _segment(live) != release[0] or live.state.round != rnd or live.state.mode_id != mode
            or not getattr(live.state, "stage_id", None) or getattr(live.state, "clock_round", None) != rnd
            or (getattr(live, "facts", None) or {}).get("screen") != "preparation"
            or observed["config"].get("modeId") != mode
            or observed["match"].get("stageId") != live.state.stage_id
            or type(observed["match"].get("round")) is not int or observed["match"]["round"] != rnd
            or observed["self"].get("canReady") is not True):
        return None
    node = session.resource.get_node_data(ENTRY) or {}
    if ((node.get("action") or {}).get("type") != "DoNothing" or node.get("post_delay") != DELAY_MS
            or node.get("pre_delay") != 0 or node.get("repeat") != 1):
        return None
    now = perf_counter_ns()
    age = (now-release[1])//_NS
    if not 0 < age <= 215000 or t.last is not release:
        return None
    plan = _Wait(t, release, now, age)
    t.active = plan
    options[ENTRY] = dict(post_delay=plan.data["postDelayMs"])
    return plan
