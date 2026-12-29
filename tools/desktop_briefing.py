"""Read-only prewarm. Only a standard joint briefing may arm a single game."""
import time

from desktop_policy import blocked_main

STANDARD = "mode_multi_funny"
# The other validated route, court, requires 灵巧 and cannot run in standard.
PREFERRED = {"leithanien"}
# These are formation requirements, not every tag listed under support.
# A drawn add-on may still have carriers. Ask BondPool before rejecting it.
BRIDGE = {"xiexu":"kjeragShip", "sargon":"swiftShip", "precision":"siracusaShip",
          "ursus":"kjeragShip", "iberia":"arcaneShip"}
ANCHORS = {"xiexu":("角峰",), "sargon":("鸿雪","佩佩"), "kjerag":("角峰","雪猎"),
           "precision":("伺夜",), "iberia":("棘刺",)}
TWO_MEMBERS = {"xiexu","sargon","leithanien","vision","siracusa","kjerag","ursus","yan"}


def standard_issue(style_id):
    # Strict formations in lib/preset-formation.mjs, not every style that
    # merely lists 灵巧 as optional support. This does not apply to a random draw.
    if style_id in ("court", "assist", "victoria"):
        return "标准模拟禁用「灵巧」，该流派无法成型"
    return None


def requested(req):
    if req.get("start") in (None, "", "attach"):
        return False
    if (req["start"] != "jointBriefing" or req.get("device") != "adb"
            or req.get("token") != "127.0.0.1:16384" or req.get("mode") != "joint"
            or any(req.get(key) is not None and req[key] != "" for key in
                   ("round", "commander", "modeId", "stageId"))):
        raise ValueError("等待开局仅适用于 MuMu 0 号机的标准联合模拟")
    if issue := standard_issue(req.get("style")):
        raise ValueError(issue)
    return True


def title_visible(live):
    # Full scene discovery retries on matchmaking animations. A read-only
    # title check avoids running its entire negative path every frame.
    from harness.screen.capture import JOCR, capture, recognize
    image = capture(live.controller)
    if not recognize(live.tasker, image, JOCR(roi=[402, 5, 296, 66], expected=["确认本局信息"])):
        return False
    # The tutorial shares the "确认本局信息" title. Require the actual mode
    # label on the same screenshot, even before arming the normal pipeline.
    from desktop_training import marker, inspect, STANDARD_MODES
    def ocr(roi, single):
        return recognize(live.tasker, image, JOCR(roi=roi, only_rec=single))
    labels = ocr([124, 23, 104, 44], False)
    if marker(labels, "标准模拟"):
        return True
    if any(marker(labels, label) for label in STANDARD_MODES[1:]):
        raise ValueError("这不是标准模拟，已停止等待，未点击简报")
    item = inspect(image, ocr)
    if item["kind"].startswith("training"):
        raise ValueError("当前为入门协议，已停止等待，未点击简报")
    return False


def wait_for_briefing(live, timeout=480, *, candidate=title_visible):
    live._briefing_armed = False
    deadline = time.monotonic() + timeout

    def remaining():
        live.guard.check()
        left = deadline - time.monotonic()
        if not left > 0:
            raise ValueError("等待开局超时，未提交匹配")
        return left

    live.report.write("running", "已预热，请手动匹配标准模拟，等待本局简报",
                      waitingBriefing=True, start="jointBriefing")
    while True:
        remaining()
        found = candidate(live)
        remaining()
        scene = live.observe() if found else None
        remaining()
        if scene == "briefing":
            live.report.write("running", "正在复核标准模拟简报", waitingBriefing=False)
            remaining()
            live._briefing_armed = True
            return
        if scene in ("preparation", "strategySelection", "squadSelection", "battle", "privateRoom"):
            raise ValueError("当前不是标准模拟开局简报，请到整备界面接管本局")
        live.guard.event.wait(min(0.42, remaining()))


def _joint_style(live):
    """Mode exclusions remove the whole bond. Incomplete add-ons may still have carriers."""
    bonds = live.gd.raw["bonds"]
    inactive = set(live.gd.mode_inactive_bonds)
    incomplete = set(live.state.incomplete_bonds or ()) - inactive
    stock = {live.gd.chess(key)["name"] for key in live.rules.pool_initial(list(incomplete))}

    def issue(style):
        if restriction := standard_issue(style.get("id")):
            return restriction
        main = style.get("main")
        bond = bonds.get(main)
        if not bond:
            return "未能核对主盟约"
        name = bond.get("name") or main
        if main in inactive:
            return f"标准模拟禁用「{name}」"
        if blocked_main(style, bonds, incomplete):
            return f"本局核心盟约「{name}」阵容不完整"
        if not live.rules.plan.playable(main, list(incomplete)):
            return f"本局没有可携带「{name}」的干员"
        key = style["id"]
        second = BRIDGE.get(key)
        if second and (second in inactive or blocked_main({"main":second}, bonds, incomplete)
                       or not live.rules.plan.playable(second, list(incomplete))):
            label = (bonds.get(second) or {}).get("name") or second
            return f"成型所需的「{label}」本局不可用"
        core = set(style.get("core") or ())
        available = stock.intersection(core)
        if not available:
            return f"{style['name']}的核心干员均不在常规商店"
        anchors = ANCHORS.get(key)
        if anchors and core.issuperset(anchors) and not available.intersection(anchors):
            return "常规商店缺少成型所需的" + "或".join(anchors)
        # Siracusa needs two of the first three named units. Vigil alone
        # cannot serve as a substitute. Keep partial but viable choices.
        if key == "siracusa":
            available.discard("伺夜")
        if key in TWO_MEMBERS and len(core)>=2 and len(available)<2:
            return f"{style['name']}在常规商店缺少第二名成型核心"
        return None

    reason = issue(live.style)
    if not reason:
        return live.style, None
    alternatives = [s for s in live.catalog if s.get("status") == "rules" and s.get("core")
                    and s["id"] != live.style["id"] and not issue(s)]
    if not alternatives:
        raise ValueError(reason + "，未找到本局可用的流派")
    chosen = min(alternatives, key=lambda s: (s["main"] in incomplete, s["id"] not in PREFERRED))
    return chosen, reason


def confirm_standard(live, confirm, navigation):
    if (not getattr(live, "_briefing_armed", False) or live.facts.get("screen") != "briefing"
            or not live.facts.get("noMode") or not live.facts.get("multi")):
        raise ValueError("未授权的联合模拟开局")
    live._briefing_armed = False
    live.guard.check()
    # The isolated worker runs one game. Limit the recognizer used by the
    # native AND(Lifecycle, ReadyButton, MultiRead) on the actual click frame.
    if navigation.MODE_BY_LABEL.get("标准模拟") != STANDARD:
        raise ValueError("识别资源与标准模拟不匹配")
    original = navigation.MODE_BY_LABEL
    try:
        navigation.MODE_BY_LABEL = {"标准模拟": STANDARD}
        confirm()
    finally:
        navigation.MODE_BY_LABEL = original
    if live.state.mode_id != STANDARD:
        raise ValueError("无法确认本局为标准模拟")
    chosen, reason = _joint_style(live)
    live.style = chosen
    live._briefing_choice = dict(requested=live.req["style"], chosen=chosen["id"], reason=reason)
    message = (reason + "，改用" if reason else "已确认标准模拟，使用") + chosen["name"]
    live.report.write("running", message, style=chosen["id"], modeId=STANDARD,
                      requestedStyle=live.req["style"], styleFallbackReason=reason)
