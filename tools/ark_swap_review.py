"""Verify two full four-seat runs per new opening before reporting the registered comparison."""
from argparse import ArgumentParser
import json
from math import comb, fsum
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_hidden_audit import raw
from ark_swap_trial import ENGINE, audit, branch, collect, context, digest, fit, freeze, previous, read, require
import ark_swap_trial as trial
import ark_swap_trace as trace

BINARY=("a.i16","cA.u16","cB.u16","cI.u16","cY.u8","cd.f16","cp.i16","ct.u8","kc.i32",
        "lg.f32","logp.f32","ly.f16","phi.f32","round.i16","tf.f16","ti.i16","tmf.f16",
        "tmu.i16","tn.u8","tp.f16","value.f32","obs.f16")


def lower(count,n):
    """Lower endpoint for a 97.5% two-sided exact binomial interval."""
    if not count:
        return 0.
    lo,hi=0.,1.
    terms=[comb(n,i) for i in range(count,n+1)]
    for _ in range(56):
        p=.5*(lo+hi)
        tail=fsum(c*p**i*(1.-p)**(n-i) for i,c in enumerate(terms,count))
        if tail<.0125:
            lo=p
        else:
            hi=p
    return .5*(lo+hi)


def paired(before,after):
    """Conservative simultaneous limits for gain minus loss, per paired opening."""
    n=len(before)
    require(0<n<=1000 and n==len(after) and all(type(x) is bool for v in (before,after) for x in v),
            "Missing pairs or non-boolean result")
    gains=sum(y and not x for x,y in zip(before,after))
    lost=sum(x and not y for x,y in zip(before,after))
    d=gains+lost
    p=min(1.,2*sum(comb(d,i) for i in range(min(gains,lost)+1))/(1<<d))
    return dict(n=n,original=sum(before),candidate=sum(after),gains=gains,losses=lost,
                delta=(gains-lost)/n,exactSignP=p,
                lower95=lower(gains,n)+lower(n-lost,n)-1,
                upper95=1-lower(n-gains,n)-lower(lost,n))


def verify_log(folder,seed,mark):
    end=json.loads((folder/"engine.log").read_bytes().splitlines()[-1])
    gen=end["gen"]
    meta=read(folder/"tok.json")
    require(end["out"]==str(folder) and end["mode"]=="policy" and end["games"]==4
            and (end["N"],end["K"])==(meta["N"],meta["K"])
            and end["errors"]==gen["errors"]==0 and 0<gen["applied"]<=gen["changed"]<=gen["picks"]
            and type(gen["fallback"]) is int and 0<=gen["fallback"]<=gen["picks"],"Incomplete match")
    receipts=raw(folder,b"ARK_BRANCH ")
    require(len(receipts)==int(mark is not None),"Unexpected intervention count")
    if mark:
        event,=receipts
        for k,i in (("original",mark["expected"]),("appliedChoice",mark["alternative"])):
            action=json.loads(event.pop(k))
            require(action["kind"]==("swap" if i else "stay"),"Not a swap decision")
        audit.match(event,dict(mark,seed=seed,band="band_bonus"),"Different intervention")
    return gen["fallback"]


