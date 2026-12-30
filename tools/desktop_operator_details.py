"""At most one verified close of deployed operator details per joint round."""
import json
from math import isfinite
from time import perf_counter


CLOSE = "Scene.CloseOperator"
ENTRY, BEFORE, GATE, AFTER = ("Desktop.AttachOperator" + part for part in ("", "Before", "Gate", "After"))
MANUAL = "请手动关闭干员详情，回到本局整备页后重新检测。"


def _requested(live):
    req, facts = live.req, live.facts
    current = facts.get("start") == "current"
    if (req.get("mode") != "joint" or req.get("start") not in (None, "", "attach", "jointBriefing")
            or req.get("device") not in ("adb", "pc") or (req["device"] == "pc") != live.guard.pc
            or not req.get("token") or not req.get("session")
            or live.a.start != "attach" or not live.a.multi or live.mode != "auto"
            or facts.get("start") not in ("attach", "current") or facts.get("screen") != "operatorDetails"
            or facts.get("multi") is not True or getattr(live, "_briefing_armed", False)
            or getattr(live, "stop_event", None) is not None and live.stop_event.is_set()
            or not current and (facts.get("hasCheckpoint") or req.get("start") == "jointBriefing")
            or any(facts.get(k) for k in ("reconnecting", "limit", "opening", "loop", "confirm",
                                           "rewardVisible", "rewardPending", "equipmentReward", "levelPreview"))
            or any(getattr(live, k, None) is not None for k in (
                "_shop_rescan", "_shop_refresh", "_desktop_draft", "_draft_binding",
                "_supply_pending", "_supply_selection", "_tactic_pending",
                "_desktop_first_prep", "_desktop_after_battle", "_joint_reward_chain", "_desktop_reward"))
            or getattr(live.state, "reconnecting", False) or getattr(live.state, "shop_level_uncertain", False)
            or any(getattr(live.state, k, None) is not None for k in (
                "pending_action", "pending_opening", "pending_equipment_reward", "pending_upgrade_round",
                "pending_mimic_recruit", "layout_step", "layout_before", "end_round"))
            or req.get("modeId") not in live.multi_modes or not req.get("commander")):
        return None
    if current:
        s = live.state
        if (getattr(live, "clock", None) is None or s.mode_id != req["modeId"] or s.band_id != req["commander"]
                or not s.stage_id or req.get("stageId") not in (None, "", s.stage_id)
                or type(s.round) is not int or not 1 <= s.round <= 15
                or type(s.clock_round) is not int or s.clock_round != s.round
                or getattr(live, "_ready_attempt", None) == (s.game, s.round)):
            return None
        deadline = live.prep_deadline()
        if type(deadline) not in (int, float) or not isfinite(deadline) or deadline - perf_counter() <= 5:
            return None
        return (s.mode_id, s.round, s.stage_id, s.band_id, req["device"], req["token"], req["session"],
                s.game, getattr(live, "_desktop_ready_epoch", 0))
    if type(req.get("round")) is not int or not 1 <= req["round"] <= 15 or not req.get("stageId"):
        return None
    return tuple(req[k] for k in ("modeId", "round", "stageId", "commander", "device", "token", "session"))


def _native(node):
    """Bind to the installed single close action. Never use a generic panel handler."""
    action, pattern = node.get("action") or {}, node.get("recognition") or {}
    params = action.get("param") or {}
    return (node.get("enabled") is True and not node.get("inverse") and node.get("repeat") == 1
            and not node.get("next") and not node.get("on_error") and not node.get("pre_delay")
            and action.get("type") == "Click" and params.get("target") == [1030, 70, 1, 1]
            and params.get("target_offset") == [0, 0, 0, 0] and pattern.get("type") == "And"
            and (pattern.get("param") or {}).get("all_of") == ["Rest.Text", "Screen.OperatorDetailsVisible"])


def _evidence(live, frame, expected, *, closed):
    from desktop_hud import _commander
    from harness.screen.native import STAGE_MARKERS
    from harness.screen.read import clean
    from harness.screen.state import screen_snapshot

    def text(node):
        rows = frame.rows(node)
        if len(rows) != 1 or not rows[0].score >= .95:
            return ""
        if node == "Round.Number" and live.guard.pc:
            return clean(frame.text(node, min_score=.95))
        return clean(rows[0].text)

    def number(node):
        value = text(node)
        return int(value) if value.isascii() and value.isdecimal() else None

    if frame.image.shape != (720, 1280, 3):
        return None
    snap = screen_snapshot(frame)
    if (snap["screen"] != ("preparation" if closed else "operatorDetails")
            or not frame.hit("Rest.Text") or not frame.hit("Prep.ReadyText")
            or any(frame.hit(k) for k in ("Recovery.Notice", "Board.FacingCancelIcon", "Screen.MatchInfoPanel",
                                           "Scene.EquipmentFull", "Shop.ConfirmLevelText", "Battle.ReadyPrompt"))):
        return None
    # operatorDetails deliberately clears snapshot.round and canReady. Read
    # the original HUD on this frame, with no stage or mode hints.
    mode_id, rnd, stage, band = expected[:4]
    modes = live.reader.modes.get(text("Screen.Mode"), ())
    if len(modes) != 1 or modes[0][0] != mode_id or text("Round.Number") != f"回合{rnd}":
        return None
    mode = modes[0][1]
    stages = mode.get("stages") or []
    hits = [(key, getattr(frame.node(node), "hit", None)) for key, node in STAGE_MARKERS]
    found = [key for key, hit in hits if hit]
    # Standard has exactly one legal stage and no distinct M01 marker.
    if (not hits or any(hit is None for _, hit in hits) or stage not in stages
            or not (found == [stage] or (not found and stages == [stage]))
            or _commander(frame, live.guard.pc) != band):
        return None
    seconds, life, funds = number("Screen.PrepSeconds"), number("Screen.Life"), number("Screen.Funds")
    limit = mode.get("rounds", {}).get(str(rnd), {}).get("prepTime")
    if not life or funds is None or not seconds or not limit or not 5 < seconds <= limit:
        return None
    name = None
    if closed:
        if snap.get("round") != rnd or snap.get("canReady") is not True or frame.hit("Screen.OperatorDetailsVisible"):
            return None
    else:
        name = text("Board.CarriedName")
        if (not name or not any(kind == "chess" for kind, *_ in live.reader.shop_names.get(name, ()))
                or frame.hit("Shop.Expanded") or not frame.hit("Withdraw.Icon") or not frame.hit("HandSale.Button")):
            return None
    return dict(seconds=seconds, life=life, funds=funds, name=name)


