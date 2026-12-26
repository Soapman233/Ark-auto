"""Optional squad-10 economic decisions for an attached multiplayer game.

Only a legal candidate returned by the active AlphaArk call is considered.
The adapter decodes the resulting action once. All normal execution guards
still apply. No controller or input methods are exposed by this module.
"""
from contextvars import ContextVar
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from math import isfinite
from pathlib import Path
from time import perf_counter

from desktop_specialist import OfflineSpecialist, THRESHOLD, SQUAD_FEATURES

ROOT=Path(__file__).resolve().parents[1]
HASH="660098d2e99ea7e6b8d47e2542a8cdfe8fbdad0ea7a40651d03bfeb6406b6e17"
PROFILES={"court":("mode_multi_normal","band_bonus","skillfulShip"),
          "leithanien":("mode_multi_funny","band_jesica","lethaniaShip")}
_current=ContextVar("squad10",default=None)


def load(req, style, report):
    if req.get("alliance13",False) is not False:
        from desktop_alliance import preview
        return preview(req,style,report)
    if req.get("squad10",False) is False:
        return None
    key=style.get("id")
    if (req["squad10"] is not True or req.get("mode")!="joint"
            or req.get("device") not in ("adb","pc") or req.get("start") not in ("attach",None,"")
            or req.get("replay") or req.get("source") or req.get("style")!=key
            or key not in PROFILES or style.get("status")!="rules"
            or PROFILES[key]!=(req.get("modeId"),req.get("commander"),style.get("main"))
            or req["commander"]!=style.get("commander") or len(style["core"])!=4
            or not req.get("stageId") or type(req.get("round")) is not int
            or not 1<=req["round"]<=15):
        raise ValueError("squad-10 仅支持已核对指挥官的标准莱塔尼亚和险境四合院整备页")
    # Development uses the frozen training export. Installed copies only
    # accept the model bundled with this release, never a user-supplied path.
    path=ROOT/"client/data/lab/model.json"
    if (ROOT/"tools/build-desktop-squad.mjs").is_file():
        path=ROOT/"runs/desktop-lab/squad-10/model.json"
    specialist=Specialist(path,style,req)
    report.doc.update(squad10Enabled=True,squad10Sha256=HASH,squad10Scored=0,squad10Changed=0,
                      squad10Summary="squad-10 已加载，等待连续回合和专项候选")
    return specialist


@contextmanager
def decision(live):
    model=getattr(live,"squad10",None)
    if model is None:
        yield
        return
    token=_current.set((model,live))
    try:
        yield
    finally:
        _current.reset(token)


def prepare(sc,state,phase):
    pair=_current.get()
    if not pair or pair[1].sc is not sc or phase not in ("econ","offer"):
        return None
    model,live=pair
    live.guard.check()
    try:
        plan=model.plan(live,state,phase)
    except (KeyError,AttributeError,ValueError,IndexError,TypeError,ArithmeticError):
        model.status(live,"资料不完整，保留基础决策")
        return None
    if plan is not None:
        return model,live,plan


def _left(live):
    at=live.prep_deadline()
    return at-perf_counter() if type(at) in (int,float) and isfinite(at) else 0


def _roster(own):
    def identity(p):
        return (p["uid"],p["id"],p["kind"],p.get("row"),p.get("col")) if p else None
    return (sorted(identity(p) for p in own["board"]),
            [identity(p) for p in own["hand"]],[identity(p) for p in own["temp"]])


