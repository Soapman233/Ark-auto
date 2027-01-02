"""Revisit the 152 training cohort. Keep the last core by acting *before* sale."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_sale_audit as audit
from ark_sale_effects import VERIFIED
from ark_sale_audit import PIN, FLAGS, MATCH, collect, digest, guard, point, read, replay, require, seal, stock


def target(q,inputs):
    ti,tf,kinds,ptr,ids,logits,items,sig = inputs
    require(sig==q["fingerprint"],"Wrong sale observation")
    p = ptr[q["expected"]]
    candidates = []
    for j,kind in enumerate(kinds):
        pos = ptr[j][0]
        if kind==6 and ptr[j]==p:
            require(ti[pos][11]==2 and ids[j]==q["original"]["code"] and q["x"][5]<q["x"][6],
                    "Field target is not the original held unit")
            candidates.append(dict(kind=kind,index=j,code=ids[j]))
        elif kind==1 and ids[j] and tf[pos][10]:
            t,f = ti[pos],tf[pos]
            price = point._amount(f[2],5)
            require(t[:2]==(2,ids[j]) and not items[j] and not f[5] and 1<=t[5]<=8 and f[3]==1
                    and 0<price<=q["x"][2] and q["x"][3]>0,"Unfunded direct purchase")
            candidates.append(dict(kind=kind,index=j,code=ids[j],slot=t[5]-1,price=price))
    if candidates:
        return max(candidates,key=lambda c:logits[c["index"]])


def register(base):
    root = base/"assessment152/sales"
    plan = read(root/"frozen.json",PIN)
    actor = collect.engine.build(verify=True)
    require(digest(actor)==plan["actor"] and all(digest(Path(__file__).with_name(k))==v
            for k,v in plan["scripts"].items()),"Changed historical adapter")
    tasks = []
    for q in plan["tasks"]:
        home = base/"assessment142/train"/str(q["seed"])
        inputs = point._inputs(home,q["step"])
        choice = target(q,inputs)
        if choice:
            tasks.append(dict(q,direct=choice))
    require(Counter(t["direct"]["kind"] for t in tasks)=={6:22,1:6},"Direct sample drift")
    return dict(**FLAGS,tasks=tasks,plan=PIN,actor=plan["actor"],runner=digest(Path(__file__))),actor


def test_action(q,uid,before,after):
    choice = q["direct"]
    require(after["ok"] is True and before["sold"]==after["sold"],"Failed action")
    code = choice["code"]
    old = {u:(k,z) for u,k,z in before["cards"]}
    new = {u:(k,z) for u,k,z in after["cards"]}
    if choice["kind"]==6:
        require(old[uid]==(code,2) and new[uid]==(code,1) and before["gold"]==after["gold"]
                and set(old)==set(new),"Original UID not deployed")
        return dict(kind="field",uid=uid),uid
    normal,elite = replay.formation.catalog()[2][code]
    added = [u for u in new.keys()-old.keys() if new[u][0]==elite]
    require(code==normal and before["gold"]-after["gold"]==choice["price"] and
            len(added)==1 and old.keys()-new.keys()=={u for u,(k,z) in old.items() if k==code}
            and uid in new and any(k==code for k,z in old.values()),"Missing merge")
    return dict(kind="buy",idx=choice["slot"]),added[0]


def trial(base,root,plan,actor,q,mode):
    import numpy as np
    seed,step = q["seed"],q["step"]
    home = base/"assessment142/train"/str(seed)
    control = base/"assessment152/sales/original"/str(seed)
    dst = root/str(seed)
    mark = dict(step=step,round=q["round"],expected=q["expected"],count=q["count"],
                alternative=q["direct"]["index"])
    launch = guard.pairs.spec_for(home,dst,dict(seed=seed,plan=mark),actor,plan["actor"])
    cfg = launch["settings"]
    require(cfg.pop("ARK_SCOUT")=="labels" and [k for k in cfg if k.startswith("ARK_")]==["ARK_OFFLINE_BRANCH"],
            "Unexpected branch")
    if mode=="launch" or mode=="resume" and not dst.exists():
        guard.collect.run(dst,launch)
    MATCH(guard.read(dst/"plan.json"),launch,"Different invocation")
    holds,ops,finish = collect.receipts(dst,seed)
    a,b = ops[step]
    inputs = point._inputs(dst,step)
    require(not holds and target(q,inputs)==q["direct"],"Changed choice")
    uid = audit.bind(q,a,inputs)["original"]
    action,new_id = test_action(q,uid,a,b)
    MATCH(json.loads(a["act"]),action,"Wrong alternate")
    label = dict(seed=seed,plan=mark,original=dict(kind="sell",uid=uid),changed=action,
                 actions=[2,q["direct"]["kind"]])
    fallback = stock.check_launch(dst,label)
    bands = cfg["ECON_COOP_BANDS"].split(",")
    old,x = guard.audit.trajectory(control,[seed],bands,np)
    new,y = guard.audit.trajectory(dst,[seed],bands,np,plan=mark)
    guard.audit.confirm_prefix(x[seed][1],y[seed][1],mark)
    guard.audit.check_peers(old,new,old.games,new.games,q["round"])
    replay.scout.same_inputs(control,home,control=True)
    replay.settlement(dst,new.games)
    cores = replay.shield.families()
    replay.formation.verify(dst,q,new,ops,finish,dict.fromkeys(ops,0),[],cores)
    sale = audit.follow(q,uid,ops,finish,cores)
    return dict(seed=seed,kind=action["kind"],uid=uid,received=new_id,fallback=fallback,**sale,
                **guard.point.controls.branch.team(new.games,seed)[1],log=digest(dst/"engine.log"),
                games=digest(dst/"games.json"),boards=digest(dst/"boards.jsonl"))


def run(base,mode):
    root = base/"assessment153/direct"
    plan,actor = register(base)
    if mode=="launch":
        root.mkdir(parents=True,exist_ok=False)
    pin = seal(root/"frozen.json",plan,mode=="launch")
    print(pin,flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda q:trial(base,root,plan,actor,q,mode),plan["tasks"]))
    archive = read(base/"assessment152/sales/verified.json",VERIFIED)
    baseline = {v["seed"]:v for v in archive["rows"]}
    for r in rows:
        historical = baseline[r["seed"]]
        require(historical["original"]["ids"]["original"]==r["uid"] and not historical["fallback"],
                "Unbound original sale")
        for k in ("original","other","end"):
            r[k] = {key:historical[k][key] for key in ("hcl","win","hid","uidHeld","fielded","finalFamily")}
    print(seal(root/"verified.json",dict(**FLAGS,plan=pin,archive=VERIFIED,rows=rows),mode!="verify"
               and not (root/"verified.json").exists()))
    for k in ("field","buy"):
        group = [r for r in rows if r["kind"]==k and not r["fallback"]]
        print(k,len(group),{j:sum(r[j] for r in group) for j in
              ("win","hid","hcl","fielded","uidHeld","finalFamily")},
              "hidden", [sum(r[a]["hcl"] for r in group) for a in ("original","other","end")])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    args=cli.parse_args()
    run(args.base.resolve(),args.mode)
