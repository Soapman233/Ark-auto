"""Ordered introductory training on an already-open lesson. No match or menu controls."""
from dataclasses import dataclass, replace
from hashlib import sha256
import time

from desktop_tutorial import _observe, _same_card
import desktop_training as training
from desktop_guide import _panel


TOKEN = "127.0.0.1:16384"
PAGES = ("environment", "boss", "core_intro", "core_pool", "core_lit", "core_off",
         "extra_pool", "disabled_list", "briefing_ready", "order", "preview_strategy",
         "strategy_detail", "confirm_strategy", "squad_intro", "squad_presets", "squad_limit",
         "select_wisadel", "squad_count", "squad_ready", "prep_intro", "funds", "preview_bison",
         "trait", "purchase_bison", "bench", "deploy")
PHASE = dict(zip(PAGES, ["briefing"]*9 + ["selection"]*4 + ["squad"]*6 + ["preparation"]*7, strict=True))
# Each point is inside the highlighted control or the guide's own text box.
# A request cannot supply locations. Board input uses its own verified sequence.
CONTROLS = {
    "briefing_ready": (1098, 656, "确认本局信息"),
    "preview_strategy": (1136, 246, "预览杜遥夜"),
    "confirm_strategy": (1103, 660, "确认杜遥夜"),
    "select_wisadel": (585, 475, "选择维什戴尔"),
    "squad_ready": (1098, 654, "确认编队"),
    "preview_bison": (1014, 604, "预览拜松"),
    "purchase_bison": (1014, 682, "购买拜松"),
}
# After each input, evidence must come from the next page, or an adjacent
# explanatory page before the next actionable control. Never skip a control.
CHANGES = dict(briefing_ready="strategy_screen", preview_strategy="strategy_screen",
               confirm_strategy="empty_squad", select_wisadel="wisadel_selected",
               squad_ready="initial_shop", preview_bison="purchase_preview",
               purchase_bison="slot_empty_funds_1")
NO_ENTRY = {"trait", "purchase_bison", "bench", "deploy"}
ACTIVE = ("trainingHud", "trainingGuide")


@dataclass(frozen=True)
class Page:
    obs: object
    name: str | None
    at: float
    panel: int | None = None
    covered_bench: bool = False


def identify(image, ocr, info, at):
    from desktop_lesson import identify as lesson
    obs = _observe(image, ocr, info, sha256(image.tobytes()).hexdigest())
    name = panel = None
    if obs.kind in ACTIVE:
        name = obs.cue or lesson(image, ocr, obs)
        if obs.rnd == 1 and obs.guide == "deploy" and obs.change == "slot_empty_funds_1":
            name = "deploy"
        if name not in PHASE or PHASE[name] != obs.phase or obs.rnd != (1 if obs.phase == "preparation" else None):
            name = None
        elif name not in CONTROLS and name != "deploy":
            positions = [y for y in (45, 484) if _panel(image, y)]
            if len(positions) != 1:
                name = None
            else:
                panel = positions[0]
    return Page(obs, name, at, panel)


def _bench_witness(page, image, ocr):
    """A highlighted bench can obscure the price corner after a purchase.

    Only a first observation, never a page to click or a final receipt. The
    following distinct image must satisfy the original clear-slot check.
    """
    from desktop_lesson import identify as lesson
    obs=page.obs
    if (page.name is not None or obs.kind!="trainingHud" or obs.phase!="preparation"
            or obs.guide!="bench" or obs.rnd!=1 or obs.change is not None):
        return page
    price=ocr([1002,522,24,21],True)
    if (len(price)!=1 or not 0<=price[0].score<.5 or ocr([942,667,139,36],False)
            or not training.marker(ocr([1185,512,42,35],True),"1",.95)
            or image[545:659,956:1076].std(2).mean()>=3
            or not training.marker(ocr([955,585,119,54],False),"[NOINFO]",.92)):
        return page
    # Validate the actual bench text and outline as well as the empty slot.
    if (lesson(image,ocr,replace(obs,change=CHANGES["purchase_bison"]))!="bench"
            or [y for y in (45,484) if _panel(image,y)]!=[45]):
        return page
    return replace(page,covered_bench=True)


def validate(req):
    entry = req.get("entry")
    deploy = req.get("firstDeployment", False)
    if (req.get("start") != "trainingLesson" or req.get("device") != "adb"
            or req.get("token") != TOKEN or req.get("mode") != "training"
            or req.get("modeId") != training.TRAINING or req.get("confirmed") is not True
            or type(req.get("lessonEvidence",False)) is not bool or (req.get("lessonEvidence") and not deploy)
            or type(deploy) is not bool or not isinstance(entry, str) or entry not in PHASE
            or (entry in NO_ENTRY and not (entry == "deploy" and deploy))
            or req.get("phase") != PHASE[entry] or req.get("replay") or req.get("source")
            or req.get("style") or req.get("allowPivot") or req.get("preferReward")):
        raise ValueError("仅可从 MuMu 0 号机当前入门协议的已识别引导启动")
    return entry


def label(page):
    return CONTROLS[page][2] if page in CONTROLS else "阅读引导"