def traced_outcome(path,seed,table):
    """Still require every frame. Only a teammate before R13 may use a verified inventory transition."""
    board=fit.board
    data=read(path/"games.json")
    _,final=branch.team(data["games"],seed)
    games=board._index(read(path/"plan.json"),data["games"])
    vocab,cores=board._vocabulary()
    last=board._last_observations(path,data,vocab,cores)
    seen=dict.fromkeys(games,0)
    events=[]
    names=None
    with (path/"boards.jsonl").open(encoding="utf8") as f:
        for line in f:
            row=json.loads(line)
            st,a=row["q"]["st"],row["a"]
            band,r=st["band"],st["round"]
            key=seed,band
            require(st["seed"]==seed and key in games and r==seen[key]+1,"Unexpected frame")
            seen[key]=r
            real=games[key]["real"]
            try:
                _,after=board._frame(st,a,real,set(vocab),cores)
            except ValueError as e:
                if str(e)!="Unowned final chess" or band==board.BAND or r>=13:
                    raise
                pre,post=table[seed,band,r]
                require(row["q"]["overflow"] is True and all(i["a"]==0 for i in a["sw"]),
                        "Not an unchanged teammate overflow")
                original=trace.holdings(st)
                audit.match(original,trace.holdings(pre),"Different pre-sweep inventory")
                current=trace.holdings(post)
                roster={p["u"]:p["id"] for _,p in post["board"] if p["k"]=="chess"}
                audit.match(roster,{u:v for u,_,_,k,v,_ in a["board"] if k=="chess"},
                            "Missing deployment after sweep")
                fresh={u:v for u,v in roster.items() if u not in original}
                require(fresh and all(u>st["uidSeq"] and u<=post["uidSeq"] and current[u]==v
                                      for u,v in fresh.items()),"No verified UID creation")
                _,after=board._frame(post,a,real,set(vocab),cores)
                events.append(dict(band=band,round=r,created=sorted(fresh)))
            if band==board.BAND and r==board.TARGET:
                names=after
    require(events and all(seen[k]==len(g["real"]["lp"]) for k,g in games.items())
            and set(last)==({seed} if names is not None else set()) and games[seed,board.BAND]["real"]["coop"]["seat"]==0,
            "Incomplete overflow replay")
    return dict(final,core=names,count=None if names is None else len(names)),events


def one(root,plan,group,forecast):
    import numpy as np
    seed=group["seed"]
    require(forecast["seed"]==seed,"Out-of-order prediction")
    p=forecast["pick"]
    mark=None
    if p and p["alternative"]!=p["expected"]:
        mark={k:p[k] for k in ("step","round","expected","alternative","count")}
    control=root/"original"/str(seed)
    fork=root/"candidate"/str(seed)
    config=collect.invocation(ENGINE,control,plan,group)
    audit.match(read(control/"plan.json"),config,"Wrong original engine")
    audit.match(read(fork/"plan.json"),trial.fork(plan,group,p,fork),"Wrong paired engine")
    fallback=[verify_log(control,seed,None),verify_log(fork,seed,mark)]
    bands=config["settings"]["ECON_COOP_BANDS"].split(",")
    orig,old=audit.trajectory(control,[seed],bands,np)
    new,current=audit.trajectory(fork,[seed],bands,np,plan=mark)
    risk=None
    if mark:
        audit.confirm_prefix(old[seed][1],current[seed][1],mark)
        audit.check_peers(orig,new,orig.games,new.games,13)
        # Includes the critic score, observed item identities and active roster.
        decision=context.observe(control)
        audit.match(decision,context.observe(fork),"Different R13 model observations")
        risk={key:dict(index=idx,**decision["options"][idx]["risks"])
              for key,idx in (("original",mark["expected"]),("candidate",mark["alternative"]))}
        require(not risk["candidate"]["removesLastCore"],"Proposed removal of the last core")
        for seat,index in ((old,mark["expected"]),(current,mark["alternative"])):
            choice=next(r for r in seat[seed][0]["real"]["sw"] if r["r"]==13 and r["k"]==0)
            require(choice["a"]==index and choice["n"]==mark["count"],"Wrong applied swap")
    else:
        audit.match(previous.game_states(orig.games),previous.game_states(new.games),"Unchanged game drifted")
        for name in BINARY:
            require(digest(control/name)==digest(fork/name),"Different unaltered tensor "+name)
    events=[]
    try:
        left,right=fit.outcome(control,seed),fit.outcome(fork,seed)
    except ValueError as e:
        if mark or str(e)!="Unowned final chess":
            raise
        table=trace.corroborate(root,plan,group,BINARY)
        require(verify_log(root/"trace"/str(seed),seed,None)==fallback[0],"Replay fallback changed")
        left,events=traced_outcome(control,seed,table)
        right,also=traced_outcome(fork,seed,table)
        audit.match(events,also,"Different overflow changes")
    if not mark:
        audit.match(left,right,"Different unchanged R14 cores or settlement")
    return dict(seed=seed,cohort=group["cohort"],eligible=p is not None,changed=mark is not None,
                original=left,candidate=right,fallback=fallback,overflow=events,swapRisk=risk)


