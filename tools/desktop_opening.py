"""One standard joint draft, on the first page and only on the player's turn."""
import desktop_briefing


FIRST_ROW = ("band_amiya", "band_sarkazb", "band_emperor", "band_qalaisa")
PICK = "Desktop.StrategyPortrait"
SUBMIT = "Desktop.StrategySubmit"


def _check(live):
    live.guard.check()
    standard = desktop_briefing.STANDARD
    facts = dict(start="current", multi=True, noMode=False, noBand=True,
                 jointOpening=True, phaseNode="Multi.StrategyTurn")
    if (not desktop_briefing.requested(live.req)
            or any(live.facts.get(key) != value for key, value in facts.items())
            or live.state.mode_id != standard or live.gd.mode_id != standard
            or (live.state.pending_opening or {}).get("modeId") != standard
            or live.state.band_id is not None or live.state.round is not None):
        raise ValueError("当前未获授权选择标准模拟指挥官")


def _candidates(gd, commander, preferred=None):
    # Style can change after the briefing. Rank only existing, tested cards,
    # never widen the region or scroll to chase a preferred portrait.
    for band in sorted(FIRST_ROW, key=lambda key: key != preferred):
        info = gd.band(band) or {}
        skills = info.get("skills")
        name = info.get("name")
        if (name and skills and all(skill.get("type") == "PASSIVE" for skill in skills)
                and (info.get("modeTypeList") is None or "MULTI" in info["modeTypeList"])
                and gd.band_allowed(band) and name in commander.available_portraits([name])):
            yield band, name, commander.card_template(name)


def _standard_frame(frame):
    # The training tutorial uses the same step title. Verify both crops on
    # the input frame including the preview phase before a second click.
    return all(frame.text("Commander.SelectedName", roi=roi, min_score=.93) == "标准模拟"
               for roi in ([117, 27, 108, 42], [128, 16, 115, 39]))


def _fallback(gd, preferred, chosen, candidates):
    if not preferred or preferred == chosen:
        return None
    name = (gd.band(preferred) or {}).get("name") or "流派推荐指挥官"
    if preferred not in FIRST_ROW:
        return f"{name}不在已验证的首行候选中"
    if not any(item[0] == preferred for item in candidates):
        return f"{name}不满足被动技能、模式或头像模板要求"
    return f"本轮未能确认{name}可选"


def _portrait(frame, candidates):
    if not frame.hit("Multi.StrategyTurn"):
        return None
    for band, name, template in candidates:
        # Restrict template matching to complete cards on the unshifted top row.
        result = frame.node("Commander.Portrait.0", template=template,
                            roi=[642, 173, 566, 144], threshold=.94)
        if not result or not result.hit:
            continue
        x, y, w, h = result.best_result.box
        if not (w > 0 and h > 33 and x >= 642 and x + w <= 1208 and y >= 173 and y + h <= 317):
            continue
        if frame.hit("Commander.TakenLabel.0", roi=[x-19, y+66, w+38, h-33],
                     roi_offset=[0, 0, 0, 0]):
            continue
        return band, name, (x+w//2, y+h//2, 1, 1)
    return None


def _confirm(frame, expected):
    # The grid shifts left when the preview opens. Its scrollbar is no longer
    # at the position used by Multi.StrategyTurn, but the local turn text stays.
    if not (frame.hit("Lifecycle.Strategy") and frame.hit("Multi.ChooseStrategy")):
        return None
    buttons = frame.rows("Commander.ConfirmText")
    if len(buttons) != 1 or buttons[0].text != "确认选择" or buttons[0].score < .93:
        return None
    if frame.text("Commander.SelectedName", min_score=.93) != expected:
        return None
    x, y, w, h = buttons[0].box
    return x+w//2, y+h//2, 1, 1


def _choose(live, candidates):
    from harness.screen.native import Frame
    from harness.screen.session import run, task_recognition
    from maa.custom_recognition import CustomRecognition

    class LocalTurn(CustomRecognition):
        chosen = error = None
        submitted = False

        def analyze(self, context, argv):
            if self.error is not None or self.submitted or argv.image.shape != (720, 1280, 3):
                return None
            try:
                _check(live)
                frame = Frame(context, argv.image)
                if not _standard_frame(frame):
                    return None
                if self.chosen is None:
                    if argv.node_name != PICK:
                        return None
                    choice = _portrait(frame, candidates)
                    if not choice:
                        return None
                    band, name, target = choice
                    _check(live)
                    self.chosen = band, name
                else:
                    if argv.node_name != SUBMIT:
                        return None
                    target = _confirm(frame, self.chosen[1])
                    if not target:
                        return None
                    _check(live)
                    self.submitted = True
                return self.AnalyzeResult(target, {"band": self.chosen[0]})
            except Exception as exc:
                # Errors in native recognition callbacks do not propagate reliably.
                self.error = exc
                return None

    recognizer = LocalTurn()
    click = dict(recognition="Custom", custom_recognition="ArkReadScreen",
                 action="Click", pre_delay=0, post_delay=280)
    nodes = {
        "Commander.Pick": dict(next=[PICK], timeout=900, rate_limit=120),
        PICK: dict(click, next=[SUBMIT], timeout=1450, rate_limit=120),
        SUBMIT: click,
    }
    with task_recognition(live.tasker, "ArkReadScreen", recognizer):
        job = run(live.tasker, "Commander.Pick", nodes)
    if recognizer.error is not None:
        raise recognizer.error
    if not job.finished(SUBMIT) or not recognizer.submitted:
        raise ValueError("未确认本人的策略选择回合、可用首屏指挥官或提交按钮，已停止")
    return recognizer.chosen


def joint_commander(live):
    _check(live)
    if getattr(live, "_joint_commander_attempted", False):
        raise ValueError("本局已尝试选择指挥官，不重复提交")
    from harness.screen import commander

    preferred = live.style.get("commander")
    candidates = tuple(_candidates(live.gd, commander, preferred))
    if not candidates:
        raise ValueError("当前版本没有可用的首屏被动指挥官模板")
    live._joint_commander_attempted = True
    band, name = _choose(live, candidates)
    _check(live)
    live.state.band_id = band
    live.facts["noBand"] = False
    reason = _fallback(live.gd, preferred, band, candidates)
    details = dict(preferredCommander=preferred, commander=band, commanderFallbackReason=reason)
    live.log(dict(screen="strategySelection", decision="commander", action=name, **details))
    live.save()
    message = (reason + "，改选" if reason else "已提交指挥官选择") + name
    live.report.write("running", message, **details)
