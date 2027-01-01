"""Check all seats before using survival, settlement, deployment and sale labels."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_final_board as board
import ark_life_pairs as replay
from ark_life_pairs import audit, branch, digest, expansion, point, read, require


@lru_cache(maxsize=1)
def catalog():
    keys,court = board._vocabulary()
    data = read(board.CHESS)
    codes = {k:i for i,k in enumerate(keys,1)}
    families = {i:(codes[data[k]["baseId"]],codes[data[k]["goldenId"]]) for k,i in codes.items()}
    return codes,court,families


def survival(lp,rnd):
    # coop.rs records reached preparations. The optional R15 can start at zero life.
    # Only the observed decision through R14 contributes survival evidence here.
    require(8<=rnd<=13 and rnd<=len(lp)<=15 and [x[0] for x in lp]==list(range(1,len(lp)+1))
            and all(type(x[1]) is int and x[1]>=0 for x in lp[rnd-1:]) and lp[rnd-1][1]>0,
            "Missing seat rounds")
    return dict(nextSeat=len(lp)>rnd,nextLife=lp[rnd][1] if len(lp)>rnd else None,
                r14=len(lp)>=14,r14Life=lp[13][1] if len(lp)>=14 else None)


def changes(run,q,c):
    """Confirm the resulting inventory and price from the following economic observation."""
    i = q["step"]
    j = run.toff[i+1]
    code = c.get("code")
    if c["kind"]=="end":
        return
    require(run.round[i+1]==q["round"] and run.ti[j,4] in (1,2),"Missing purchase observation")
    g = run.tf[j]
    require(point._amount(float(g[1]),20)==q["gold"]-c["price"] and
            point._amount(float(g[3]),6)==q["level"]+int(c["kind"]=="level"),"Balance or level drift")
    if not code:
        return
    normal,elite = catalog()[2][code]
    def count(step):
        units = run.ti[run.toff[step]:run.toff[step+1]]
        return Counter(int(t[1]) for t in units if t[0]==1 and t[1] in (normal,elite))
    before = count(i)
    require(before[normal]==c["normal"] and bool(before[elite])==c["elite"],"Mismatch before buy")
    before[code] += 1
    if c["merge"]:
        before[normal] -= 3
        before[elite] += 1
    require(min(before.values())>=0 and count(i+1)==before,"No confirmed purchase")


def observe(src,q,c,run,np):
    s,rnd = q["seed"],q["round"]
    codes,court,families = catalog()
    real = board._index(read(src/"plan.json"),run.games)[s,board.BAND]["real"]
    game = run.games[0]
    require(game["start"]==0 and real["coop"]["seat"]==0 and game["real"]==real,"Different player")
    nxt = survival(real["lp"],rnd)
    team = branch.team(run.games,s)[1]
    require(int(run.a[q["step"]])==c["index"],"Wrong intervention")
    changes(run,q,c)
    targets = {t["code"] for t in q["choices"] if t["kind"]=="buy"}
    final = {}
    with (src/"boards.jsonl").open(encoding="utf-8-sig") as f:
        for line in f:
            record = json.loads(line)
            st = record["q"]["st"]
            r = st["round"]
            if st["band"]!=board.BAND or r not in (rnd,14):
                continue
            require(st["seed"]==s and r not in final,"Wrong preparation identity")
            _,core = board._frame(st,record["a"],real,set(codes),court)
            placed = [codes[t[4]] for t in record["a"]["board"] if t[3]=="chess"]
            final[r] = (placed,core,record["q"]["us"])
    require(rnd in final and (14 in final)==nxt["r14"],"Missing R14 or treatment frame")
    placed,_,us = final[rnd]
    n = game["n"]
    ix = run.koff[:n]+run.a[:n]
    kinds = run.ct[ix]
    econ = np.flatnonzero((run.round[:n]==rnd) & (kinds<=9))
    tally = Counter(kinds[econ].tolist())
    require(len(econ)==us["steps"] and econ[-1]-econ[0]+1==len(econ)
            and int(kinds[econ[-1]])==0 and tally[0]==1 and q["step"] in econ
            and all(us[k]==tally[i] for i,k in enumerate(("buys","sells","refreshes"),1)),
            "Unconfirmed actions")
    ids = np.memmap(src/"cA.u16","<u2",mode="r")
    ptr = np.memmap(src/"cp.i16","<i2",mode="r").reshape((-1,2))
    last,visible,core_sales = [],[],[]
    for index in econ[kinds[econ]==2]:
        if index<=q["step"]:
            continue
        code = int(ids[ix[index]])
        if not code:
            continue
        p,other = ptr[ix[index]]
        cells = run.ti[run.toff[index]:run.toff[index+1]]
        require(0<p<len(cells) and other==-1 and tuple(cells[p,:2])==(1,code),"Wrong sale")
        family = families[code]
        before = [t for t in cells if t[0]==1 and t[1] in family]
        after = run.ti[run.toff[index+1]:run.toff[index+2]]
        if len(before)==1:
            require(not any(t[0]==1 and t[1] in family for t in after),"Unverified last sale")
            last.append(family[0])
            if any(k in family for k in targets):
                visible.append(family[0])
            if any(codes[name] in family for name in court):
                core_sales.append(family[0])
    return dict(**nxt,**team,steps=us["steps"],sales=us["sells"],last=last,coreSales=core_sales,
                offeredSales=visible,fielded=sorted(code for code in targets
                    if any(k in families[code] for k in placed)),
                cores14=len(final[14][1]) if 14 in final else None)


def control(q):
    return dict(index=q["expected"],kind="refresh",price=int(q["free"]==0),code=None)


def base(src,q,np):
    audit.check_log(src,1)
    bands = read(src/"plan.json")["settings"]["ECON_COOP_BANDS"].split(",")
    run,events = audit.trajectory(src,[q["seed"]],bands,np)
    return run,events,bands


def match(src,q,c,old,events,bands,np):
    s = q["seed"]
    label = point.receipt(q,c)
    audit.check_log(src,1,label)
    new,x = audit.trajectory(src,[s],bands,np,plan=label["plan"])
    audit.confirm_prefix(events[s][1],x[s][1],label["plan"])
    audit.check_peers(old,new,old.games,new.games,q["round"])
    return observe(src,q,c,new,np)


def example(home,out,q):
    import numpy as np
    old,events,bands = base(home,q,np)
    current = observe(home,q,control(q),old,np)
    results = [match(replay.path(out,q,c),q,c,old,events,bands,np) for c in q["choices"]]
    return dict(q=q,original=current,alternatives=results)


def collect(source,prior,root,pilot,batch,mode,jobs):
    out = batch/"pairs"
    tasks,folders = replay.launch(source,prior,root,pilot,out,"verify",jobs)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        data = list(pool.map(lambda q:example(folders[q["seed"]],out,q),tasks))
    record = dict(trainingOnly=True,manifest=digest(out/"frozen.json"),script=digest(Path(__file__)),data=data)
    expansion.seal(batch/"labels.json",record,mode)
    return data


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","prior","root","pilot","batch"):
        cli.add_argument(name,type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    args = cli.parse_args()
    collect(args.source.resolve(),args.prior.resolve(),args.root.resolve(),args.pilot.resolve(),args.batch.resolve(),
            "launch" if args.save else "verify",args.jobs)
