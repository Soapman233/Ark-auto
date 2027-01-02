"""Train on disjoint high-difficulty blocks. Compare only predeclared incremental decisions."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_growth_audit as audit
import ark_move_experiment as previous
import ark_move_policy as policy
import ark_move_review as review
import ark_paired
from ark_move_experiment import FLAGS
from ark_own_experiment import GROUPS, require, read, seal
from ark_scout_collect import digest, play

TRAIN_141 = "3065f67c661336cc2d9fbc481ffb6b8c5688419aa63cb8dbb4f71b349438cbad"
ARMS = ("gated","right","tight","low","stable","eligible","raw")
SPEC = dict(primary="gated",arms=list(ARMS),nominalMs=60000,lowerMs=31000,
            score=1.,lowerScore=.95,recheckMs=1000,side="bossLeft",device="pc",
            absent="keep",fallback="keep in development, exclude from fitting",
            frozenInput=True,syntheticClock=True,syntheticScores=True)


def verified(archive,root,split,pin):
    exe,plan = audit.source(archive,root,split)
    data = read(root/split/"verified.json",pin)
    require(data["plan"]==audit.PINS[split] and data["split"]==split and data["inventory"]==audit.INVENTORY
            and data["auditor"]==digest(Path(audit.__file__)) and all(data[k]==v for k,v in FLAGS.items()),
            "Wrong audit")
    for g,r in zip(plan["groups"],data["rows"],strict=True):
        require(all(r[k]==v for k,v in g.items()) and
                ("targets" in r)==(split=="train" and "boards" in r),"Unexpected labels or group")
    require(data["quarantined"]==[r["seed"] for r in data["rows"] if r["fallback"]],"Changed exclusions")
    return data["rows"],exe,plan


def frame(root,split,row):
    raw = (root/split/str(row["seed"])/"boards.jsonl").read_bytes()
    require(sha256(raw).hexdigest()==row["frames"],"Changed holdings or links")
    own = audit.frame(raw,row["seed"])
    require(own["a"]["board"]==row["boards"][0] and own["q"]["st"]["stage"]==row["stage"],
            "Unknown original formation")
    st = own["q"]["st"]
    owners = {p["o"] for p in [*st["hand"],*(v for _,v in st["board"])] if p and p["k"]=="token"}
    return own["a"]["links"],owners


def choose(model,boards,stage,links,owners):
    """Receives no opening, group, real partner, eligibility flag or payoff."""
    f = policy.Frame(stage,SPEC["side"],SPEC["device"],True,True,True,False,False,False,
                     dict.fromkeys(policy.SCORES,SPEC["score"]),61000,200,SPEC["nominalMs"],100)
    evidence = []
    raw = [0.]
    for target in boards[1:]:
        old,new = policy.moved(boards[0],target)
        evidence.append(review.Evidence(old[0],old[1],new[1],new[2],True,True,1.,1.,1.,SPEC["recheckMs"]))
        raw.append(policy.predict(model,boards[0],target)["delta"])
    cases = dict(gated=f,right=replace(f,side="bossRight"),tight=replace(f,hud_ms=SPEC["lowerMs"]),
                 low=replace(f,scores=dict.fromkeys(policy.SCORES,SPEC["lowerScore"])))
    details = {}
    for key,view in cases.items():
        decision = review.evaluate(model,boards,view,links=links,owners=owners,evidence=evidence)
        require(decision["reason"] in ("review","retain"),"Unsupported observation")
        details[key] = decision
    action = {k:answer["index"] for k,answer in details.items()}
    rank = details["gated"]["ranking"]
    def best(indices):
        return max([0,*indices],key=raw.__getitem__)
    action["stable"] = best(r["index"] for r in rank if r["veto"] in (None,"cost"))
    action["eligible"] = best(r["index"] for r in rank if "delta" in r)
    action["raw"] = best(range(1,len(boards)))
    require(tuple(action)==ARMS,"Unregistered arm")
    return dict(action=action,details=details,raw=raw)


def prepare(archive,root,pin,mode):
    base,_,_ = previous.verified(archive,root.parent/"assessment141","train",TRAIN_141)
    extra,exe,plan = verified(archive,root,"train",pin)
    train = base+[r for r in extra if not r["fallback"]]
    model = policy.fit(train)
    gains = [r["seed"] for r in train if "targets" in r and not r["hcl"] and any(r["targets"])]
    losses = [r["seed"] for r in train if "targets" in r and r["hcl"] and not all(r["targets"])]
    code = {p.name:digest(p) for p in (Path(__file__),Path(audit.__file__),Path(policy.__file__),
                                      Path(previous.__file__),Path(review.__file__))}
    content = dict(**FLAGS,registration=SPEC,prior=TRAIN_141,train=pin,model=model,sources=code,
                   gainedOpenings=gains,lostOpenings=losses)
    uid = seal(root/"model.json",content,mode=="train")
    print("model",uid,"openings",len(train),"eligible",model["full"]["games"],
          "actions",model["full"]["actions"],"gains",len(gains),"losses",len(losses),
          "fold support",[model["folds"][k]["gains"] for k in GROUPS],flush=True)
    return model,uid,extra,exe,plan


def forecast(root,rows,model,uid,pin,save):
    predictions = []
    for r in rows:
        if r["fallback"] or "boards" not in r:
            result = dict(action=dict.fromkeys(ARMS,0))
        else:
            links,owners = frame(root,"development",r)
            result = choose(model,r["boards"],r["stage"],links,owners)
        predictions.append(dict(seed=r["seed"],**result))
    key = seal(root/"forecast.json",dict(**FLAGS,model=uid,development=pin,registration=SPEC,rows=predictions),save)
    print("forecast",key,Counter(k for row in predictions for k,i in row["action"].items() if i),flush=True)
    return predictions,key


def replay(root,rows,exe,plan,tasks,mode,jobs):
    split = plan["split"]
    def one(task):
        index,i = task
        row = rows[index]
        g = plan["groups"][index]
        seed = row["seed"]
        prior = root/split/str(seed)
        require(seed==g["seed"] and not row["fallback"] and digest(prior/"engine.log")==row["record"]
                and digest(prior/"games.json")==row["settlement"]
                and digest(prior/"boards.jsonl")==row["frames"],"Unbound control")
        folder = root/("replay-"+split)/f"{seed}-{i}"
        require(play(exe,folder,plan,g,mode,i) is None,"Changed game had fallback")
        after = audit.check(folder,exe,plan,g,i,prior)
        require(after["win"] is row["win"] and after["hid"] is row["hid"] and after["boards"]==row["boards"]
                and after["stage"]==row["stage"],"Changed control")
        if split=="train":
            require(row["targets"][i] is after["hcl"],"Training effect not reproduced")
        return dict(seed=seed,action=i,hcl=after["hcl"],record=after["record"],settlement=after["settlement"])
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(one,tasks))


def confirm(root,rows,exe,plan,uid,mode,jobs):
    tasks = [(k,i) for k,r in enumerate(rows) if not r["fallback"]
             for i,y in enumerate(r.get("targets",[])) if i and r["hcl"] is not y]
    run_mode = "launch" if mode=="train" else "resume" if mode=="resume-train" else "verify"
    receipts = replay(root,rows,exe,plan,tasks,run_mode,jobs)
    key = seal(root/"confirmed.json",dict(**FLAGS,model=uid,receipts=receipts),run_mode!="verify")
    print("training differences",len(receipts),key,flush=True)


def evaluate(root,rows,exe,plan,pred,key,mode,jobs):
    tasks = [(k,i) for k,p in enumerate(pred) for i in sorted(set(p["action"].values())-{0})]
    receipts = replay(root,rows,exe,plan,tasks,mode,jobs)
    lookup = {(r["seed"],r["action"]):r["hcl"] for r in receipts}
    require(len(lookup)==len(tasks),"Duplicate replay")
    def metric(arm,group=None):
        pairs = [(r,p["action"][arm]) for r,p in zip(rows,pred,strict=True) if not group or r["cohort"]==group]
        prev = [r["hcl"] for r,i in pairs]
        after = [lookup[r["seed"],i] if i else r["hcl"] for r,i in pairs]
        return dict(hcl=ark_paired.paired(prev,after),changed=sum(i>0 for r,i in pairs))
    results = {k:metric(k) for k in ARMS}
    out = dict(**FLAGS,forecast=key,registration=SPEC,replays=len(tasks),receipts=receipts,
               results=results,teams={g:{k:metric(k,g) for k in ARMS} for g in GROUPS},
               main=sum(r["win"] for r in rows),entry=sum(r["hid"] for r in rows),
               fallbacks=[r["seed"] for r in rows if r["fallback"]])
    uid = seal(root/"development.json",out,mode!="verify")
    print("development",uid,len(tasks),"unique replays",flush=True)
    for k,v in results.items():
        print(k,v["changed"],v["hcl"],flush=True)


if __name__=="__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("root",type=Path)
    p.add_argument("mode",choices=("train","resume-train","launch","resume","verify"))
    p.add_argument("--train-pin",required=True)
    p.add_argument("--dev-pin")
    p.add_argument("--jobs",type=int,choices=range(1,9),default=5)
    args = p.parse_args()
    archive,root = args.archive.resolve(),args.root.resolve()
    model,uid,rows,exe,plan = prepare(archive,root,args.train_pin,args.mode)
    confirm(root,rows,exe,plan,uid,args.mode,args.jobs)
    if args.mode not in ("train","resume-train"):
        rows,exe,plan = verified(archive,root,"development",args.dev_pin)
        pred,key = forecast(root,rows,model,uid,args.dev_pin,args.mode=="launch")
        evaluate(root,rows,exe,plan,pred,key,args.mode,args.jobs)
