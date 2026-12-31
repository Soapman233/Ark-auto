"""Learn action preferences on the frozen AlphaArk policy using complete co-op matches.

Each of the five groups gets one logit shift. Relative probabilities within a
group do not change, so the exact PPO ratio and KL can be computed from group
log sums. Replay first checks all uncompressed scores and selected logprobs.
"""
from argparse import ArgumentParser
import json
import math
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from alpha040_explore import KEY, NAMES, initial, profiles, verified
from alpha040_lineups import (PARTIES, CATALOG, CONFIG, bands, checked, digest, read,
                              ref, require, settings, styles)
from alpha040_ppo import core_ids, proxy, visible
import alpha040_credit as credit


def labels(run, step, target):
    """Reconstruct the Rust action partition from the recorded half-precision tokens."""
    k = int(run.koff[step])
    n = int(run.kc[step])
    rnd = int(run.round[step])
    first,last = run.toff[step:step+2]
    f = run.tf[first]
    result = [5]*n
    if (not target or not 2 <= rnd <= 13 or n<=1 or round(float(f[2])*40) < 5
            or f[26]>0 or f[17]>0 or round(float(f[15])*40)>=32):
        return result
    tokens = run.ti[first:last]
    own = [target[u[1]] for u in tokens if u[0]==1 and u[1] in target]
    field = {target[u[1]] for u in tokens if u[0]==1 and u[11]==1 and u[1] in target}
    field_count = sum(u[0]==1 and u[11]==1 and u[1] in target for u in tokens)
    room = round(float(f[9])*10) >= 2
    budget = round(float(f[1])*20)
    can_buy = room and budget>=2 and len(own)<=field_count+1 and round(float(f[8])*3)<=1

    def at(pos, area):
        if 0<=pos<len(tokens):
            u=tokens[pos]
            if u[0]==1 and u[11]==area:
                return target.get(u[1],0)
        return None

    for i in range(n):
        a = k+i
        t = run.ct[a]
        ident = target.get(run.cA[a],0)
        if t == 1 and can_buy and ident and run.cI[a]==0 and ident not in own:
            if round(float(run.cd[a,43])*budget) <= budget-1:
                result[i] = 0 if rnd<=6 else 1
        elif t == 6 and ident and ident not in field:
            result[i] = 2
        elif t in (2,7) and room and ident and own.count(ident)==1:
            result[i] = 3
        elif t == 15:
            h,b = run.cp[a]
            enter = at(h,2)
            if enter and enter not in field and at(b,1)==0:
                result[i] = 4
    return result


def aggregate(original, keys, np):
    """Log-mass and gap to the best legal action for each group, including unchanged."""
    best = float(original.max())
    log_mass = np.full(6,-1e8)
    gap = np.full(6,-1e8)
    for k in set(keys):
        z = original[np.equal(keys,k)].astype(np.float64)
        high = float(z.max())
        log_mass[k] = high + math.log(float(np.exp(z-high).sum()))
        gap[k] = best - high - math.log(len(z))
    return log_mass,gap


def shifts(gap,theta,np):
    changed = np.zeros(6)
    changed[:5] = np.maximum(0,gap[:5]+theta)
    changed[3] = theta[3]
    return changed


def verify_plan(folder,party,phase,weights):
    p = read(folder/"plan.json")
    done = read(folder/"completed.json")
    env = settings(party,True)
    if weights:
        env[KEY] = json.dumps(profiles(party,weights),sort_keys=True,separators=(",",":"))
    require(p["engine"]==digest(verified()) and p["settings"]==env and p["party"]==party
            and p["phase"]==phase and p["catalog"]==digest(CATALOG) and p["config"]==digest(CONFIG)
            and not p["policies"] and p["args"][5:7]==[str(ref.WEIGHTS),"0"], "Wrong policy or split")
    require(done["gamesHash"]==digest(folder/"games.json") and done["deviceInputs"]==0
            and done["offline"] and not done["verifiedLive"],"Incomplete trajectory")
    if phase=="train":
        require(done["eligible"] and p["count"] >= 2,"Training requires complete games without fallback")
    matches = checked(read(folder/"games.json")["games"],party,p["seed"],p["count"])
    return p,matches