class Specialist:
    preview=False
    def __init__(self,path,style,req):
        if sha256(path.read_bytes()).hexdigest()!=HASH:
            raise ValueError("squad-10 权重与训练导出不一致")
        self.net=OfflineSpecialist()
        self.net.select(path)
        if self.net._net["plan"]!="squad-10" or self.net._net["features"]!=SQUAD_FEATURES:
            raise ValueError("squad-10 版本或特征不匹配")
        self.style={k:deepcopy(style[k]) for k in ("id","status","commander","core","main")}
        self.key=(req["modeId"],req["commander"],req["stageId"])
        self.game=self.latest=self.previous=self.gate=self.round=None
        self.steps=self.purchases=self.total=0

    def status(self,live,reason):
        summary="squad-10 · "+reason
        if self.gate:
            summary+=f" · 评分 1 次，改选 {self.total} 次"
        live.report.doc["squad10Summary"]=summary

    def ready(self,live,rnd):
        # An actual successful ready flow is the only place that commits
        # previous-round life. Do not synthesize it for a mid-game attach.
        if self.latest and self.latest[:2]==(live.state.game,rnd):
            self.previous=self.latest

    def plan(self,live,state,phase):
        st=live.state
        m,own=state["match"],state["self"]
        r=m["round"]
        sig=(state["config"]["modeId"],own["bandId"],m["stageId"])
        if self.game is None:
            self.game=st.game
        if (st.game!=self.game or sig!=self.key or sig!=(st.mode_id,st.band_id,st.stage_id)
                or live.style["id"]!=self.style["id"] or not live.a.multi
                or live.req.get("alliance13" if self.preview else "squad10") is not True or live.req.get("mode")!="joint"
                or type(r) is not int or not 1<=r<=15 or r!=st.round or st.prep_round!=r
                or type(own["lp"]) is not int or own["lp"]<=0 or st.reconnecting
                or live.facts.get("screen")!="preparation" or live.req.get("finishLayoutOnly")
                or getattr(live,"_ready_attempt",None)==(st.game,r)):
            self.status(live,"对局信息变化，保留基础决策")
            return
        self.latest=(st.game,r,own["lp"])
        if self.gate and not self.gate["take"]:
            return
        if r<(2 if self.preview else 10):
            if self.preview:
                self.status(live,"第 2 回合起检查流派候选")
                return
            self.status(live,"已加载，第 10 回合起检查候选")
            return
        if not self.preview and (not self.previous or self.previous[:2]!=(st.game,r-1)):
            self.status(live,"等待上一回合就绪记录")
            return
        if (st.holdings_round!=r or st.clock_round!=r or st.pending_action or st.dirty_areas
                or st.shop_level_uncertain or getattr(live,"facing_pending",False)
                or st.end_round==r or not live._shop_open or _left(live)<=12
                or any(live.facts.get(k) for k in ("ending","mimic","equipmentReward","upgradePending","levelPreview"))
                or not isinstance(m.get("disabledBonds"),list) or len(own["hand"])!=10
                or len(own["temp"])!=5 or any(b.get("layerReadFailed") for b in own["bonds"] if b)
                or type(own["deployCount"]) is not int or own["deployCount"]!=live.track.deployed_chess_count()
                or not 0<own["deployCount"]<=own["deployCap"] or _roster(own)!=_roster(live.track.to_screen(include_overflow=True)["self"])
                or phase=="econ" and (own["shop"].get("rewardPhase") is not False or own["shop"].get("rewardOffer"))
                or phase=="offer" and not own["shop"].get("rewardOffer")):
            self.status(live,"整备信息或余时不足，保留基础决策")
            return
        if self.round is not None and self.round>r:
            self.status(live,"回合回退，保留基础决策")
            return
        if self.round!=r:
            self.round,self.steps,self.purchases=r,0,0
        if self.preview:
            available=_left(live)-(26 if r in (live.gd.boss_round,live.gd.hidden_round) else 12)
            if available<5 or own["lp"]<8:
                return
            return dict(plan="alliance-13",style=self.style,available=available,
                        biased=live._biased_round==r,sold=list(st.sold_bases))
        return dict(style=self.style,previousLp=self.previous[2],steps=self.steps,total=self.total,
                    purchases=self.purchases,biased=live._biased_round==r,sold=list(st.sold_bases))

    def allow(self,live,state,phase,p):
        from harness.adapters.alpha import decode
        from desktop_candidates import validate_result
        from harness.sidecar import SidecarError
        from desktop_shop_recovery import repeats_paid
        own=state["self"]
        a=p["action"]
        k=a["kind"]
        if ((phase=="offer")!=(k=="offer") or k not in ("buy","offer","end","refresh","level","field","equip","sell")
                or p["kind"] not in ("buy","offer","protect")
                or p["kind"]!="protect" and p["kind"]!=k):
            return False
        if k=="sell":
            # Never turn a protection into a board sale, golden sale, sale of
            # another core, or a sale with equipment attached.
            held=[v for v in own["hand"] if v and v["uid"]==a["uid"]]
            if len(held)!=1 or held[0]["kind"]!="chess" or held[0].get("items"):
                return False
            item=held[0]["id"]
            if live.gd.is_golden(item) or live.gd.chess(item)["name"] in self.style["core"]:
                return False
        if k in ("offer","buy"):
            i=a["idx"]
            shop=own["shop"]
            cards=(shop["rewardOffer"] if k=="offer" else shop)["slots"]
            if type(i) is not int or not 0<=i<len(cards):
                return False
            card=cards[i]
            if (not card or card["kind"]!="chess" or card.get("sold") is not False
                    or type(card.get("price")) is not int or not 0<=card["price"]<=own["funds"]
                    or k=="offer" and card["price"]!=0
                    or p["kind"]!="protect" and live.gd.chess(card["id"])["name"]!=p["name"]):
                return False
            if k=="buy":
                visible=live.observed["self"]["shop"]["slots"][i]
                if (any(visible.get(f)!=card[f] for f in ("kind","id","price","sold"))
                        or repeats_paid(live,state,i)):
                    return False
        try:
            validate_result(state,dict(action=a))
        except SidecarError:
            return False
        _,cmd=decode(a,own)
        left=_left(live)
        boss=self.round in (live.gd.boss_round,live.gd.hidden_round)
        if k=="offer":
            reserve=(26 if boss else 12)+27
        else:
            if k=="buy" and live.clock.buy_reserve(a["idx"],state,boss=boss,track=live.track) is None:
                return False
            reserve=deepcopy(live.clock).reserve(cmd,left,rnd=self.round,boss=boss,view=state,track=live.track)
        return left>reserve

    def choose(self,live,state,phase,base,p):
        live.guard.check()
        # A clock/command filter is authoritative. Preserve it and all
        # original counters if a prediction or an observation is incomplete.
        if not p or "candidateGuard" in base or "openingGuard" in base:
            return base
        if "skip" in p:
            reasons={"pool":"本局核心池不完整","context":"本局盟约或指挥官不匹配",
                     "unavailable":"候选计算不可用","preference":"保留同价偏好"}
            self.status(live,reasons.get(p["skip"],"当前没有专项分歧"))
            return base
        try:
            x=p["x"]
            a,b=p["originalIndex"],p["selectedIndex"]
            pr=p["probability"]
            if (p["style"]!=self.style["id"] or p["round"]!=self.round or p["phase"]!=phase
                    or not all(type(i) is int and 0<=i<base["count"] for i in (a,b)) or a==b
                    or type(pr) not in (int,float) or not 0<=pr<=base["probability"]<=1
                    or base["action"]==p["action"] or x[0]!=self.round or x[1]!=state["self"]["lp"]
                    or x[14]!=self.previous[2]-x[1] or p["kind"] not in ("protect","offer","buy")
                    or x[SQUAD_FEATURES.index(p["kind"])]!=1):
                raise ValueError("invalid proposal")
            first=self.gate is None
            if first:
                self.gate=dict(self.net.probe(self.style["id"],x),round=self.round,features=x)
                live.report.doc["squad10Scored"]=1
            allowed=self.gate["take"] and self.allow(live,state,phase,p)
            record=dict(plan="squad-10",sha256=HASH,style=self.style["id"],kind=p["kind"],
                        name=p["name"],first=first,score=self.gate["score"],scoreRound=self.gate["round"],
                        threshold=THRESHOLD,accepted=allowed,features=x,original=base["action"],
                        originalProbability=base["probability"],alternative=p["action"],
                        probability=pr,originalIndex=a,selectedIndex=b)
        except (KeyError,TypeError,AttributeError,IndexError,ValueError,ArithmeticError,StopIteration):
            self.status(live,"候选核验失败，保留基础决策")
            return base
        live.guard.check()
        result=dict(base,squad10=record)
        if allowed:
            result.update(action=p["action"],probability=pr)
            self.steps+=1
            self.total+=1
            self.purchases+=int(p["kind"]!="protect")
            live.report.doc["squad10Changed"]=self.total
        decision="改选" if allowed else "保留原动作" if not self.gate["take"] else "保护拦截"
        self.status(live,f"{self.gate['score']:.3f} · {p['name']} · {decision}")
        live.report.doc["squad10Last"]=record
        return result
