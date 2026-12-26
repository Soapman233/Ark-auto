"""One confirmed, highlighted round-two training control. No retry, no ready."""
from copy import deepcopy
import json
import re
import time

from desktop_training import TRAINING
from desktop_lesson_economy import _PROMPTS
import desktop_lesson_watch as watch

_CONTROLS = {"refresh": (1190, 458, "刷新"), "upgrade": (387, 661, "升级")}
_SHOP = {"kind","modeId","frame","round","phase","funds","remaining","cost","level","slots"}
_ALLOWED = {"device","token","mode","modeId","start","entry","phase","confirmed",
            "session","clientVersion","buildId","ownerPid","firstDeployment","lessonEvidence",
            "round","trainingSpend","trainingShop"}


def supported(shop):
    """Only a complete, unambiguous training prompt may invite confirmation."""
    if not isinstance(shop, dict) or set(shop) != _SHOP:
        return False
    phase = shop.get("phase")
    if (not watch._valid(dict(shop,sequence=0,atMs=0))
            or phase not in _CONTROLS or shop["level"] != 1
            or (shop["funds"],shop["remaining"],shop["cost"]) != _PROMPTS[phase]
            or any(set(s) != {"sold","name","price"} for s in shop["slots"])):
        return False
    return not any(s["sold"] for s in shop["slots"]) if phase=="refresh" else True


def validate(req):
    from desktop_course import TOKEN
    phase = req.get("trainingSpend")
    if (set(req)-_ALLOWED or req.get("start")!="trainingLesson" or req.get("mode")!="training"
            or req.get("modeId")!=TRAINING or req.get("device")!="adb" or req.get("token")!=TOKEN
            or req.get("confirmed") is not True or req.get("firstDeployment") is not False
            or req.get("lessonEvidence",False) is not False
            or req.get("phase")!="preparation" or type(req.get("round")) is not int or req["round"]!=2
            or not isinstance(phase,str) or phase not in _CONTROLS or req.get("entry")!="round2_"+phase
            or not isinstance(req.get("session"),str) or not re.fullmatch("[a-zA-Z0-9-]{1,80}",req["session"])
            or not supported(req.get("trainingShop")) or req["trainingShop"]["phase"]!=phase):
        raise ValueError("仅支持已确认的 MuMu 0 号机入门协议第 2 回合单次刷新或升级")
    return req["entry"]


def run(controller, tasker, req, report, guard, foreground, *, clock=time.monotonic, wait=None):
    """The prior user-approved preview is never counted as either fresh read."""
    entry = validate(req)
    session, phase = req["session"], req["trainingSpend"]
    start = clock()
    preview = deepcopy(req["trainingShop"])
    x, y, name = _CONTROLS[phase]
    steps = []
    guard.check()
    if (report.doc.get("session")!=session or report.doc.get("mode")!="training"
            or report.doc.get("device")!="adb" or report.doc.get("pendingLesson")
            or report.doc.get("lessonSteps") or report.doc.get("shopTask")):
        raise RuntimeError("请重新读取第 2 回合商店，不能续用其他任务")
    report.write("running", "正在核对第 2 回合商店和"+name+"费用", round=2, shopTask=phase,
                 lessonSteps=steps, controls=0, pages=0, model="入门引导")

    def ms():
        return round((clock()-start)*1000)

    def matches(row):
        # All names, sold flags, prices, remaining room, level and funds must
        # still equal the preview. Only the pixel hash may change.
        return all(row[k]==preview[k] for k in _SHOP-{"frame"})

    def submit(intent):
        guard.check()
        if (steps or intent["session"]!=session or intent["action"]!=phase
                or len(intent["before"])!=2 or not all(matches(s) for s in intent["before"])):
            return None
        step=dict(page=entry,kind="economy",state="pending",actionId=intent["actionId"],
                  before=[s["frame"] for s in intent["before"]],cost=preview["cost"])
        steps.append(step)
        report.write("running", "商店已核对，准备"+name+"一次",pendingLesson=entry)
        guard.check()
        foreground()
        guard.check()
        at = ms()
        if not intent["latestMs"] < at < intent["expiresMs"]:
            step["state"]="expired"
            return None
        step.update(state="unconfirmed",issuedMs=at)
        job=controller.post_click(x,y)
        for _ in range(55):
            guard.check()
            if ms() >= intent["expiresMs"]:
                return None
            if job.done:
                break
            wait(.02)
        else:
            return None
        if not job.succeeded:
            return None
        step["state"]="submitted"
        guard.check()
        report.write("running", "已提交"+name+"，等待资金和商店变化")
        return dict(session=session,actionId=step["actionId"],action=phase,issuedMs=at,submitted=True)

    wait=wait or guard.event.wait
    result=watch.watch(controller,tasker,guard,foreground,session=session,started=start,
                       action=submit,seen=set(),clock=clock,wait=wait)
    guard.check()
    attempted=bool(steps and "issuedMs" in steps[0])
    confirmed=False
    if (attempted and steps[0]["state"]=="submitted" and result.get("verifiedTransition") is True
            and result.get("status")=="confirmed" and len(result.get("samples",[]))==4):
        samples=result["samples"]
        event=dict(session=session,actionId=steps[0]["actionId"],action=phase,
                   issuedMs=steps[0]["issuedMs"],submitted=True)
        check=watch.audit([*samples[:2],event,*samples[2:]],session=session)
        confirmed=(check["verifiedTransition"] and check["receipt"]==result.get("receipt")
                   and all(matches(s) for s in samples[:2])
                   and steps[0]["before"]==[s["frame"] for s in samples[:2]])
    if confirmed:
        steps[0].update(state="confirmed",after=[s["frame"] for s in result["samples"][2:]])
        funds=result["receipt"]["funds"]
        message=f"已核对{name}后的商店，资金 {preview['funds']} → {funds}。请接手后续引导。"
    elif attempted:
        message=f"{name}结果待核对。请检查商店和资金，助手不会再次点击。"
    else:
        message=f"未能复核{name}提示或商店已变化，未点击。请重新读取。"
    guard.check()
    report.write("stopped",message,shopWatch=result,shopConfirmed=confirmed,
                 handoff="shopChecked" if confirmed else "inspectShop" if attempted else "manual",
                 pendingLesson=entry if attempted and not confirmed else None,actions=int(confirmed),
                 controls=int(confirmed),durationSec=round(clock()-start,2))
    return "manual"
