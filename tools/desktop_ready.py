"""Positive same-task evidence for joint Ready. Never submit a second input."""

PROOF = "desktopJointReady"
TERMINAL = "Battle.ReadySubmitted"
CLICK_TIMEOUT_MS = 1000
PROMPT_MAX_SEC = 2.0
TERMINAL_TIMEOUT_MS = 5500
SIGNALS = ("Battle.MultiReadyWaiting", "Battle.InProgress", "Battle.LeaderActive", "Battle.JointDefense")

# The display ticks in whole seconds. Allow one tick of quantisation and
# another for a delayed repaint. This never extends the action deadline.
HUD_DRIFT_MS = 2000


def consistent_hud(seconds, gap_ms):
    """Only for the two adjacent Ready observations in the same task."""
    return (type(gap_ms) is int and gap_ms > 0 and type(seconds) is list and len(seconds) == 2
            and all(type(n) is int for n in seconds) and 3 < seconds[1] <= seconds[0] <= 215
            and abs((seconds[0]-seconds[1])*1000 - gap_ms) <= HUD_DRIFT_MS)


def backdrop(image):
    """A task-local thumbnail, excluding the central dialog when compared."""
    if getattr(image, "shape", None) != (720, 1280, 3) or image.dtype.name != "uint8":
        return None
    return image[::2, ::2].reshape(36, 10, 64, 10, 3).mean(axis=(1, 3))


def _same_backdrop(previous, current):
    import numpy as np
    if (current is None or len(previous) != 2 or any(p is None for p in previous)
            or np.array_equal(*previous)):
        return False
    # Require a distinctive match independently in mode, round, upper
    # board, left roster and three lower shop/bench regions. Never compare
    # the actual overlay, or let a static border compensate for another area.
    regions = (np.s_[:3, 4:10], np.s_[:3, 21:27], np.s_[:10, 1:25], np.s_[3:10, 25:54],
               np.s_[26:, :25], np.s_[26:, 25:55], np.s_[26:, 55:])
    for ref in previous:
        for region in regions:
            a, b = ref[region], current[region]
            if not (min(a.std(), b.std()) > 8 and np.abs(a-b).mean() <= 10
                    and np.corrcoef(a.ravel(), b.ravel())[0, 1] >= .95):
                return False
    return True


def blurred_prompt(frame, prior, task, dispatch):
    """Additional proof for a PC dialog obscuring both round and mode.

    The caller still requires _own_ready_prompt, live budget, focus, mode
    before and after the dialog, and the normal terminal receipt.
    """
    if (not dispatch or dispatch.error or dispatch.nested or dispatch.presses != 1
            or len(dispatch.records) != 1 or dispatch.pending or dispatch.matched
            or type(task.task_id) is not int or task.task_id != dispatch.task):
        return False
    nodes = [n for n in task.nodes if n.completed]
    record = dispatch.records[0]
    if (len(nodes) < 2 or nodes[-1].name != "Battle.ClickReady"
            or record["taskId"] != task.task_id or record["actionId"] != nodes[-1].action.action_id
            or record["recognitionId"] != nodes[-1].recognition.reco_id
            or not _same_backdrop(prior, backdrop(frame.image))):
        return False
    # A filtered miss is insufficient. Reject any readable title, alternate
    # round or uncertain characters beyond a single low-confidence digit.
    for name, limit in (("Round.Number", .30), ("Screen.Mode", .50)):
        result = frame.node(name)
        if result is None or str(result.algorithm) != "OCR" or len(result.all_results) != 1:
            return False
        row = result.all_results[0]
        if not (0 <= row.score < limit and len(row.text) == 1 and row.text in "0123456789"):
            return False
    for key in ("Recovery.Notice", "Result.EndPanel", *SIGNALS):
        veto = frame.node(key)
        if veto is None or veto.hit is not False:
            return False
    prompt = frame.node("Battle.ReadyPrompt")
    if not prompt or not prompt.hit or str(prompt.algorithm) != "And":
        return False
    children = prompt.best_result.sub_results
    if len(children) != 2:
        return False
    for node, text in zip(children, ("确认准备吗？", "确认")):
        if (not node.hit or len(node.filtered_results) != 1 or node.filtered_results[0].text != text
                or not .95 <= node.filtered_results[0].score <= 1):
            return False
    for roi, text in (([468, 314, 347, 41], "剩余资金将在离开休整期时清空"),
                      ([300, 445, 84, 55], "取消")):
        rows = frame.rows("Screen.Mode", roi=roi, only_rec=False, expected=".*")
        if len(rows) != 1 or rows[0].text != text or not .95 <= rows[0].score <= 1:
            return False
    b, g, r = frame.image[451:495, 1010:1050].mean(axis=(0, 1))
    return bool(r > 100 and r > max(b, g) * 1.6)


def require_proof(options):
    # The native terminal also accepts disconnect, drafts and results. Keep the
    # native boundary as the cheap first check, verify on its exact image.
    native = dict(recognition="Or", any_of=["Scene.ActionBoundary", "Battle.JointDefense"])
    attestation = dict(recognition="Custom", custom_recognition="ArkNavigation",
                       custom_recognition_param=PROOF)
    options[TERMINAL] = dict(recognition="And", all_of=[native, attestation])
    # An existing prompt is not ours. Finish without confirming it.
    options["Battle.ResumeReady"] = dict(action="DoNothing", next=[], post_delay=0)
    for key in ("Battle.ClickReady", "Battle.ConfirmReady"):
        options[key] = dict(options.get(key, {}), timeout=TERMINAL_TIMEOUT_MS,
                            max_hit=1, repeat=1, pre_delay=0)