def target(page):
    if page.name in CONTROLS:
        return CONTROLS[page.name][:2]
    if page.name in PHASE and page.name != "deploy" and page.panel in (45, 484):
        return (470, page.panel + 36)
    raise ValueError("未识别到引导操作区域")


def after(previous, page, portrait):
    if page.name not in PHASE:
        return False
    old, new = PAGES.index(previous), PAGES.index(page.name)
    if new <= old or any(n in CONTROLS for n in PAGES[old+1:new]):
        return False
    if previous in CHANGES and page.obs.change != CHANGES[previous]:
        return False
    if page.name in ("trait", "purchase_bison") and not _same_card(portrait, page.obs.portrait):
        return False
    return True


class Course:
    """Actions are single-use. A transport result is never a screen receipt."""

    def __init__(self, entry, *, deployment=False):
        if entry not in PHASE or entry in NO_ENTRY and not (entry=="deploy" and deployment):
            raise ValueError("请重新读取入门协议")
        self.deployment = deployment
        self.current = entry
        self.seen = set()
        self.pending = self.first = self.evidence = self.portrait = None
        self.completed = []
        self.sent = set()
        self.last = None
        self.closed = None

    def stop(self, why):
        self.closed = self.closed or why
        return dict(status="stopped", reason=self.closed)

    def submitted(self, page):
        if self.closed or self.pending != page or page in self.sent:
            raise RuntimeError("引导提交状态不一致")
        self.sent.add(page)

    def step(self, page):
        obs, name = page.obs, page.name
        if self.closed:
            return self.stop(self.closed)
        if obs.kind not in ACTIVE:
            if obs.kind in ("trainingMenu", "joint", "exitPrompt", "interrupted"):
                return self.stop("已离开入门引导，未继续操作")
            self.first = self.evidence = None
            return dict(status="wait")
        if (name is not None and (name not in PHASE or PHASE[name] != obs.phase
                                  or obs.rnd != (1 if obs.phase == "preparation" else None))):
            return self.stop("引导阶段与回合不一致")
        if obs.rnd is not None and (type(obs.rnd) is not int or obs.rnd != 1):
            return self.stop("训练回合已变化，未继续操作")
        if (page.covered_bench and self.deployment and self.pending=="purchase_bison"
                and self.pending in self.sent and obs.digest and obs.digest not in self.seen
                and obs.guide=="bench" and self.last is not None and page.at>self.last):
            self.seen.add(obs.digest)
            self.last=page.at
            self.evidence=page
            return dict(status="verify")
        if not obs.digest or obs.digest in self.seen or not name:
            self.first = self.evidence = None
            return dict(status="wait")
        self.seen.add(obs.digest)
        if self.last is not None and page.at <= self.last:
            return self.stop("引导画面时间顺序无效")
        self.last = page.at
        if self.pending:
            if self.pending not in self.sent:
                return self.stop("没有收到点击执行结果，未重试")
            if name == self.pending:
                self.evidence = None
                return dict(status="wait")
            if not after(self.pending, page, self.portrait):
                return self.stop("引导变化与预期不符，未继续操作")
            if self.evidence is None:
                self.evidence = page
                return dict(status="verify")
            if self.evidence.covered_bench:
                if name not in ("bench","deploy") or not .2<=page.at-self.evidence.at<=4:
                    self.evidence=page
                    return dict(status="verify")
            elif PAGES.index(name) < PAGES.index(self.evidence.name):
                return self.stop("引导出现回退，未继续操作")
            prior = self.pending
            event = dict(status="confirmed", page=prior, next=name,
                         after=[self.evidence.obs.digest, obs.digest])
            if self.evidence.covered_bench:
                event["coveredBench"]=True
            self.completed.append(prior)
            self.evidence = self.pending = None
            self.current = name
            self.first = page
            if prior == "purchase_bison":
                if not self.deployment:
                    self.closed = "已确认购买拜松，请按引导手动部署"
                self.portrait = None
            return event
        if name != self.current:
            # Explanations may advance on their own. Only move within the same
            # segment, never count an external change as our own action.
            if self.current in CONTROLS or not after(self.current, page, self.portrait):
                return self.stop("引导目标已变化，请重新读取")
            self.first = None
            self.current = name
        if name in ("trait", "purchase_bison") and not _same_card(self.portrait, obs.portrait):
            return self.stop("拜松卡面已变化，未确认购买")
        if name == "deploy" and self.deployment:
            return dict(status="deployment")
        if name in self.sent or name == "deploy":
            return self.stop("引导操作已完成，未重复操作")
        if self.first is None or page.panel != self.first.panel or page.at-self.first.at > 4:
            self.first = page
            return dict(status="observe")
        if page.at - self.first.at < (.20 if name in CONTROLS else .85):
            return dict(status="observe")
        if name in ("preview_bison", "trait", "purchase_bison"):
            if not _same_card(self.first.obs.portrait, obs.portrait):
                return self.stop("两次读取的卡面不一致，未继续操作")
            if name == "preview_bison":
                self.portrait = obs.portrait
        self.pending = name
        before = [self.first.obs.digest, obs.digest]
        self.first = None
        return dict(status="intent", page=name, before=before)


