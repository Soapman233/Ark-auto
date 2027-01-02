"""One sale at a time after a level-up. Offline, no controller or inventory mutation."""
from math import isfinite
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_fund_policy as prior
from ark_fund_policy import point, level, GROUPS, HEADS, FLAGS, require
from ark_move_policy import _fit

VERSION = "ark-prefix-1"
FIELDS = ("round","life","price","shortfall","copies","fieldCopies","rosterCores","spareRack",
          "gear","tier","advantage","giftSlots","otherMerges")
FEATURES = (*FIELDS,"step","left","options","gold","room","sale","hand","ordinary","samePrice",
            "protected","last","tierOld","pairOld","linked","armed","tierNew","pairNew","ageNew",
            "priceGap","otherTarget")
RULE = dict(prior.RULE,onlyReplaceSell=True)


def observe(q,data,i,cores,pre):
    """Read only the just-observed post-upgrade state and the pre-upgrade decision."""
    s = prior.state(pre)
    require(type(i) is int and 1<=i<=s["shortfall"] and pre[:len(q["x"])]==q["x"],"Wrong sale step")
    new,count = point.step(q,data,i,cores)
    ti,tf,kinds,ptr,ids,logits,_,pin = data
    top = point.proposal(data)
    _,fresh = point.source(data,new,2)
    sale = kinds[top]==2
    if sale:
        unit,f = point.source(data,top,2)
    else:
        unit,f = (0,)*12,(0.,)*32
    other = {t[1] for t,z in zip(ti,tf,strict=True) if t[0]==2 and t[1]!=q["code"] and z[10]==1 and not z[5]}
    family = cores.get(ids[top]) if sale else None
    last = bool(family) and sum(t[0]==1 and t[1] in family for t in ti)==1
    x = [*(s[k] for k in FIELDS),i,s["shortfall"]-i+1,count,point._amount(tf[0][1],20),
         point._amount(tf[0][9],10),int(sale),int(unit[11]==2),
         int(sale and not any(f[k] for k in (0,5,10)) and ids[top] not in point.SPECIAL),
         int(point._amount(f[8],6)==1),int(bool(family)),int(last),point._amount(f[1],6),
         int(f[2]>.5),int(bool(f[17] or f[18])),int(any(unit[2:5])),point._amount(fresh[1],6),
         int(fresh[2]>.5),point._amount(fresh[6],14),logits[top]-logits[new],int(ids[new] in other)]
    state(x)
    return dict(x=x,expected=top,alternate=new,pin=pin)


def state(x):
    require(type(x) is list and len(x)==len(FEATURES) and all(
        type(v) in (int,float) and isfinite(v) and abs(v)<1e6 for v in x),"Invalid funding features")
    s = dict(zip(FEATURES,x,strict=True))
    require(all(type(v) is int and v>=0 for k,v in s.items() if k not in ("priceGap","advantage"))
            and 1<=s["round"]<=14 and 1<=s["step"]<=s["shortfall"]<=3
            and s["left"]==s["shortfall"]-s["step"]+1==s["price"]-s["gold"]
            and s["options"]>=s["left"] and s["priceGap"]>=0 and 0<s["room"]<=10
            and s["last"]<=s["protected"]<=s["sale"]<=1
            and all(s[k]<=1 for k in ("ordinary","hand","samePrice","pairOld","linked","armed",
                                       "pairNew","otherTarget")),"Inconsistent sale observation")
    return s


def fit(rows,omit):
    # Multiple decision points sharing a start have total weight one.
    games = [r for r in rows if r["cohort"] not in omit and r["steps"]]
    require({r["cohort"] for r in games}==set(GROUPS)-set(omit),"Missing training team")
    heads = {}
    for k in HEADS:
        data = [(r["cohort"],[(v["x"],v["labels"][k]) for v in r["steps"]]) for r in games]
        gains,losses = (sum(any(y==target for x,y in points) for g,points in data) for target in (1,-1))
        heads[k] = dict(gains=gains,losses=losses,net=_fit(data) if gains and losses else None)
    return dict(exclude=sorted(omit),count=len(games),heads=heads)


def train(rows,held=None):
    require(held is None or held in GROUPS,"Unknown holdout")
    require(len({r["seed"] for r in rows})==len(rows) and all(
        r["cohort"] in GROUPS and type(r["seed"]) is int and
        all(state(v["x"]) and all(type(y) is int and y in (-1,0,1) for y in v["labels"].values())
            and set(v["labels"])==set(HEADS) for v in r["steps"]) for r in rows),"Bad training data")
    omit = [] if held is None else [held]
    return dict(**FLAGS,held=held,version=VERSION,features=list(FEATURES),rule=RULE,full=fit(rows,omit),
                votes={g:fit(rows,omit+[g]) for g in GROUPS if g!=held})


def predict(net,x):
    state(x)
    held = net["held"]
    require(net["version"]==VERSION and net["rule"]==RULE and net["features"]==list(FEATURES)
            and (held is None or held in GROUPS) and set(net["votes"])==set(GROUPS)-{held}
            and all(net[k] is v for k,v in FLAGS.items()),"Unbound sale fit")
    omit = [] if held is None else [held]
    main = level.score(net["full"],x,omit,1)
    votes = [level.score(v,x,omit+[g],1) for g,v in net["votes"].items()]
    return dict(**main,minSupport=min(v["support"] for v in [main,*votes]),total=len(votes),
                votes=sum(v["delta"]>v["cost"] for v in votes))


def choose(pre,x,value,view):
    """Never replace another action with a sale. Keep the full chain and Ready budget."""
    s = state(x)
    base = prior.state(pre)
    require(all(base[k]==s[k] for k in FIELDS),"Changed opening")
    result = prior.choose(pre,value,view)
    if not result["feasible"]:
        return result
    if (not all(s[k] for k in ("sale","hand","ordinary","samePrice")) or s["otherTarget"]):
        return dict(result,arm="original",reason="seller",feasible=False)
    return result