def metrics(rows):
    require(len({r["seed"] for r in rows})==len(rows),"Reused opening")
    out=dict(openings=len(rows),eligible=sum(r["eligible"] for r in rows),changed=sum(r["changed"] for r in rows))
    for key in ("win","hid","hcl"):
        out[key]=paired(*[[r[arm][key] for r in rows] for arm in ("original","candidate")])
    seen=[r for r in rows if all(r[a]["count"] is not None for a in ("original","candidate"))]
    out["roster"]=dict(bothSeen=len(seen),skillfulActive=None,formed=None)
    for arm in ("original","candidate"):
        out["roster"][arm]=dict(missing=sum(r[arm]["count"] is None for r in rows),
                cores=sum(r[arm]["count"] for r in seen),allFour=sum(r[arm]["count"]==4 for r in seen))
    return out


def summary(rows):
    all_cases=metrics(rows)
    strict=[r for r in rows if not any(r["fallback"])]
    h=all_cases["hcl"]
    no_regression=all_cases["win"]["delta"]>=0
    eligible=(len(strict)==len(rows)==5*trial.PER_TEAM and h["lower95"]>0 and h["gains"]>h["losses"]
              and no_regression and all_cases["changed"]>0)
    return dict(allOpenings=all_cases,strict=metrics(strict) if strict else None,
                layoutFallback=[r["seed"] for r in rows if any(r["fallback"])],
                teams={name:metrics([r for r in rows if r["cohort"]==name]) for name in sorted({r["cohort"] for r in rows})},
                superiority=eligible,mainNondecreasing=no_regression,verifiedLive=False,deviceInputs=0,
                offline=True,releaseAllowed=False)


def review(source,prior,root,folder,save):
    plan=freeze(source,prior,root)
    audit.match(read(folder/"frozen.json"),plan,"Wrong trial")
    seeds={str(g["seed"]) for g in plan["groups"]}
    for arm in ("original","candidate"):
        require({p.name for p in (folder/arm).iterdir() if p.is_dir()}==seeds
                and all((folder/arm/seed/"games.json").is_file() for seed in seeds),"Incomplete trial")
    record=trial.forecast(folder,plan,read(root/"context-model.json"))
    audit.match(read(folder/"forecast.json"),record,"Different recommendations")
    rows=[]
    for group,p in zip(plan["groups"],record["rows"],strict=True):
        try:
            rows.append(one(folder,plan,group,p))
        except Exception:
            print("Rejected pair",group["seed"],flush=True)
            raise
        if len(rows)%50==0:
            print("Verified",len(rows),flush=True)
    full=dict(summary(rows),plan=digest(folder/"frozen.json"),predictions=digest(folder/"forecast.json"),
              reviewer=digest(Path(__file__)),model=plan["model"],tracer=digest(Path(trace.__file__)),
              overflows=[r for r in rows if r["overflow"]],
              changes=[r for r in rows if r["changed"]])
    files={folder/"pairs.json":rows,folder/"report.json":full}
    if save:
        require(not any(f.exists() for f in files),"Prior report exists")
        for name,body in files.items():
            branch.save(name,body)
    for name,body in files.items():
        audit.match(read(name),body,"Different evidence")
    print(full["allOpenings"],"superiority",full["superiority"])


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for key in ("source","prior","root","folder"):
        cli.add_argument(key,type=Path)
    cli.add_argument("--save",action="store_true")
    a=cli.parse_args()
    review(a.source.resolve(),a.prior.resolve(),a.root.resolve(),a.folder.resolve(),a.save)