class _Check:
    def __init__(self, live, expected):
        self.live, self.expected = live, expected
        self.start = self.capture = perf_counter()
        self.deadline = float("inf")
        if live.facts.get("start") == "attach" and getattr(live, "_pc_probe_deadline", None) is not None:
            self.deadline = live._pc_probe_deadline
        self.frames = []
        self.rejected = False

    def analyze(self, context, argv):
        from harness.screen.native import Frame
        if self.rejected:
            return None
        # The callback may be polled again. A rejected frame ends permission
        # to click, including if a later frame appears valid.
        self.rejected = True
        self.live.guard.check()
        step = json.loads(argv.custom_recognition_param)
        if (len(self.frames) >= 3 or step != (BEFORE, GATE, AFTER)[len(self.frames)]
                or _requested(self.live) != self.expected):
            return None
        proof = _evidence(self.live, Frame(context, argv.image), self.expected, closed=step == AFTER)
        if not proof:
            return None
        if self.frames:
            previous = self.frames[-1]
            if (proof["seconds"] > previous["seconds"] or proof["life"] != previous["life"]
                    or proof["funds"] != previous["funds"] or (step == GATE and proof["name"] != previous["name"])):
                return None
        self.live.guard.check()
        # Every capture started after the previous check. Charge OCR and
        # navigation to the earliest bound even if a later HUD stalls.
        self.deadline = min(self.deadline, self.capture + proof["seconds"])
        self.capture = perf_counter()
        if (self.capture - self.start > (5 if step == AFTER else 3)
                or self.deadline - self.capture <= 5 or _requested(self.live) != self.expected):
            return None
        self.frames.append(proof)
        self.rejected = False
        return (0, 0, 1, 1)


def _run(live, check):
    from harness.screen.session import run, task_recognition

    def read(name, **extra):
        return dict(recognition="Custom", custom_recognition="ArkNavigation", custom_recognition_param=name,
                    action="DoNothing", pre_delay=0, post_delay=0, max_hit=1, **extra)

    nodes = {
        ENTRY: dict(next=[BEFORE], pre_delay=0, post_delay=0, timeout=1000),
        BEFORE: read(BEFORE, next=[CLOSE], timeout=1200),
        GATE: read(GATE),
        CLOSE: dict(recognition="And", all_of=["Rest.Text", "Screen.OperatorDetailsVisible", GATE],
                    next=[AFTER], timeout=1200, max_hit=1),
        AFTER: read(AFTER),
    }
    with task_recognition(live.tasker, "ArkNavigation", check):
        return run(live.tasker, ENTRY, nodes)


def recover(live):
    """A skipped attempt allows a passive re-read. An ambiguous click is terminal."""
    live.guard.check()
    expected = _requested(live)
    if not expected or getattr(live, "_operator_attempted", None) == expected[:2]:
        return False
    session = live.tasker.screen_recognizers
    if session.pending_facing or not _native(session.resource.get_node_data(CLOSE) or {}):
        return False
    live._operator_attempted = expected[:2]
    check = _Check(live, expected)
    job = _run(live, check)
    live.guard.check()
    clicks = [n for n in job.nodes if n.action and getattr(n.action.action, "value", n.action.action) == "Click"]
    if not clicks and len(check.frames) < 2:
        return False
    if (check.rejected or len(check.frames) != 3 or not job.finished(AFTER)
            or _requested(live) != expected or not isfinite(check.deadline) or check.deadline - perf_counter() <= 5
            or job.names != [ENTRY, BEFORE, CLOSE, AFTER] or len(clicks) != 1
            or clicks[0].name != CLOSE or not clicks[0].completed or not clicks[0].action.success):
        raise ValueError("干员详情关闭结果未核实，未重复操作。" + MANUAL)
    live._operator_deadline = check.deadline
    live.report.write("running", "已关闭干员详情，正在复核本局整备页",
                      operatorRecovery=dict(round=expected[1], modeId=expected[0], stageId=expected[2],
                                            commander=expected[3], clicks=1, seconds=[p["seconds"] for p in check.frames]))
    return True
