"""Single-use Bison deployment during the local tutorial. No entry, matchmaking or retry."""
from hashlib import sha256
from pathlib import Path

import desktop_bison_probe as bison
import desktop_lesson_board as lesson
import desktop_training as training
from desktop_course import frame_ocr
from desktop_tutorial import observe
from desktop_tutorial_board import direction

KIT = Path(__file__).resolve().parents[1]/".runtime/ark-full/ArkHarness"


class Unconfirmed(RuntimeError):
    """Return control to the player without manufacturing an action receipt."""


def _digest(image):
    if getattr(image,"shape",None) != (720,1280,3) or image.dtype != "uint8":
        raise Unconfirmed("入门训练画面尺寸已变化")
    return sha256(image.tobytes()).hexdigest()


def _legal_green(image, center):
    """A tile activation check, independent of the box alignment used for the camera."""
    x,y = center
    patch = image[y-16:y+16,x-20:x+20]
    if patch.shape != (32,40,3):
        return False
    blue, green, red = patch.astype("int16").transpose(2,0,1)
    return float(((green>100) & (green*5>6*red) & (green*5>6*blue)).mean()) >= .70


def _hud(ocr):
    return all(training.marker(ocr(area, True), value,.95) for area,value in (
        ([140,16,94,35],"入门协议"), ([443,21,74,24],"回合1"), ([791,20,43,28],"25"),
        ([591,12,112,33],"休息一下")))


def _match(tasker,image,templates,roi,threshold):
    from maa.pipeline import JTemplateMatch
    params=JTemplateMatch(template=templates,roi=roi,threshold=[threshold]*len(templates))
    detail=tasker.post_recognition("TemplateMatch",params,image).wait().get()
    if not detail or len(detail.nodes)!=1 or not detail.nodes[0].recognition:
        raise Unconfirmed("拖动标记识别不可用")
    result=detail.nodes[0].recognition
    return result.box if result.hit else None


def _cancel(tasker,image):
    return _match(tasker,image,["deploy/facing-cancel.png","deploy/facing-cancel-alt.png"],
                  [200,40,880,500],.72)


