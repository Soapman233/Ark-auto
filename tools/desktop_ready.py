"""Positive same-task evidence for joint Ready. Never submit a second input."""

PROOF = "desktopJointReady"
TERMINAL = "Battle.ReadySubmitted"
CLICK_TIMEOUT_MS = 1000
PROMPT_MAX_SEC = 2.0
TERMINAL_TIMEOUT_MS = 5500
SIGNALS = ("Battle.MultiReadyWaiting", "Battle.InProgress", "Battle.LeaderActive", "Battle.JointDefense")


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


def observe_boundary(flow, context, argv, expected, *, leader=None, elapsed=None):
    frame = flow.Frame(context, argv.image)
    if frame.hit("Recovery.Notice") or frame.hit("Result.EndPanel"):
        raise RuntimeError("就绪后出现重连或结算，未确认本轮就绪")
    seen = next((name for name in SIGNALS if frame.hit(name)), None)
    if not seen:
        raise RuntimeError("未看到本轮等待队友或作战画面")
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