def replay(run, party, weights, net, device, torch, np):
    roles = profiles(party,weights) if weights else {}
    ids = np.flatnonzero(run.kc>1)
    columns = [None]*run.N
    for game in run.games:
        a=game["start"]
        columns[a:a+game["n"]] = [roles.get(game["band"])]*game["n"]
    result = {}
    top_changes = active = 0
    score_error = log_error = 0.
    for offset in range(0,len(ids),64):
        ix=ids[offset:offset+64]
        data,ci,mask=ref.batch(run,ix,device,np,torch)
        with torch.no_grad():
            scores=net(data)[0].cpu().numpy()
        for j,step in enumerate(ix):
            n = int(run.kc[step])
            raw = scores[j,:n]
            actual = run.lg[ci[j,:n]].astype(np.float64)
            expected = raw.astype(np.float64)
            role = columns[step]
            index = int(run.a[step])
            if role:
                keys = labels(run,step,role["ids"])
                if min(keys)<5:
                    mass,gap = aggregate(raw,keys,np)
                    changed = shifts(gap,role["theta"],np)
                    expected += changed[keys]
                    if any(changed[k]!=0 for k in keys):
                        active += 1
                    result[int(step)] = (mass,gap,keys[index])
            diff = float(np.max(np.abs(actual-expected)))
            lp = float(expected[index]-np.logaddexp.reduce(expected))
            error = abs(lp-float(run.logp[step]))
            require(diff<.002 and error<.002, f"Replay mismatch at step {step}: {diff} / {error}")
            score_error=max(score_error,diff)
            log_error=max(log_error,error)
            top_changes += int(raw.argmax()!=actual.argmax())
    return result,dict(multi=len(ids),eligible=len(result),changed=active,
                       changedTop=top_changes,maxScoreError=score_error,maxLogpError=log_error)


def collect(folder,party,phase,weights,net,device,torch,np):
    plan,matches=verify_plan(folder,party,phase,weights)
    run,_,_=ref.load_run(folder,np,target_band=bands(party)[0])
    records,audit=replay(run,party,weights,net,device,torch,np)
    return plan,matches,run,records,audit

def terminal_rows(run,games,style,lookup,np):
    """Use the future last visible board in the round as a dense proxy only."""
    rows=[]
    targets=set(style["core"])
    for g in games:
        row=proxy(style,g,visible(run,g,lookup,np))
        last_by_round={}
        for s in range(g["start"],g["start"]+g["n"]):
            last_by_round[int(run.round[s])]=s
        position={}
        for rnd,end in last_by_round.items():
            tokens=run.ti[run.toff[end]:run.toff[end+1]]
            board={lookup.get(u[1]) for u in tokens if u[0]==1 and u[11]==1}
            hand={lookup.get(u[1]) for u in tokens if u[0]==1 and u[11]==2}
            position[rnd]=(.45*len(board&targets)+.10*len((hand-board)&targets))/len(targets)
        row["position"]=position
        rows.append(row)
    return rows


