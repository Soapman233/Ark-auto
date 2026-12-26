"""Identify the introductory guide on a single 1280×720 BGR capture.

The tutorial portrait can cover the mode label. Keep its visible colour
evidence separate from the stage heading shared with standard multiplayer.
This classifier never authorizes input or returns recognized screen text.
"""

_STEPS = {
    "1/3确认本局信息": ("briefing", "本局信息", (
        "每一次模拟的战场环境", "模拟的最终目标", "盟约在模拟中", "部分盟约可用",
        "盟约图标点亮", "盟约图标置灰", "附加盟约的随机结果", "博士可以查看不会出现",
        "卫戍协议模拟训练")),
    "2/3选择策略": ("selection", "选择策略", (
        "策略轮选", "可选的策略标识", "选择策略之后", "这个策略应该很不错")),
    "3/3确定自选编队": ("squad", "自选编队", (
        "编辑自选编队", "模拟的自选编队", "自选编队同样遵循", "编入自选编队",
        "每一个阶级中编入", "我们这就开始模拟")),
}

_PREP = (
    ("deploy", "部署干员", ("部署干员的方式", "部署到战场区")),
    ("bench", "整备区", ("整备区",)),
    ("refresh", "刷新商店", ("刷新调度中心", "刷新之后")),
    ("trait", "干员特质", ("特质",)),
    ("upgrade", "干员晋升", ("干员晋升", "干员升级")),
    ("shop", "调度干员", ("资金调度", "购买装备", "选择调度这位干员")),
    ("funds", "回合资金", ("获得一定量的资金",)),
    ("preparation", "回合整备", ("模拟指挥系统", "抵御敌人多个回合")),
)


def _training_badge(image):
    # The guide covers much of the first word, but not the last cyan strokes
    # of the mode name or the top of its icon. Joint modes use a gold badge.
    for x, width, minimum in ((94, 34, 24), (136, 81, 70)):
        patch = image[25:43, x:x + width].astype("int16")
        blue, green, red = patch.transpose(2, 0, 1)
        cyan = (green - red > 18) & (blue - red > 12) & (green > blue)
        if cyan.sum() < minimum:
            return False
    return True


def _panel(image, top):
    # Guide portrait at the left of the box. Use regional colour/contrast,
    # not exact pixels, to tolerate scaling and the text reveal animation.
    face = image[top + 92:top + 122, 115:155].mean((0, 1))
    if not (face[2] > 168 and face[2] - face[0] > 14):
        return False
    collar = image[top + 142:top + 159, 58:100].mean((0, 1))
    if collar[0] - collar[2] < 34:
        return False
    box = image[top + 12:top + 70, 215:958]
    edge = image[top + 4:top + 18, 215:958].mean((1, 2)).max()
    return edge > 72 and (box.max(axis=2) < 70).mean() > .64


def _words(rows):
    # Maa may split the step number from the title. Never propagate raw OCR.
    return "".join("".join(r.text.split()) for r in sorted(rows, key=lambda row: row.box[0])
                   if r.score >= .90)


def classify(image, ocr):
    """Return a read-only phase label or None if evidence disagrees."""
    if (getattr(image, "shape", None) != (720, 1280, 3) or image.dtype != "uint8"
            or not _training_badge(image)):
        return None
    panels = [y for y in (45, 484) if _panel(image, y)]
    if len(panels) != 1:
        return None
    top = panels[0] == 45
    heading = _words(ocr([392, 5, 414, 61], False))
    if heading in _STEPS:
        phase, label, phrases = _STEPS[heading]
        if not top and phase != "briefing":
            return None
        text = _words(ocr([213, 61 if top else 488, 732, 118], False))
        if not any(word in text for word in phrases):
            return None
        return dict(phase=phase, guide=phase, message="入门协议引导 · " + label)
    # The HUD is unobstructed during preparation. Require both the explicit
    # training label and the preparation header; never infer a round from time.
    if (not top or "休息一下" not in heading
            or _words(ocr([128, 16, 115, 39], True)) != "入门协议"):
        return None
    rnd = next((n for n in range(1, 5) if heading.startswith("回合" + str(n) + "休息一下")), None)
    if rnd is None:
        return None
    text = _words(ocr([213, 61, 732, 118], False))
    guide, label = next(((g, title) for g, title, phrases in _PREP if any(p in text for p in phrases)),
                        (None, "正在讲解"))
    return dict(phase="preparation", guide=guide, round=rnd,
                message=f"入门协议第 {rnd} 回合 · {label}")