def _reuse_round(frame, expected):
    """Battle.InProgress ends with a named Round.Number read on this exact Frame."""
    key = "Round.Number"
    try:
        if key in frame.results or type(expected) is not int or not 1 <= expected <= 15:
            return
        battle = frame.results["Battle.InProgress"]
        if (battle.name != "Battle.InProgress" or battle.hit is not True
                or str(battle.algorithm) != "And"):
            return
        badge, number = battle.best_result.sub_results
        _, detail = battle.raw_detail
        if (badge.hit is not True or number.name != key or number.hit is not True
                or str(number.algorithm) != "OCR" or type(number.reco_id) is not int
                or number.reco_id <= 0 or detail["reco_id"] != number.reco_id
                or detail["name"] != key or detail["algorithm"] != "OCR"
                or detail["detail"] != number.raw_detail):
            return
        row, = number.filtered_results
        raw, = number.raw_detail["filtered"]
        if (raw != number.raw_detail["best"] or number.raw_detail["all"] != [raw]
                or row.text != raw["text"] or list(row.box) != raw["box"]
                or row.text != f"回合{expected}" or not .95 <= row.score <= 1
                or not abs(row.score - raw["score"]) <= 1e-6):
            return
        # A named inline OCR with its own ROI is not a reference to this node.
        source = frame.context.get_node_data(battle.name)["recognition"]
        _, ref = source["param"]["all_of"]
        if source["type"] != "And" or ref != key:
            return
        # No result crosses an image, a context or a callback. Frame.text
        # still applies the native OCR type check and the normal parser.
        if frame._ladder_vision.matches(frame):
            frame.results.setdefault(key, number)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
        # Unknown recognition layout or no byte-exact hook: read as before.
        return


def reject_spectator(image, *, wide=False):
    """Negative evidence only, including frames outside the native action boundary."""
    from desktop_spectator import narrow_banner
    if wide or narrow_banner(image):
        raise RuntimeError("就绪后检测到观战画面，未确认本人本轮就绪，勿重复点击")


def observe_boundary(flow, context, argv, expected, *, leader=None, elapsed=None):
    frame = flow.Frame(context, argv.image)
    if frame.hit("Recovery.Notice") or frame.hit("Result.EndPanel"):
        raise RuntimeError("就绪后出现重连或结算，未确认本轮就绪")
    # Battle.Active also accepts a teammate's view. Its banner can coexist
    # with CancelReady or combat even when the return tile is not visible.
    reject_spectator(argv.image, wide=frame.hit("Multi.Spectating"))
    seen = next((name for name in SIGNALS if frame.hit(name)), None)
    if not seen:
        raise RuntimeError("未看到本轮等待队友或作战画面")
    if seen == "Battle.InProgress":
        _reuse_round(frame, expected)
    rnd = flow.integer(frame.text("Round.Number"), r"回合([0-9]+)")
    if rnd is None:
        # The boss HUD replaces Round.Number. Require a very recent same-task
        # Ready click, this round's boss state and a positive live leader timer.
        # receipt() still verifies BOTH pre-click readings and actual input.
        if (seen == "Battle.LeaderActive" and leader is not None and expected in (14, 15)
                and type(elapsed) in (int, float) and 0 < elapsed <= 2.5 and round(elapsed*1000) > 0
                and type(leader.data.get("round")) is int and leader.data["round"] == expected
                and leader.data.get("bossId")
                and not leader.data.get("endedAt")):
            from time import time
            seconds = leader.timer(frame, time())
            if type(seconds) is int and 0 < seconds <= 180:
                return dict(round=expected, signal=seen, roundSource="leaderTransition",
                            leaderSeconds=seconds, transitionMs=round(elapsed*1000))
        # A short transition can cover the HUD. Leave Maa polling the same
        # read-only terminal, with the original single click already consumed.
        return None
    if rnd != expected:
        raise RuntimeError("就绪后回合不一致")
    return dict(round=rnd, signal=seen)


def receipt(flow, job, proof, expected):
    if not proof or not job.finished(TERMINAL):
        raise RuntimeError("多人就绪缺少当前回合画面回执")
    nodes = [n for n in job.nodes if n.completed]
    names = [n.name for n in nodes]
    if (names.count("Battle.ClickReady") != 1 or names.count("Battle.ReadyOnce") != 1
            or "Battle.ResumeReady" in names or names.count("Battle.ConfirmReady") > 1):
        raise RuntimeError("多人就绪缺少唯一的提交记录")
    idx = names.index("Battle.ClickReady")
    confirmed = "Battle.ConfirmReady" in names
    if idx < 1 or names[idx-1:] != ["Battle.ReadyOnce", "Battle.ClickReady",
                                      *(["Battle.ConfirmReady"] if confirmed else []), TERMINAL]:
        raise RuntimeError("多人就绪输入顺序不符")
    for n in nodes[idx-1:idx+1]:
        if [d["readyRound"] for d in flow.recognition_data(n.recognition) if "readyRound" in d] != [expected]:
            raise RuntimeError("多人就绪前回合校验不一致")
    for n in nodes[idx:-1]:
        act = n.action
        if (not act or not act.success or
                getattr(act.action, "value", act.action) not in ("Click", "LongPress", "LongPressKey")):
            raise RuntimeError("多人就绪点击未成功")
    return {**proof, "clicks": 1, "confirmedPrompt": confirmed}