def update(run,games,style,lookup,records,start,torch,np,*,delayed=False):
    rows=terminal_rows(run,games,style,lookup,np)
    if delayed:
        for game,r in zip(games,rows):
            bonus,streak,stats=credit.targets(run,game,style,lookup)
            # Hidden wins receive more credit than entry alone. Keep the
            # underlying proxy and the changes separate in the audit.
            r["originalReward"]=r["reward"]
            r["reward"]+=.60*r["cleared"]
            r["credit"]=dict(steps=bonus,streak=streak,stats=stats,
                             eligibleSteps=sorted(set(bonus).intersection(records)))
    rewards=np.asarray([r["reward"] for r in rows])
    centered=(rewards-rewards.mean())*(len(rows)/(len(rows)-1))
    values=[]
    for i,(game,r) in enumerate(zip(games,rows)):
        active = [s for s in range(game["start"],game["start"]+game["n"]) if s in records]
        for s in active:
            rnd=int(run.round[s])
            elsewhere=[other["position"][rnd] for other in rows
                       if other is not r and rnd in other["position"]]
            dense=r["position"][rnd]-float(np.mean(elsewhere)) if elsewhere else 0.
            value=centered[i]+dense
            if delayed:
                value+=r["credit"]["steps"].get(s,0.)
                if rnd in r["credit"]["streak"]:
                    peers=[other["credit"]["streak"][rnd] for other in rows
                           if other is not r and rnd in other["credit"]["streak"]]
                    if peers:
                        value+=.50*(r["credit"]["streak"][rnd]-float(np.mean(peers)))
            values.append((*records[s],value,1/len(active)))
    require(values,"No legal core-card decision for "+style["id"])
    mass,gap,selected,returns,weight=(torch.tensor(np.asarray(x),dtype=torch.float64)
                                     for x in zip(*values))
    selected=selected.long()[:,None]
    weight=weight/weight.sum()
    returns=(returns/returns.std(unbiased=False).clamp_min(.2)).clamp(-3.,3.)
    origin=torch.tensor(start,dtype=torch.float64)
    theta=origin.clone().requires_grad_(True)
    optim=torch.optim.Adam([theta],lr=.055)
    hold=torch.arange(5)==3

    def policy(w):
        bias=torch.where(hold,w,(w+gap[:,:5]).clamp_min(0))
        return (mass+torch.nn.functional.pad(bias,(0,1))).log_softmax(1)

    def comparison():
        delta=policy(theta)-old
        ratio=delta.gather(1,selected)[:,0].exp()
        gain=torch.minimum(returns*ratio,returns*ratio.clamp(.85,1.15))
        kl=-(old.exp()*delta).sum(1)
        return (weight*gain).sum(),(weight*kl).sum()

    old=policy(origin)
    for _ in range(12):
        gain,kl=comparison()
        loss=-gain+.12*kl
        optim.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_([theta],.5,error_if_nonfinite=True)
        optim.step()
        with torch.no_grad():
            theta.clamp_(origin-.6,origin+.6)
    gain,kl=comparison()
    require(math.isfinite(float(gain.detach())) and math.isfinite(float(kl.detach())),
            "Nonfinite policy estimate")
    support=((mass[:,:5]>-1e7)&(hold|((gap[:,:5]+origin)>0))).sum(0).tolist()
    require(all(n or a==b for n,a,b in zip(support,origin.tolist(),theta.tolist())),
            "Unsupported parameter changed")
    report=dict(eligible=len(values),support=support,updates=12,trainKL=float(kl.detach()),
                objective=float(gain.detach()),rollouts=rows)
    return theta.tolist(),report


def train(root,parties,device,*,delayed=False):
    import numpy as np
    import torch
    catalog=styles()
    lookup=core_ids(catalog)
    net=ref.reference_model(device,torch,np).requires_grad_(False)
    for party in parties:
        family=root/party
        source=family/"train"
        init=initial(party)
        plan,matches,run,records,audit=collect(source,party,"train",init,net,device,torch,np)
        weights,reports={},{}
        for seat,sid in enumerate(PARTIES[party]):
            if not sid:
                continue
            games=[m[seat] for m in matches.values()]
            weights[sid],reports[sid]=update(run,games,catalog[sid],lookup,records,init[sid],torch,np,delayed=delayed)
        report=dict(engine=plan["engine"],training=digest(source/"games.json"),
                    trainPlan=digest(source/"plan.json"),trainer=digest(Path(__file__)),names=NAMES,
                    audit=audit,init=init,weights=weights,seats=reports,offline=True,deviceInputs=0,
                    deployed=False,verifiedLive=False)
        if delayed:
            report["credit"]=credit.signature()
        with (family/("credit-policy.json" if delayed else "policy.json")).open("x",encoding="utf8") as out:
            json.dump(report,out,indent=2,ensure_ascii=False,allow_nan=False)
        print(party,audit,[(sid,item["support"]) for sid,item in reports.items()],flush=True)


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("parties",choices=PARTIES,nargs="+")
    parser.add_argument("--device",choices=["cpu","cuda"],default="cpu")
    parser.add_argument("--delayed",action="store_true")
    train(**vars(parser.parse_args()))
