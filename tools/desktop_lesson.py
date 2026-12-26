"""Identify a specific introductory lesson on the current tutorial frame.

The page name only describes the visible prompt. The lecture text can still
be appearing. Callers own transition checks and input policy.
"""
from hashlib import sha256

from desktop_guide import _panel, _training_badge, _words
from desktop_training import marker
from desktop_tutorial import _outlined
from desktop_tutorial_board import _capacity


# Names are in playback order. A page that shares a stage with a control is
# disambiguated by the guide text, the outline and the tutorial observation.
_STAGES = {
    "briefing": "1/3确认本局信息",
    "selection": "2/3选择策略",
    "squad": "3/3确定自选编队",
}
_PAGES = {
    # page: (phase, guide, observed transition, panel top, visible phrase)
    "environment": ("briefing", "briefing", None, 45, "每一次模拟的战场环境"),
    "boss": ("briefing", "briefing", None, 484, "模拟的最终目标是击败敌方领袖"),
    "core_intro": ("briefing", "briefing", None, 484, "盟约在模拟中非常重要"),
    "core_pool": ("briefing", "briefing", None, 484, "随机部分盟约可用"),
    "core_lit": ("briefing", "briefing", None, 484, "盟约图标点亮"),
    "core_off": ("briefing", "briefing", None, 484, "盟约图标置灰"),
    "extra_pool": ("briefing", "briefing", None, 484, "附加盟约的随机结果"),
    "disabled_list": ("briefing", "briefing", None, 484, "博士可以查看不会出现"),
    "order": ("selection", "selection", "strategy_screen", 45, "随机顺序进行策略轮选"),
    "preview_strategy": ("selection", "selection", "strategy_screen", 45, "所有可选的策略标识"),
    "strategy_detail": ("selection", "selection", "strategy_screen", 45, "选择策略之后"),
    "squad_intro": ("squad", "squad", "empty_squad", 45, "调度中心中编辑自选编队"),
    "squad_presets": ("squad", "squad", "empty_squad", 45, "模拟的自选编队"),
    "squad_limit": ("squad", "squad", "empty_squad", 45, "自选编队同样遵循盟约"),
    "squad_count": ("squad", "squad", "wisadel_selected", 45, "每一个阶级中编入"),
    "prep_intro": ("preparation", "preparation", "initial_shop", 45, "接入模拟指挥系统"),
    "funds": ("preparation", "shop", "initial_shop", 45, "获得一定量的资金"),
    "trait": ("preparation", "trait", "purchase_preview", 45, "不同时机触发的特质"),
    "bench": ("preparation", "bench", "slot_empty_funds_1", 45, "整备区，是干员的待命场地"),
    "deployed_trait": ("training", None, None, 484, "触发了刚刚调度的干员"),
}
PAGES = tuple(_PAGES)
PREVIEW = (1071, 180, 1202, 313)
_BOXES = {
    "core_intro": (7, 128, 890, 291), "core_pool": (7, 128, 890, 291),
    "core_lit": (6, 136, 111, 271), "core_off": (349, 136, 455, 271),
    "extra_pool": (7, 193, 890, 357), "disabled_list": (7, 128, 890, 274),
    "preview_strategy": PREVIEW, "strategy_detail": (979, 139, 1272, 652),
    "squad_limit": (782, 359, 911, 602), "bench": (158, 440, 1040, 524),
    "deployed_trait": (558, 53, 640, 140),
}
# These additional outlines partly continue under the text panel or off
# screen. Verify the long visible segments only, never infer a click target.
_EDGES = {
    "boss": ((912, 126, 1266, 126), (1266, 126, 1266, 696), (912, 696, 1266, 696)),
    "order": ((81, 226, 81, 612), (505, 185, 505, 612), (82, 616, 502, 616)),
    "squad_intro": ((349, 190, 349, 613), (353, 618, 1279, 618), (970, 90, 1279, 90)),
    "funds": ((1094, 513, 1278, 513), (1094, 518, 1094, 719)),
    "trait": ((0, 381, 430, 381), (432, 381, 432, 526), (0, 526, 430, 526)),
}


def _edge(image, x, y, end_x, end_y):
    if y == end_y:
        pixels = image[y-3:y+4, x:end_x]
    else:
        pixels = image[y:end_y, x-3:x+4].transpose(1, 0, 2)
    return (pixels.min(2) >= 211).mean(1).max() >= .94


def _preview(image, ocr):
    # The fourth portrait is the only highlighted choice, while the other
    # three are already taken. Its identity is checked in the next detail.
    blue, green, red = image[201:291, 1094:1180].astype("int16").transpose(2, 0, 1)
    portrait = (green - red > 20) & (green - blue > 5) & (green > 125)
    return (.30 < portrait.mean() < .70 and green.std() > 30
            and marker(ocr([413, 555, 82, 32], True), "决策中")
            and all(marker(ocr([x, 270, 103, 36], True), "已被选择") for x in (669, 809, 949))
            and not any(row.score >= .80 and "已被选择" in "".join(row.text.split())
                        for row in ocr([1087, 270, 103, 36], True)))


def identify(image, ocr, obs):
    """Return a single lesson identifier, or None for controls and uncertainty."""
    if (getattr(image, "shape", None) != (720, 1280, 3) or image.dtype != "uint8"
            or obs.kind not in ("trainingHud", "trainingGuide") or obs.cue is not None
            or obs.digest != sha256(image.tobytes()).hexdigest() or not _training_badge(image)):
        return None
    # The post-deployment guide moves the portrait and box together to the
    # right. The training badge and the field coordinates remain unchanged.
    offset = 33 if obs.phase == "training" else 0
    top = [y for y in (45, 484) if _panel(image[:, offset:], y)]
    if len(top) != 1:
        return None
    heading = _words(ocr([392, 5, 414, 61], False))
    if obs.phase in _STAGES:
        if obs.rnd is not None or heading != _STAGES[obs.phase]:
            return None
    elif (type(obs.rnd) is not int or obs.rnd != 1 or not heading.startswith("回合1休息一下")
          or not marker(ocr([128, 16, 115, 39], True), "入门协议")):
        return None
    text = _words(ocr([213 + offset, 61 if top[0] == 45 else 488, 732, 118], False))
    matches = [key for key, spec in _PAGES.items() if spec[4] in text]
    if len(matches) != 1:
        return None
    name = matches[0]
    if _PAGES[name][:4] != (obs.phase, obs.guide, obs.change, top[0]):
        return None
    if name in _BOXES and not _outlined(image, _BOXES[name]):
        return None
    if not all(_edge(image, *edge) for edge in _EDGES.get(name, ())):
        return None
    if name == "preview_strategy" and not _preview(image, ocr):
        return None
    if name == "strategy_detail" and not marker(ocr([981, 354, 251, 50], True), "杜遥夜"):
        return None
    if name == "deployed_trait" and not (
            marker(ocr([1185, 512, 42, 35], True), "1") and _capacity(ocr) == 7):
        return None
    return name
