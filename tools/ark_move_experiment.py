"""Train, freeze and replay the incremental move model. Uses only 134 training and development lists."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_move_audit as audit
import ark_move_policy as policy
import ark_paired
from ark_own_experiment import require, read, samples, seal
from ark_scout_collect import digest, play
from ark_route_cost import active_links

FLAGS = dict(offline=True,deployed=False,deviceInputs=0,independent=False,verifiedLive=False)
SETTINGS = ("gated","right","tight","low","raw")
DEV_SOURCES = "17855d5ba5bd5d7f59406fe90b363a27102106473694c50c04bfb10c9d6346cb"


def verified(archive,root,split,pin):
    exe,plan = audit.manifest(archive,root,split)
    data = read(root/split/"verified.json",pin)
    require(data["plan"]==digest(root/split/"frozen.json") and data["split"]==split
            and data["auditor"]==digest(Path(audit.__file__))
            and all(data[k]==v for k,v in FLAGS.items()),"Wrong audit")
    for g,row in zip(plan["groups"],data["rows"],strict=True):
        require(all(row[k]==v for k,v in g.items())
                and ("targets" in row)==(split=="train" and "boards" in row),"Cross-split data")
    return data["rows"],exe,plan


def train(archive,root,pin,save):
    rows,_,_ = verified(archive,root,"train",pin)
    model = policy.fit(rows)
    fold_metrics = {}
    gained,lost,changed = [],[],[]
    for g in policy.GROUPS:
        scores = []
        for r in rows:
            if r["cohort"]!=g:
                continue
            if "boards" in r:
                gains = sum(t and not r["hcl"] for t in r["targets"])
                losses = sum(r["hcl"] and not t for t in r["targets"])
                gained.append(gains)
                lost.append(losses)
                if gains or losses:
                    changed.append(dict(seed=r["seed"],gains=gains,losses=losses))
                estimates = [policy.probabilities(model["folds"][g],policy.features(r["boards"][0],b))
                             for b in r["boards"][1:]]
                order = [0.]+[x-y for x,y in estimates]
                chosen = max(range(len(order)),key=order.__getitem__)
                scores.append((chosen,int(r["targets"][chosen])-int(r["hcl"])))
        fold_metrics[g] = dict(n=len(scores),changed=sum(i>0 for i,v in scores),
                               gain=sum(v>0 for i,v in scores),loss=sum(v<0 for i,v in scores))
    sources = {p.name:digest(p) for p in (Path(__file__),Path(policy.__file__),Path(audit.__file__),
               Path(audit.moves.__file__),Path(audit.moves.personal.__file__))}
    result = dict(**FLAGS,sources=sources,train=pin,model=model,foldMetrics=fold_metrics,
                  gained=sum(gained),lost=sum(lost),differentials=changed)
    uid = seal(root/"move-model.json",result,save)
    print("model",uid,"gain/loss branches",sum(gained),sum(lost),
          "openings",len(changed),"holds",fold_metrics,flush=True)
    return model,uid


def select(model,boards,stage,links,owners):
    # All frames here are hypothetical. Even the optimistic arm presupposes
    # a completed, independently observed and reconciled original formation.
    frame = policy.Frame(stage,"bossLeft","pc",True,True,True,False,False,False,
                         dict.fromkeys(policy.SCORES,1.),61000,200,60000,100)
    contexts = dict(gated=frame,right=replace(frame,side="bossRight"),
                    tight=replace(frame,hud_ms=31000),
                    low=replace(frame,scores=dict.fromkeys(policy.SCORES,.95)))
    baseline = boards[0]
    avoid = {p[5] for p in baseline if p[3]=="token"} | set(owners)
    avoid.update(uid for pair in active_links(baseline,links) for uid in pair)
    choices = [i for i,b in enumerate(boards[1:],1) if policy.moved(baseline,b)[0][0] not in avoid]
    subset = [baseline]+[boards[i] for i in choices]
    action,detail = {},{}
    for k,f in contexts.items():
        answer = policy.rank(model,subset,f)
        require(answer["reason"] in ("review","retain"),"Invalid counterfactual decision")
        action[k] = ([0]+choices)[answer["index"]]
        detail[k] = answer
    for f in (replace(frame,own=False),replace(frame,confirmed=False),replace(frame,unresolved_sale=True),
              replace(frame,sale_required=True),replace(frame,hud_ms=30100),
              replace(frame,scores={}),replace(frame,conflict=True)):
        rejected = policy.rank(model,subset,f)
        require(not rejected["index"] and not rejected["ranking"],"Safety bypass")
    # Unrestricted score without any UI claim. Do not allow this diagnostic
    # to become the winner by observing the development score.
    raw = [0.]+[policy.predict(model,baseline,b)["delta"] for b in boards[1:]]
    action["raw"] = max(range(len(raw)),key=raw.__getitem__)
    return dict(action=action,detail=detail,raw=raw,allowed=choices)


def confirmed_frame(raw, stamp, row):
    from hashlib import sha256
    require(sha256(raw).hexdigest()==stamp,"Changed inventory or links")
    records = [json.loads(l) for l in raw.splitlines()[-4:]]
    own, = [z for z in records if z["q"]["st"]["round"]==15 and z["q"]["st"]["band"]=="band_bonus"]
    require(own["a"]["board"]==row["boards"][0] and own["q"]["st"]["seed"]==row["seed"]
            and own["q"]["st"]["stage"]==row["stage"],"Unconfirmed starting board")
    return own


def forecast(model,model_pin,archive,root,rows,dev_pin,save):
    # Read links and held token owners only from the pinned pre-existing
    # source frames. A replacement hand could otherwise enable a new move.
    anchors = read(archive.parent/"assessment140/strict/development.json",DEV_SOURCES)
    stamps = {v["seed"]:v["source"] for v in anchors["rows"]}
    require(set(stamps)=={r["seed"] for r in rows if "boards" in r},"Incomplete frame evidence")
    decisions,elapsed = [],[]
    for row in rows:
        seed = row["seed"]
        if "boards" not in row:
            decisions.append(dict(seed=seed,action=dict.fromkeys(SETTINGS,0)))
            continue
        path = archive/"development"/str(seed)/"boards.jsonl"
        own = confirmed_frame(path.read_bytes(),stamps[seed],row)
        t = perf_counter_ns()
        st = own["q"]["st"]
        pieces = [v for _,v in st["board"]]+st["hand"]
        owners = {v["o"] for v in pieces if v and v["k"]=="token"}
        data = select(model,row["boards"],row["stage"],own["a"]["links"],owners)
        elapsed.append((perf_counter_ns()-t)//1000)
        decisions.append(dict(seed=seed,**data))
    key = seal(root/"forecast.json",dict(**FLAGS,model=model_pin,development=dev_pin,rows=decisions,
               primary="gated",syntheticClock=True,syntheticScores=True,frames=DEV_SOURCES),save)
    if save:
        seal(root/"timing.json",dict(forecast=key,diagnosticUs=elapsed),True)
    print("forecast",key,Counter(k for r in decisions for k,j in r["action"].items() if j),flush=True)
    return decisions,key


def review(archive,root,rows,exe,plan,decisions,key,mode,jobs):
    old,_ = samples(archive,False)
    tasks = []
    for g,x,r,p in zip(plan["groups"],old,rows,decisions,strict=True):
        require(p["seed"]==g["seed"]==r["seed"]==x["seed"],"Pair order")
        for i in sorted(set(p["action"].values())-{0}):
            tasks.append((g,x,r,i))
    def one(task):
        g,x,r,i = task
        seed = g["seed"]
        folder = root/"replay"/f"{seed}-{i}"
        require(play(exe,folder,plan,g,mode,i) is None,"Replay fallback")
        check = audit.check(archive/"development",exe,plan,g,x,folder,i)
        require(check["boards"]==r["boards"] and check["stage"]==r["stage"],"Different proposals")
        return (seed,i),check
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = dict(pool.map(one,tasks))
    def metric(k,group=None):
        pairs = [(r,p["action"][k]) for r,p in zip(rows,decisions,strict=True)
                 if group is None or r["cohort"]==group]
        base = [r["hcl"] for r,i in pairs]
        after = [results[r["seed"],i]["hcl"] if i else r["hcl"] for r,i in pairs]
        return dict(hcl=ark_paired.paired(base,after),main=sum(r["win"] for r,i in pairs),
                    entry=sum(r["hid"] for r,i in pairs),changed=sum(i>0 for r,i in pairs))
    out = dict(**FLAGS,forecast=key,primary="gated",replays=len(results),syntheticClock=True,syntheticScores=True,
               results={k:metric(k) for k in SETTINGS},
               teams={g:{k:metric(k,g) for k in SETTINGS} for g in policy.GROUPS},
               receipts=[dict(seed=s,action=i,hcl=r["hcl"],record=r["record"],settlement=r["settlement"])
                         for (s,i),r in results.items()])
    seal(root/"development.json",out,mode!="verify")
    for k,r in out["results"].items():
        print(k,r,flush=True)


if __name__=="__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("root",type=Path)
    p.add_argument("mode",choices=("train","launch","resume","verify"))
    p.add_argument("--train-pin",required=True)
    p.add_argument("--dev-pin")
    p.add_argument("--jobs",type=int,choices=range(1,9),default=5)
    args = p.parse_args()
    archive,root = args.archive.resolve(),args.root.resolve()
    model,key = train(archive,root,args.train_pin,args.mode=="train")
    if args.mode!="train":
        rows,exe,plan = verified(archive,root,"development",args.dev_pin)
        decisions,key = forecast(model,key,archive,root,rows,args.dev_pin,args.mode=="launch")
        review(archive,root,rows,exe,plan,decisions,key,args.mode,args.jobs)
