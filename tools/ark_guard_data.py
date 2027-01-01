"""Combine matched outcomes after verifying the two full replays and both protection arms."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_guard_check as check
import ark_guard_rounds as ledger
import ark_guard_protect as protect
from ark_guard_protect import audit, digest, expansion, labels, path, read, require, shield
from ark_guard_check import point, run

ARMS = ("refresh","buy","deploy","safe-refresh","safe-buy")


def sales(folder,q):
    """Explicit sales of singleton court operators after the fork, through R14."""
    seed = q["seed"]
    game = read(folder/"games.json")["games"][0]
    require(game["start"]==0 and game["seed"]==seed and game["band"]=="band_bonus","Wrong player")
    n = game["n"]
    def values(name,fmt):
        return [x for x, in struct.iter_unpack("<"+fmt,(folder/name).read_bytes())]
    rounds = values("round.i16","h")
    selected = values("a.i16","h")
    sizes = values("kc.i32","i")
    kinds = (folder/"ct.u8").read_bytes()
    ids = values("cA.u16","H")
    book = shield.families()
    k,total,held = 0,0,0
    hits = []
    original = {c["base"] for c in q["held"]}
    for j in range(n):
        a = selected[j]
        ix = k+a
        k += sizes[j]
        if j<=q["step"] or rounds[j]>14:
            continue
        total += int(kinds[ix]<=9)
        if kinds[ix]!=2 or ids[ix] not in book:
            continue
        ti,_,_,ptr,_,_,_,_ = point._inputs(folder,j)
        p,other = ptr[a]
        require(0<p<len(ti) and other==-1 and ti[p][:2]==(1,ids[ix]),"Missing sale owner")
        family = book[ids[ix]]
        if ti[p][11] not in (1,2) or sum(t[0]==1 and t[1] in family for t in ti)!=1:
            continue
        require(j+1<n and rounds[j+1]==rounds[j],"Missing after-sale state")
        nxt = point._inputs(folder,j+1)[0]
        require(not any(t[0]==1 and t[1] in family for t in nxt),"Sale not reflected in inventory")
        held += int(family[0] in original)
        hits.append(dict(step=j,round=rounds[j],code=ids[ix],zone=ti[p][11]))
    return dict(totalSteps=total,lateSales=hits,heldSales=held)


def assemble(batch,split,root,q,changes):
    s = q["seed"]
    home = batch/split/str(s)
    result = check.labels_for(home,root,q)
    outcomes = result["outcomes"]
    for arm,folder in (("refresh",home),("buy",path(root/"pairs",q,q["choices"][0])),
                       ("deploy",path(root/"field",q,q["choices"][0]))):
        outcomes[arm].update(sales(folder,q))
    result["protection"] = {}
    for buy in (False,True):
        original = "buy" if buy else "refresh"
        arm = "safe-"+original
        _,src,c = protect.folders(batch,root,split,q,buy)
        hit = shield.first(src,q,c)
        require(hit==changes[arm].get(s) and bool(hit)==bool(outcomes[original]["lateSales"]),
                "Incorrect branch reuse")
        if hit is None:
            outcomes[arm] = dict(outcomes[original])
            result["protection"][arm] = dict(changed=False)
            continue
        dst = root/arm/str(s)
        proof = shield.verify(home,src,dst,q,c)
        require(proof["first"]==hit and proof["changes"],"Lost protection")
        audit.match({k:outcomes[original][k] for k in proof["baseline"]},proof["baseline"],"Parent drift")
        outcome = dict(proof["trial"],**sales(dst,q))
        require(not outcome["lateSales"],"Missed a singleton sale")
        outcomes[arm] = outcome
        rounds = [v for v in proof["rounds"].values() if v["reached"]]
        result["protection"][arm] = dict(changed=True,first=hit,count=len(proof["changes"]),
            newAtCleanup=sum(len(r['newAtCleanup']) for r in rounds),
            immediateLost=sum(not d["heldFamily"] for d in proof["changes"]),
            capped=sum(r["capped"] for r in rounds),aborted=sum(r["aborted"] for r in rounds),
            cleanupLoss=sum(bool(r["uid"]["layout"]) and not r["uid"]["cleanup"] for r in rounds))
    return result


def collect(source,batch,split,root,mode,jobs):
    frozen = run.run(source,batch,split,root,"verify",jobs)
    changes = {}
    for buy in (False,True):
        schedule = protect.run(batch,split,root,buy,"verify",jobs)
        changes["safe-buy" if buy else "safe-refresh"] = {v["seed"]:v["mark"] for v in schedule["changes"]}
    tasks = frozen["tasks"]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = []
        for row in pool.map(lambda q:assemble(batch,split,root,q,changes),tasks):
            rows.append(row)
            if len(rows)%20==0:
                print("Certified",len(rows),flush=True)
    result = dict(split=split,independent=False,verifiedLive=False,deviceInputs=0,rows=rows,
                  scripts={p.name:digest(p) for p in (Path(m.__file__) for m in
                           (run,point,check,protect,shield,labels,ledger,labels.board,sys.modules[__name__]))},
                  plans={arm:digest(root/arm/"frozen.json") for arm in ("pairs","safe-buy","safe-refresh")})
    expansion.seal(root/"verified.json",result,mode)
    return result


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("batch",type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    a = cli.parse_args()
    collect(a.source.resolve(),a.batch.resolve(),"train",a.batch.resolve(),"launch" if a.save else "verify",a.jobs)