def _picker(image, box):
    from harness.screen.deploy import facing_outline_center
    if box is None:
        return None
    x,y,w,h=box
    return facing_outline_center(image,(x+w//2+166,y+h//2+143))


def _carried(ocr):
    # The lifted card must belong to this tutorial, even after a camera change.
    return (_hud(ocr) and training.marker(ocr([12,178,228,41],False),"拜松",.95)
            and training.marker(ocr([110,216,50,32],True),"55",.90))


def _sold(image,ocr,obs):
    # Only used after entering the deployment page. Purchase receipts still
    # require the original, unoccluded shop observation.
    if obs.change=="slot_empty_funds_1":
        return True
    price=ocr([1002,522,24,21],True)
    return (obs.change is None and obs.guide=="deploy" and obs.rnd==1
            and len(price)==1 and 0<=price[0].score<.5
            and training.marker(ocr([1185,512,42,35],True),"1",.95)
            and not ocr([942,667,139,36],False)
            and image[545:659,956:1076].std(2).mean()<3
            and training.marker(ocr([964,586,104,64],False),"[NOINFO]",.90))


class Reader:
    evidence=None
    def __init__(self,tasker):
        from harness.screen.deploy import read_board, tile_point
        self.tasker=tasker
        self.board=lesson.Reader(KIT).reader
        board=read_board(KIT/"calib/board.m01.json")
        self.points={v:tile_point(board,*bison.TILE,view_name=v) for v in ("shopExpanded","drag")}
        self.source=tuple(self.board.centers[bison.SOURCE])
        if self.source!=(923,482) or self.points!={"shopExpanded":(532,292),"drag":(553,365)}:
            raise Unconfirmed("地图或手牌标定已变化")

    def rejected(self,stage,image,ocr=None,obs=None):
        """A recognition miss is useful only inside a separately verified R1 HUD."""
        try:
            if not self.evidence or not self.evidence.active():
                return
            if ocr is None:
                ocr=frame_ocr(self.tasker,image)
            if not (_hud(ocr) and training.marker(ocr([128,16,115,39],True),"入门协议",.95)):
                return
            if obs is None:
                # Reject menus, exit prompts, interruptions and conflicting guides.
                info=training.inspect(image,ocr)
                kind,rnd=info["kind"],info.get("round")
            else:
                kind,rnd=obs.kind,obs.rnd
            if kind!="trainingHud" or type(rnd) is not int or rnd!=1:
                return
            if stage=="after" and _carried(ocr):
                # The cancel template may have missed a direction panel.
                stage="direction"
            self.evidence.remember(stage,image,diagnostic=True)
        except Exception:
            # Never change gesture control or the original failure on an OCR error.
            return

    def inspect(self,image):
        ocr=frame_ocr(self.tasker,image)
        obs=observe(image,ocr)
        result=self._inspect(image,ocr,obs)
        if self.evidence and not result:
            self.rejected("before" if obs.guide=="deploy" else "after",image,ocr,obs)
        return result

    def _inspect(self,image,ocr,obs):
        from desktop_lesson import identify
        if (obs.kind in ("joint","trainingMenu","interrupted","exitPrompt") or
                obs.rnd is not None and obs.rnd!=1):
            raise Unconfirmed("训练模式或回合已变化")
        phase=lesson.milestone(obs,image,ocr)
        if phase=="battle_transition":
            raise Unconfirmed("已进入作战，缺少第 1 回合完整的部署确认")
        if phase not in (bison.BEFORE,bison.AFTER):
            return None
        if phase==bison.BEFORE and not _sold(image,ocr,obs):
            return None
        if phase==bison.AFTER and identify(image,ocr,obs)!="deployed_trait":
            return None
        result=bison.inspect(self.board,image,phase,allow_marker=True)
        if not result or result["frame"]!=obs.digest:
            return None
        if phase==bison.BEFORE:
            clue=direction(image,self.board.centers,self.board.cells)
            if result["tile"]!=clue.get("candidate"):
                return None
            result["slope"]=clue.get("slope")
            result["chip"]=lesson._chip(image,self.source)
        return result

    def held(self,before,image):
        from desktop_lesson_view import camera
        if _cancel(self.tasker,image) is not None:
            raise Unconfirmed("拖动中出现方向选择框，未移动到目标格")
        name=frame_ocr(self.tasker,image)
        if not training.marker(name([1113,626,151,49],False),"拖拽至此售出",.92):
            return None
        if not _hud(name):
            raise Unconfirmed("拖动画面不是入门协议第 1 回合，已停止")
        if not _carried(name):
            raise Unconfirmed("未在拖动画面核实拜松")
        view=camera(before,image)
        if view not in self.points or not _legal_green(image,self.points[view]):
            return None
        if self.evidence:
            self.evidence.remember("lift",image)
        return view

    def picker(self,image):
        box=_cancel(self.tasker,image)
        if box is None:
            return None
        name=frame_ocr(self.tasker,image)
        if not _carried(name):
            raise Unconfirmed("无法核实朝向面板的回合及干员")
        center=_picker(image,box)
        if center is None:
            raise Unconfirmed("未能定位朝向框中心")
        return center

    def matches(self,image,first,last):
        import numpy as np
        windows={k:image[y-56:y-18,x-20:x+24].mean(2,dtype=np.float32)
                 for k,(x,y) in self.board.cells.items()}
        found=[lesson._appearance(e["chip"],windows) for e in (first,last)]
        if not all(m and m["unique"] and m["tile"]==bison.TILE for m in found):
            return None
        return [m["score"] for m in found]


def _valid(e, digest, phase):
    return (e and e.get("frame")==digest and e.get("phase")==phase
            and e.get("sourceSlot")==bison.SOURCE and e.get("id")==bison.CARD
            and e.get("handChecked")==10 and e.get("boardChecked")==19
            and .8<=e.get("score",0)<=1 and .8<=e.get("tierScore",0)<=1
            and .8<=e.get("otherEmptyMin",0)<=1 and 0<=e.get("targetEmpty",1)<=.2)


class Deployment:
    """Check image evidence on both sides of one bounded Maa touch sequence."""

    def __init__(self, controller, reader, report, guard, foreground, clock, wait, started):
        self.ctl,self.reader,self.report=controller,reader,report
        self.guard,self.foreground,self.clock,self.wait=guard,foreground,clock,wait
        self.started=started
        self.deadline=min(started+180,clock()+18)
        self.record=None
        self.seen=set()
        self.pending=None

    def candidate(self,stage,image):
        if self.reader.evidence:
            # Keep a reference only until this frame is accepted or superseded.
            # A failed lift must not run any extra OCR before touch_up.
            self.pending=stage,image

    def observed(self):
        if self.pending is not None:
            self.reader.evidence.remember(*self.pending)
            self.pending=None

    def finish_evidence(self):
        if self.pending is not None:
            self.reader.rejected(*self.pending)
            self.pending=None
        self.reader.evidence.finish()

    def check(self,until=None):
        self.guard.check()
        now=self.clock()
        if now<self.started or now>self.deadline or until is not None and now>until:
            raise Unconfirmed("首次部署等待超时，请核对当前画面")
        return now

    def capture(self,delay,until=None):
        self.wait(delay)
        at=self.check(until)
        job=self.ctl.post_screencap().wait()
        self.check(until)
        if not job.succeeded:
            raise Unconfirmed("首次部署截图失败")
        image=job.get()
        _digest(image)
        return image,at

    def gate(self,at):
        self.check()
        self.foreground()
        if not 0<=self.check()-at<=2:
            raise Unconfirmed("部署画面已过期")

    def request(self,image,at):
        first=None
        for i in range(16):
            if i:
                image,at=self.capture(.22)
            key=_digest(image)
            if key in self.seen:
                continue
            self.seen.add(key)
            self.candidate("before",image)
            e=self.reader.inspect(image)
            self.check()
            if not _valid(e,key,bison.BEFORE):
                first=None
                continue
            if e.get("tile") is None:  # The guide sometimes hides the shaft during its animation.
                continue
            if (e["tile"]!=bison.TILE or e.get("chip") is None or type(e.get("slope")) not in (float,int)
                    or not 0<e["slope"]<1):
                raise Unconfirmed("引导落点或手牌外观不一致")
            if not first or at-first[0]>4:
                first=at,e
                self.observed()
                continue
            if at<=first[0] or abs(e["slope"]-first[1]["slope"])>.01:
                raise Unconfirmed("两次拖动引导不一致")
            if at-first[0]>=.2:
                self.observed()
                return first[1],e,image.copy(),at
        raise Unconfirmed("未连续确认拜松、空场和引导落点，未拖动")

    def drag(self,first,last,before,at):
        if self.record is not None:
            raise Unconfirmed("已请求首次部署，不重复拖动")
        record=self.record=dict(page="deploy",kind="deployment",state="pending",round=1,
            before=[first["frame"],last["frame"]],sourceSlot=bison.SOURCE,tile=bison.TILE,id=bison.CARD,
            beforeScores=[first["score"],last["score"]],inputs=[],after=[],observations=[])
        self.report.doc["lessonSteps"].append(record)
        self.report.write("running","正在按引导部署拜松",pendingLesson="deploy",round=1)
        self.gate(at)
        start=self.check()
        end=min(self.deadline,start+3)
        x,y=self.reader.source

        def submit(method, point, kind):
            if not method(*point).wait().succeeded:
                raise Unconfirmed("拖动传输未确认，未重试")
            record["inputs"].append(kind)

        try:
            submit(self.ctl.post_touch_down,(x,y),"down")
            self.wait(.1)
            self.gate(at)
            self.check(end)
            submit(self.ctl.post_touch_move,(x,y-80),"lift")
            view=None
            for _ in range(3):
                held,stamp=self.capture(.15,end)
                key=_digest(held)
                if key in self.seen:
                    continue
                self.seen.add(key)
                self.candidate("lift",held)
                view=self.reader.held(before,held)
                self.check(end)
                if view:
                    self.pending=None  # Reader.held already validated and saved it.
                    break
            if not view:
                raise Unconfirmed("未识别到有效拖动画面，未移到战场")
            self.gate(stamp)
            self.check(end)
            record.update(view=view,held=key)
            submit(self.ctl.post_touch_move,self.reader.points[view],"target")
            self.wait(.12)
        finally:
            # Never leave a held contact behind, including on a stop request.
            # Do not press, move, or swipe again after any failure.
            submit(self.ctl.post_touch_up,(),"up")
        record.update(state="submitted",submitMs=round((self.clock()-start)*1000))
        self.report.write("running","已拖动，正在核对落点和朝向")
        self.check(end)

    def face(self,center,at,frames):
        record=self.record
        if (record.get("picker") or record["after"] or record["state"]!="submitted"
                or record["inputs"]!=["down","lift","target","up"]):
            raise Unconfirmed("朝向面板状态已变化，不重复操作")
        x,y=center
        record.update(picker=frames)
        self.report.write("running","已核对方向框，正在选择向右")
        self.gate(at)
        if not self.ctl.post_swipe(x,y,x+182,y,260).wait().succeeded:
            raise Unconfirmed("方向手势未确认，未重试")
        record["inputs"].append("right")
        self.check()
        self.report.write("running","正在复核拜松与朝向")

    def verify(self,first,last):
        record=self.record
        since=self.check()
        picked=None
        last_at=None
        for _ in range(14):
            image,at=self.capture(.22)
            digest=_digest(image)
            if digest in self.seen:
                continue
            self.seen.add(digest)
            self.candidate("direction",image)
            center=self.reader.picker(image)
            self.check()
            if center:
                if record.get("picker"):
                    continue  # Wait for the existing swipe without issuing another.
                point=self.reader.points[record["view"]]
                if max(abs(a-b) for a,b in zip(center,point))>35 or record["after"]:
                    raise Unconfirmed("朝向框偏离目标，未选择方向")
                if not picked:
                    picked=center,at,digest
                    self.observed()
                    continue
                if not .1<=at-picked[1]<=3 or max(abs(a-b) for a,b in zip(center,picked[0]))>8:
                    raise Unconfirmed("朝向框不稳定")
                self.observed()
                self.face(center,at,[picked[2],digest])
                continue
            if picked and not record.get("picker"):
                raise Unconfirmed("朝向框消失，未滑动")
            self.candidate("after",image)
            e=self.reader.inspect(image)
            self.check()
            if not _valid(e,digest,bison.AFTER):
                if record["after"]:
                    raise Unconfirmed("部署后两次画面未能相互确认")
                continue
            if (e.get("tile")!=bison.TILE or e.get("facing")!="RIGHT"
                    or not .8<=e.get("facingScore",0)<=1):
                raise Unconfirmed("拜松的格位或朝向不符")
            matches=self.reader.matches(image,first,last)
            if not matches:
                raise Unconfirmed("目标格与整备区的干员外观不符")
            if last_at is not None and not .2<=at-last_at<=4:
                raise Unconfirmed("部署后两次画面间隔异常")
            last_at=at
            self.observed()
            record["after"].append(digest)
            record["observations"].append(dict(score=e["score"],facingScore=e["facingScore"],
                                               faceScores=matches,remaining=7))
            self.check()
            if len(record["after"])==2:
                self.foreground()
                now=self.check()
                if now-at>2:
                    raise Unconfirmed("部署确认画面已过期")
                record.update(state="confirmed",facing="RIGHT",verifyMs=round((now-since)*1000))
                return
            self.report.write("running","首张部署画面符合预期，等待第二张确认")
        raise Unconfirmed("缺少两张同回合部署后画面，不重复操作")


def run_deployment(controller,tasker,report,guard,foreground,image,at,*,clock,wait,started,
                   follow_up=False,evidence=None):
    from ladder_performance import install_field_budget
    guard.check()
    report.write("running","正在核对第 1 回合拜松和引导落点",round=1)
    install_field_budget(2)
    move=None
    try:
        move=Deployment(controller,Reader(tasker),report,guard,foreground,clock,wait,started)
        move.reader.evidence=evidence
        first,last,before,stamp=move.request(image,at)
        move.drag(first,last,before,stamp)
        move.verify(first,last)
    except Unconfirmed as exc:
        guard.check()
        status="inspectDeployment" if move and move.record else "manual"
        if evidence:
            if move:
                move.finish_evidence()
            else:
                evidence.finish()
            guard.check()
        report.write("stopped",str(exc)+"。请手动核对",handoff=status,durationSec=round(clock()-started,2))
        return status
    except Exception:
        if evidence and move:
            move.finish_evidence()
        raise
    guard.check()
    message="拜松已部署，朝向右，剩余 7 个部署位。请接手后续引导。"
    rnd=1
    counts=dict(actions=report.doc["actions"]+1,controls=report.doc["controls"]+1,pendingLesson=None)
    if follow_up:
        from desktop_lesson_follow import follow
        report.write("running","已确认拜松向右部署。正在查看后续引导，不再操作。",round=1,**counts)
        try:
            result=follow(controller,tasker,report,guard,foreground,clock=clock,wait=wait,started=started)
        except Exception:
            if evidence:
                evidence.finish()
            raise
        report.doc["lessonFollow"]=result
        guard.check()
        if result["status"]=="round2" and result.get("round")==2 and result.get("phase") in ("refresh","upgrade"):
            rnd=2
            hint="刷新商店" if result["phase"]=="refresh" else "升级"
            message=f"已到第 2 回合，当前引导为{hint}。请手动接手。"
        elif result.get("phase")!="deployed_trait" or result.get("status")!="manual":
            rnd=None
            message="第 1 回合已确认部署。后续引导未核实，请接手并重新读取画面。"
    if evidence:
        evidence.finish()
        guard.check()
    report.write("stopped",message,handoff="deployed",round=rnd,**counts,durationSec=round(clock()-started,2))
    return "deployed"
