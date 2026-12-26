"""Classify training and terminal screens from one already captured frame.

A guide can explain the current screen, never authorize a worker or a tap.
No state carries from one image to another.
"""
TRAINING = "mode_training_2"
MENU = (("入门协议", [1003, 300, 180, 65]), ("开始训练", [1072, 630, 158, 55]),
        ("当前选择", [753, 331, 108, 34]))
STANDARD_MODES = ("标准模拟", "险境模拟", "绝境模拟", "终极模拟")
PHASES = dict(menu="训练入口", briefing="确认本局信息", selection="选择策略", squad="自选编队",
              preparation="整备引导", training="训练中", exitPrompt="退出确认",
              interrupted="模拟中断")


def marker(rows, text, threshold=.92):
    return (len(rows) == 1 and rows[0].score >= threshold
            and "".join(rows[0].text.split()) == text)


def inspect(image, ocr):
    """ocr(roi, single_line) must only use this image. No inferred device mode."""
    if image.shape != (720, 1280, 3) or image.max() < 5:
        return dict(kind="black")
    warning = ocr([290, 274, 708, 96], False)
    if any(row.score >= .80 and ("确认退出模拟" in row.text or "模式禁用惩罚" in row.text) for row in warning):
        return dict(kind="exitPrompt", phase="exitPrompt", message="游戏正在询问是否退出。请手动处理，助手不会确认退出。")
    if marker(ocr([22, 657, 191, 51], True), "模拟中断"):
        training = marker(ocr([67, 612, 99, 36], True), "入门协议")
        return dict(kind="interrupted", phase="interrupted", training=training,
                    message="本局显示模拟中断，未计为通关。")
    mode = ocr([128, 16, 115, 39], True)
    if any(marker(mode, text) for text in STANDARD_MODES):
        return dict(kind="joint")
    if all(marker(ocr(roi, True), text) for text, roi in MENU):
        return dict(kind="trainingMenu", phase="menu", message="已选入门协议。可在游戏内手动开始训练。")
    from desktop_guide import classify
    guide = classify(image, ocr)
    hud = marker(mode, "入门协议") and marker(ocr([140, 16, 94, 35], True), "入门协议")
    if not hud and not guide:
        return dict(kind="unresolved")
    rows = ocr([443, 21, 74, 24], True)
    rnd = next((r for r in range(1, 5) if marker(rows, "回合"+str(r), .85)), None)
    if guide and guide.get("round") is not None and rnd is not None and rnd != guide["round"]:
        return dict(kind="unresolved")
    result = dict(kind="trainingHud" if hud else "trainingGuide", phase="training", guide=None,
                  message="已识别入门协议。请按游戏内的引导操作。")
    if guide:
        result.update({k:guide[k] for k in ("phase", "guide", "message")})
        if guide["phase"] == "preparation":
            rnd = guide.get("round") or rnd
        else:
            rnd = None
    if type(rnd) is int and 1 <= rnd <= 4:
        result["round"] = rnd
    return result


def for_client(result):
    kind = result["kind"]
    training = kind in ("trainingHud", "trainingMenu", "trainingGuide") or result.get("training") is True
    if not training and kind not in ("exitPrompt", "interrupted"):
        return None
    phase = result["phase"]
    return dict(ok=True, ready=False, scene=kind, mode="training" if training else None,
                modeId=TRAINING if training else None, round=result.get("round"),
                guidance=dict(phase=phase, label=PHASES[phase], guide=result.get("guide")),
                stageId=None, commander=None, static=[], disabled=[], scope="none", known=False, owned=[],
                message=result["message"])


def read_frame(frame):
    values = {}
    def ocr(roi, single):
        key = tuple(roi), single
        if key not in values:
            values[key] = frame.rows("Screen.Mode", roi=roi, only_rec=single)
        return values[key]
    info = inspect(frame.image, ocr)
    result = for_client(info)
    if result and info["kind"] in ("trainingHud", "trainingGuide"):
        from desktop_course import identify, NO_ENTRY
        from desktop_lesson_board import milestone
        page = identify(frame.image, ocr, info, 0)
        if info.get("round")==2:
            from desktop_lesson_follow import observe
            seen=observe(frame.image,ocr)
            stage=seen.get("phase")
            if seen.get("round")==2 and stage in ("refresh","upgrade"):
                label="刷新商店" if stage=="refresh" else "升级"
                result["guidance"].update(phase="preparation",guide=stage,label="第 2 回合 · "+label,
                                          milestone="round2_"+stage)
                result["message"]=(f"资金 {seen['funds']}，还可放置 {seen['remaining']} 名干员。"
                                   f"{label}需 {seen['cost']} 点资金，请按引导手动操作。")
                from desktop_lesson_economy import observe as read_shop
                shop = read_shop(frame.image, ocr, observation=seen)
                if shop:
                    result["guidance"]["economy"] = shop
            return result
        milestone_name = milestone(page.obs, frame.image, ocr)
        if milestone_name:
            result["guidance"]["milestone"] = milestone_name
        if page.name == "deploy" and milestone_name == "deploy_prompt":
            result["guidance"]["entry"] = "deploy"
        cue = page.obs.cue
        if cue:
            result["guidance"]["cue"] = "review_purchase" if cue == "purchase_bison" else cue
        if page.name and page.name not in NO_ENTRY:
            result["guidance"]["entry"] = page.name
    return result
