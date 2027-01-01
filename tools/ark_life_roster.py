"""Secondary policy with pre-action roles, combat stats and visible bond overlaps."""
from argparse import ArgumentParser
from collections import Counter
from functools import lru_cache
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_life_dev as dev
from ark_life_dev import audit, branch, digest, expansion, fit, labels, point, policy, read, require

ROLES = ("CASTER","MEDIC","PIONEER","SNIPER","SPECIAL","SUPPORT","TANK","WARRIOR")
ADDITIONAL = (*ROLES,"hp","attack","defense","resist","block","interval","melee","flying",
              "sameRole","newRole","sharesBoardBond","sharesHandBond","peakBond","repeated",
              "healthUnderPressure","groundGap")


@lru_cache(maxsize=1)
def catalog():
    vocab = labels.board._vocabulary()[0]
    book = read(labels.board.CHESS)
    return {i:book[k] for i,k in enumerate(vocab,1)}


def traits(card,field,hand,life):
    if card.get("isDiy"):
        return [0.]*len(ADDITIONAL)
    role = card["profession"]
    require(role in ROLES,"Unknown operator")
    stats = card["stats"]
    bonds = set(card["bonds"])
    def overlap(roster):
        counts = Counter(b for x in {r["baseId"]:r for r in roster}.values()
                         for b in x["bonds"] if b in bonds)
        return len(counts),max(counts.values(),default=0)
    board_count,peak = overlap(field)
    hand_count,_ = overlap(hand)
    melee = int(card["position"]=="MELEE")
    hp = stats["maxHp"]/3500
    same = sum(r["profession"]==role for r in field)
    return [*(int(role==t) for t in ROLES),hp,stats["atk"]/1000,stats["def"]/500,
            stats["res"]/30,stats["blockCnt"]/3,stats["bat"]/3,melee,int(bool(card["canHitFly"])),
            same/3,int(not same),board_count/2,hand_count/2,peak/4,
            int(any(r["baseId"]==card["baseId"] for r in field+hand)),hp*int(life<=5),
            melee*int(sum(r["position"]=="MELEE" for r in field)<3)]


def extra(folder,q):
    ti,_,kinds,ptr,ids,_,_,fp = point._inputs(folder,q["step"])
    require(fp==q["fingerprint"],"Different preparation")
    book = catalog()
    groups = {z:[book[t[1]] for t in ti if t[0]==1 and t[11]==z] for z in (1,2)}
    require(len(groups[1])==q["units"],"Different board")
    rows = {}
    for c in q["choices"]:
        i = c["index"]
        values = [0.]*len(ADDITIONAL)
        if c["kind"]=="buy":
            require(kinds[i]==1 and ids[i]==c["code"] and ti[ptr[i][0]][5]==c["slot"]+1,
                    "Unbound operator")
            values = traits(book[ids[i]],groups[1],groups[2],q["life"])
        require(len(values)==len(ADDITIONAL) and all(map(policy.number,values)),"Invalid card traits")
        rows[i] = values
    return rows


def choose(model,o,additional):
    policy.validate(o)
    require(model["features"]==list(policy.FEATURES+ADDITIONAL) and model["offline"] is True
            and model["rule"]==policy.RULE,"Wrong model")
    scores = [policy.score(model["heads"][c["kind"]],o,c,additional[c["index"]]) for c in o["choices"]]
    best = max((s for s in scores if not s["veto"]),key=lambda s:s["gain"],default=None)
    return dict(index=best["index"] if best else None,kind=best["kind"] if best else "refresh",scores=scores)


def ambiguity(q,extras):
    o = policy.observation(q)
    def count(use):
        groups = {}
        for c in o["choices"]:
            if c["kind"]=="buy":
                key = tuple(policy.features(o,c)+(extras[c["index"]] if use else []))
                groups.setdefault(key,set()).add(c["code"])
        return int(any(len(group)>1 for group in groups.values()))
    return count(False),count(True)


def freeze(prior,root,batch,mode):
    base = fit.load_model(batch)
    data = read(batch/"labels.json")["data"]
    extras,amb = {},[]
    for r in data:
        q = r["q"]
        s = q["seed"]
        src = prior/"train"/str(s)
        if not src.is_dir():
            src = root/"extra/refresh"/str(s)
        extras[s] = extra(src,q)
        amb.append(ambiguity(q,extras[s]))
    model = dict(fit.fit(data,extras=extras,additional=ADDITIONAL),base=digest(batch/"model.json"),
                 script=digest(Path(__file__)),catalog=digest(labels.board.CHESS))
    expansion.seal(batch/"roster.json",model,mode)
    folder = batch/"development"
    fixed = read(folder/"forecast.json")
    require(fixed["model"]==model["base"],"Changed base model")
    predictions = []
    for q,p in zip(fixed["tasks"],fixed["forecasts"],strict=True):
        s = q["seed"]
        obs = policy.observation(q)
        audit.match(policy.choose(base,obs),p["prediction"],"Base drift")
        decision = choose(model,obs,extra(prior/"development"/str(s),q))
        predictions.append(dict(seed=s,decision=decision,picks=dict(roster=decision["index"])))
    plan = dict(weights=digest(batch/"roster.json"),ambiguousBefore=sum(x for x,y in amb),
                ambiguousAfter=sum(y for x,y in amb),control=digest(folder/"forecast.json"),
                predictions=predictions,development=True,independent=False)
    expansion.seal(folder/"roster-forecast.json",plan,mode)
    print(plan["ambiguousBefore"],plan["ambiguousAfter"],Counter(p["decision"]["kind"] for p in predictions))
    return plan


def score(prior,folder,mode):
    plan = read(folder/"roster-forecast.json")
    require(plan["control"]==digest(folder/"forecast.json") and plan["weights"]==digest(folder.parent/"roster.json"),
            "Changed prediction file")
    fixed = read(folder/"forecast.json")
    controls = {s:dev.control(prior/"development"/str(s),s) for s in fixed["openings"]}
    require(read(folder/"report.json")["cases"]==digest(folder/"cases.json"),"Changed cases")
    rows = read(folder/"cases.json")
    result = dev.score(rows,plan["predictions"],controls,"roster")
    result["different"] = sum(a["decision"]["index"]!=b["prediction"]["index"]
                              for a,b in zip(plan["predictions"],fixed["forecasts"],strict=True))
    expansion.seal(folder/"roster-score.json",result,mode)
    print(result)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("prior","root","batch"):
        cli.add_argument(name,type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--score",action="store_true")
    a = cli.parse_args()
    mode = "launch" if a.save else "verify"
    if a.score:
        score(a.prior.resolve(),a.batch.resolve()/"development",mode)
    else:
        freeze(a.prior.resolve(),a.root.resolve(),a.batch.resolve(),mode)