def frame_ocr(tasker, image):
    from harness.screen.capture import recognize
    from maa.pipeline import JOCR
    if image.shape != (720, 1280, 3) or image.dtype != "uint8":
        raise ValueError("训练画面尺寸已变化，已停止")
    values = {}
    fast=getattr(tasker,"desktop_text",None)

    def read(roi, single):
        key = tuple(roi), single
        if key not in values:
            def native():
                return recognize(tasker,image,JOCR(roi=roi,only_rec=single))
            values[key] = fast.tutorial(image,key[0],single,native) if fast else native()
        return values[key]

    return read


def current_page(tasker, image, at):
    read = frame_ocr(tasker, image)
    return identify(image, read, training.inspect(image, read), at)


def run_session(controller, tasker, req, report, guard, foreground, *, clock=time.monotonic,
                wait=None, reader=current_page):
    """Drive one lesson, with the same Maa transport API for live and in-memory tests."""
    course = Course(validate(req), deployment=req.get("firstDeployment",False))
    wait = wait or guard.event.wait
    reason = "引导未变化，已停止。请手动核对当前画面"
    log = []
    started = clock()
    progress = started
    report.doc.update(model="入门引导", lessonSteps=log, controls=0, pages=0)
    report.write("running", "正在复核入门协议引导")
    while True:
        guard.check()
        now = clock()
        if now-started > 180 or now-progress > (20 if course.pending else 15):
            break
        last_frame = clock()
        job = controller.post_screencap().wait()
        if not job.succeeded:
            raise RuntimeError("引导截图失败，未重试操作")
        guard.check()
        image = job.get()
        page = reader(tasker, image, last_frame)
        if (course.deployment and course.pending=="purchase_bison" and page.name is None
                and page.obs.guide=="bench" and reader is current_page):
            page=_bench_witness(page,image,frame_ocr(tasker,image))
        guard.check()
        if clock()-progress > (20 if course.pending else 15) or clock()-started > 180:
            break
        event = course.step(page)
        if event["status"] == "stopped":
            reason = event["reason"]
            break
        if event["status"] == "intent":
            point = target(page)
            name = event["page"]
            record = dict(page=name, kind="control" if name in CONTROLS else "explanation",
                          before=event["before"], state="pending")
            log.append(record)
            report.write("running", "正在操作 · " + label(name), pendingLesson=name, round=page.obs.rnd)
            foreground()
            guard.check()
            if clock()-last_frame > 2 or clock()-started > 180:
                raise RuntimeError("读取引导耗时过长，已放弃本次操作")
            # Persist the pending intent first. Never retry an uncertain input.
            sent = controller.post_click(*point).wait()
            if not sent.succeeded:
                raise RuntimeError("引导点击未确认，未重复操作")
            course.submitted(name)
            record.update(state="submitted", submitMs=round((clock()-last_frame)*1000))
            progress = clock()
            report.write("running", "等待画面确认 · " + label(name))
            guard.check()
        if event["status"] == "confirmed":
            prior = event["page"]
            log[-1].update(state="confirmed", after=event["after"], next=event["next"],
                           verifyMs=round((clock()-progress)*1000))
            if event.get("coveredBench"):
                log[-1]["coveredBench"]=True
            progress = clock()
            counter = "controls" if prior in CONTROLS else "pages"
            report.doc[counter] += 1
            report.write("running", "画面已确认 · " + label(prior), actions=len(course.completed),
                         pendingLesson=None, round=page.obs.rnd)
            if course.closed:
                reason = course.closed
                break
        if (course.deployment and page.name=="deploy" and course.pending is None
                and event["status"] in ("confirmed","deployment")
                and (req["entry"]=="deploy" or "purchase_bison" in course.completed)):
            from desktop_lesson_move import run_deployment
            from desktop_lesson_evidence import open_session
            return run_deployment(controller, tasker, report, guard, foreground, image, last_frame,
                                  clock=clock, wait=wait, started=started, follow_up=True,
                                  evidence=open_session(req,report,guard))
        wait(.9 if page.name and page.name not in CONTROLS and not course.pending else .30)
    guard.check()
    status = "deployment" if course.completed[-1:] == ["purchase_bison"] else "manual"
    report.write("stopped", reason, handoff=status, durationSec=round(clock()-started, 2))
    return status


def start(kit, req, report, guard, adb, renderer):
    from harness.screen import capture
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    validate(req)
    guard.check()
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    capture.configure_tasker("")
    controller = capture.connect(adb, TOKEN, mumu=renderer)
    report.doc["capture"] = "mumu" if renderer else "adb"
    guard.check()
    tasker = capture.load_ocr(controller, kit / "resource")
    guard.check()
    from desktop_text import attach,warm
    report.doc["tutorialWarm"]=warm(tasker,tutorial=True)
    engine=attach(tasker,kit)
    report.doc["tutorialText"]=engine.stats if engine else dict(disabled=True)
    guard.check()
    return run_session(controller, tasker, req, report, guard, guard.foreground)
