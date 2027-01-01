"""Reconstruct post-purchase movements from legal candidates and successful simulator receipts."""
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_guard_run as run
import ark_shield as shield
from ark_guard_run import audit, labels, path, point, require
from ark_shield import retain


def move(inputs, c, protected):
    """One-step legal field or a reversible bench of a weaker unarmed non-medic."""
    ti,tf,kinds,ptr,ids,lg,_,_ = inputs
    fields,benches = [],[]
    code = c["code"]
    require(sum(t[:2]==(1,code) for t in ti)==1,"Unbound post-buy operator")
    for i,k in enumerate(kinds):
        if k!=7 and not (k==6 and ids[i]==code):
            continue
        p,other = ptr[i]
        require(0<p<len(ti) and other==-1 and ti[p][:2]==(1,ids[i]),"Wrong unit reference")
        f = tf[p]
        if k==6:
            require(ti[p][11]==2,"Wrong field source")
            fields.append(i)
        elif (ti[p][11]==1 and not any(f[j] for j in (0,4,5,10,17,18))
              and point._amount(f[1],6)<c["tier"] and ids[i] not in protected):
            benches.append(i)
    require(len(fields)<=1,"Ambiguous deployment")
    return fields[0] if fields else max(benches,key=lg.__getitem__,default=None)


def verify_move(before,after,kind,code,uid):
    require(kind in ("bench","field") and after["ok"] is True and
            json.loads(before["act"])==dict(kind=kind,uid=uid) and type(uid) is int and uid>0,
            "No move receipt")
    a,b = (1,2) if kind=="bench" else (2,1)
    require([uid,code,a] in before["cards"] and [uid,code,b] in after["cards"] and
            before["gold"]==after["gold"] and before["sold"]==after["sold"],
            "Unconfirmed inventory movement")


def follow(dst,q,c,trajectory,deploy):
    s,i,r = q["seed"],q["step"],q["round"]
    held,actions,finish = retain.receipts(dst,s)
    require(not held and not retain.raw(dst,b"ARK_SHIELD "),"Unexpected override")
    timings = shield._timings(trajectory,q,actions,retain.raw(dst,b"ARK_COST "))
    before,after = actions[i]
    require(after["ok"] and json.loads(after["act"])==dict(kind="buy",idx=c["slot"])
            and before["gold"]==q["gold"] and after["gold"]==q["gold"]-c["price"],"Wrong charge")
    book = labels.catalog()[2]
    old,new = (retain.inventory(row,book) for row in (before,after))
    code = c["code"]
    require(not any(k in book[code] for k,z in old.values()),"Duplicate family")
    uid = retain.acquired(old,new,book[code],code,False)
    require(new[uid]==(code,2),"Not in hand")
    events = retain.raw(dst,b"ARK_DEPLOY ")
    if deploy:
        moved = False
        for d in (1,2):
            j = i+d
            obs = point._inputs(dst,j)
            k = move(obs,c,shield.families())
            if k is None:
                require(d==1,"Deployment did not follow bench")
                break
            require(d<=len(events) and j in timings and obs[0][0][3:5]==(r,1),"Missing deployment record")
            op = events[d-1]
            kind = "field" if obs[2][k]==6 else "bench"
            actor = json.loads(op["appliedChoice"])["uid"]
            details = dict(step=j,seed=s,round=r,count=len(obs[2]),alternative=k,
                           expected=max(range(len(obs[5])),key=obs[5].__getitem__),code=obs[4][k])
            require(all(op[name]==v for name,v in details.items()) and int(trajectory.a[j])==k
                    and op["appliedChoice"]==actions[j][0]["act"],"Unverified deployment event")
            verify_move(*actions[j],kind,op["code"],actor)
            if kind=="field":
                require(actor==uid and code==op["code"] and len(events)==d,"Wrong deployed UID")
                moved = True
                break
        require(moved==bool(events),"Broken bench sequence")
    else:
        require(not events,"Extra movement")
    terminal = finish[r]["end"]
    return dict(uid=uid,actions=events,instant=bool(events),
                final=any(u==uid and k in book[code] and z==1 for u,k,z in terminal["cards"]),
                kept=any(u==uid and k in book[code] for u,k,z in terminal["cards"]),
                sold=any(json.loads(a["act"])==dict(kind="sell",uid=uid) and b["ok"]
                         for j,(a,b) in actions.items() if j>i and a["round"]==r))


def labels_for(home,root,q):
    import numpy as np
    s = q["seed"]
    c, = q["choices"]
    before,events,bands = labels.base(home,q,np)
    result = {"refresh":labels.observe(home,q,labels.control(q),before,np)}
    followup = {}
    mark = labels.point.receipt(q,c)["plan"]
    base_trace = None
    for name,folder in (("buy","pairs"),("deploy","field")):
        dst = path(root/folder,q,c)
        records = retain.raw(dst,b"ARK_DEPLOY ")
        diff = [v for v in records if v["expected"]!=v["alternative"]]
        changes = tuple((v["step"],v["expected"],v["alternative"]) for v in [mark]+diff)
        trial,ev = audit.trajectory(dst,[s],bands,np,changes=changes)
        audit.confirm_prefix(events[s][1],ev[s][1],mark)
        audit.check_peers(before,trial,before.games,trial.games,q["round"])
        result[name] = labels.observe(dst,q,c,trial,np)
        followup[name] = follow(dst,q,c,trial,name=="deploy")
        if base_trace is None:
            base_trace = ev[s][1]
        else:
            retain.prefix(base_trace,ev[s][1],diff)
            require(followup[name]["uid"]==followup["buy"]["uid"],"Purchase UID drift")
            if not diff:
                audit.match(result[name],result["buy"],"Unchanged selection, different labels")
    return dict(q=q,outcomes=result,tracking=followup)
