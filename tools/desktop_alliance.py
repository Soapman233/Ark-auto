"""Read-only experimental economic scorer for the 13 styles.

The active AlphaArk action is always returned unchanged. A logged suggestion
is neither a controller instruction nor a receipt.
"""
from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite
from desktop_squad import ROOT, Specialist

HASH="ed9bdf7ddafaa003a0aba0d979d1e9955be89d27f122527082e68c65a0389f7d"
MODE="mode_multi_abyss"
BAND="band_bonus"
IDS="court assist xiexu sargon leithanien vision siracusa kjerag ursus precision victoria iberia yan".split()
FEATURES=("bias round lp funds level space field held deployed active layers gap price firstCore priority "
          "support lowHold protect offer buy fieldAction end refresh nativeBand").split()+IDS
INPUTS=[name for name in FEATURES if name!="gap"]


def weights():
    raw=(ROOT/"client/data/alliance-13.json").read_bytes()
    if sha256(raw).hexdigest()!=HASH:
        raise ValueError("13 流派试评权重校验失败")
    model=json.loads(raw)
    if (model["plan"]!="alliance-13" or model["policy"]!="score-only"
            or model["mode"]!=MODE or model["band"]!=BAND or model["schema"]!=INPUTS
            or len(model["weights"])!=len(INPUTS) or not all(map(isfinite,model["weights"]))
            or model["proposalSha256"]!=sha256((ROOT/"tools/desktop_alliance.mjs").read_bytes()).hexdigest()
            or model["catalogSha256"]!=sha256((ROOT/"client/data/styles.json").read_bytes()).hexdigest()
            or set(model["counts"])!=set(IDS) or min(model["counts"].values())<1):
        raise ValueError("13 流派模型与决策组件不匹配")
    return model


def preview(req,style,report):
    sid=style.get("id")
    if (req.get("alliance13") is not True or req.get("squad10",False) is not False
            or req.get("mode")!="joint" or req.get("device") not in ("adb","pc")
            or req.get("start") not in ("attach",None,"") or req.get("replay") or req.get("source")
            or req.get("finishLayoutOnly") or not req.get("stageId")
            or type(req.get("round")) is not int or not 1<=req["round"]<=15
            or (req.get("modeId"),req.get("commander"))!=(MODE,BAND)
            or sid not in IDS or req.get("style")!=sid or style.get("status")!="rules"):
        raise ValueError("13 流派试评仅支持终极模拟中已确认复奏的整备页")
    model=weights()
    actual=next(s for s in json.loads((ROOT/"client/data/styles.json").read_bytes()) if s["id"]==sid)
    if any(actual[k]!=style.get(k) for k in ("core","main","commander")):
        raise ValueError("流派与本地目录不一致")
    report.doc.update(alliance13Enabled=True,alliance13Sha256=HASH,alliance13Scored=0,
                      alliance13Summary="13 流派试评已加载，仅记录首次建议")
    return Preview(model,actual,req)


class Preview(Specialist):
    preview=True

    def __init__(self,model,style,req):
        self.model=model
        self.style={k:deepcopy(style[k]) for k in ("id","status","commander","core","main")}
        self.key=(MODE,BAND,req["stageId"])
        self.game=self.latest=self.previous=self.gate=self.round=None
        self.steps=self.purchases=self.total=0

    def status(self,live,reason):
        if not self.gate:
            live.report.doc["alliance13Summary"]="13 流派试评 · "+reason

    def choose(self,live,state,phase,base,p):
        live.guard.check()
        if self.gate or not p or "candidateGuard" in base or "openingGuard" in base:
            return base
        if "skip" in p:
            self.status(live,{"pool":"核心池不完整","unavailable":"候选不可用","clock":"剩余时间不足",
                              "context":"局内信息变化"}.get(p["skip"],"等待首次经济分歧"))
            return base
        try:
            sid=self.style["id"]
            x,alt,kind=p["x"],p["action"],p["kind"]
            a,b=p["originalIndex"],p["selectedIndex"]
            if (p["style"]!=sid or p["phase"]!=phase or p["round"]!=self.round
                    or not all(type(i) is int and 0<=i<base["count"] for i in (a,b)) or a==b
                    or alt==base["action"] or kind not in ("field","buy","offer","protect")
                    or alt["kind"]!=("end" if kind=="protect" else kind) or (kind=="offer")!=(phase=="offer")
                    or not isinstance(p["name"],str) or not p["name"]
                    or len(x)!=len(FEATURES) or not all(type(v) in (int,float) and isfinite(v) for v in x)
                    or x[0]!=1 or abs(x[1]-self.round/15)>1e-6 or abs(x[2]-state["self"]["lp"]/25)>1e-6
                    or x[-len(IDS):]!=[int(i==sid) for i in IDS]
                    or x[FEATURES.index("fieldAction" if kind=="field" else kind)]!=1):
                raise ValueError("invalid preview")
            model_inputs=[v for key,v in zip(FEATURES,x) if key!="gap"]
            score=sum(v*w for v,w in zip(model_inputs,self.model["weights"]))
            if not isfinite(score):
                raise ValueError("invalid score")
            suggestion=score>self.model["threshold"]
            record=dict(plan="alliance-13",sha256=HASH,style=sid,round=self.round,phase=phase,kind=kind,
                        name=p["name"],score=score,features=x,modelInputs=model_inputs,original=base["action"],alternative=alt,
                        threshold=self.model["threshold"],wouldChange=suggestion,accepted=False)
        except (KeyError,TypeError,ValueError,IndexError,ArithmeticError):
            self.status(live,"候选核验失败")
            return base
        live.guard.check()
        self.gate=dict(take=False)
        action="建议改选" if suggestion else "建议保留原动作"
        live.report.doc.update(alliance13Scored=1,alliance13Last=record,
            alliance13Summary=f"13 流派试评 · 第 {self.round} 回合 · {p['name']} {score:+.2f} · {action}，仅记录")
        return dict(base,alliance13=record)
