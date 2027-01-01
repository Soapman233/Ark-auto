"""Bind no-team decisions to exact R13 instances before studying any outcome."""
from argparse import ArgumentParser
from functools import lru_cache
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_swap_cost as cost
import ark_swap_probe as probe
import ark_swap_roster as roster
from ark_swap_complete import audit,branch,collect,digest,read,require


@lru_cache(maxsize=1)
def item_codes():
    return {k:i for i,k in enumerate(read(roster.VOCAB)["items"],1)}


def bind(folder,seed,record):
    st=probe.request(folder,seed)["st"]
    cfg=read(folder/"plan.json")["settings"]
    ti,tf=record["ti"],record["tf"]
    n=len(ti)//12
    require(n*12==len(ti) and n*32==len(tf) and all(map(cost.number,tf))
            and all(type(x) is int for x in ti),"Invalid token shape")
    cards=roster._cards(folder,seed,cfg,[ti[12*i:12*i+12] for i in range(n)],
                        [tf[32*i:32*i+32] for i in range(n)])
    field=[]
    for loc,p in st["board"]:
        if p["k"]=="chess":
            r,c=map(int,loc.split(","))
            field.append((-r,c,p))
    units=[(1,1+(-r-9)*9+c-2,p) for r,c,p in sorted(field)]
    for zone,row in ((2,st["hand"]),(3,st["temp"][5:])):
        units.extend((zone,0,p) for p in row if p and p["k"]=="chess")
    require(len(cards)==len(units)==len({p["u"] for _,_,p in units}),"Ambiguous units")
    for ptr,(zone,pos,p) in enumerate(units,1):
        card=cards[ptr]
        items=[item_codes()[q["id"]] for q in p.get("it",[])]
        require(type(p["u"]) is int and p["u"]>0 and card["id"]==p["id"] and card["items"]==items
                and card["zone"]==zone and ti[12*ptr+5]==pos,"Different instance or equipment")
        card["uid"]=p["u"]
    cp=record["cp"]
    opts=record["options"]
    require(len(cp)==len(opts)==len(record["logits"]) and len(set(map(tuple,cp)))==len(cp)
            and cp[0]==[-1,-1] and opts[0]==dict(kind="stay"),"Invalid stay")
    choices=[dict(index=0,incoming=None,outgoing=None,risks=roster._risks())]
    for i,(h,b) in enumerate(cp[1:],1):
        a,z=cards[h],cards[b]
        require(a["zone"]==2 and z["zone"]==1 and opts[i]=={"kind":"swap","in":a["uid"],"out":z["uid"]}
                and record["ly"][144*i+137:144*i+142]==[a["elite"],z["elite"],a["itemCount"],z["itemCount"],
                                                         a["tier"]-z["tier"]],"Invalid pointer or tier")
        choices.append(dict(index=i,incoming=a,outgoing=z,risks=roster._risks(a,z)))
    return cost.observation(record,choices)


def capture(source,prior,latest,kit,out):
    folder=prior/"development"
    plan=read(folder/"frozen.json")
    audit.match(plan,collect.freeze(source,"development"),"Use existing development only")
    native=kit/"engines/alpha040"
    original=native/"ark_alpha040.exe"
    diag=latest/"probe2/probe.exe"
    meta=read(diag.parent/"build.json")
    require(meta["binary"]==digest(diag) and meta["probe"]==digest(probe.build.PROBE)
            and meta["entry"]==digest(probe.build.SOURCE)
            and read(latest/"desk/summary.json")["native"]==digest(original),"Unregistered diagnostic")
    out.mkdir(parents=True,exist_ok=False)
    count=0
    with probe.engine(original,native) as control,probe.engine(diag,native) as observer, \
            (out/"desktop.jsonl").open("x",encoding="utf8") as f:
        for g in plan["groups"]:
            seed=g["seed"]
            case=folder/str(seed)
            if not probe.value.extract(case):
                continue
            q=probe.request(case,seed)
            plain=control(q)
            diag_result=observer(q)
            audit.match(probe.visible(plain),probe.visible(diag_result["native"]),"Changed native reply")
            record=diag_result["first"]
            obs=bind(case,seed,record)
            require(plain["check"]=={"cap":0,"bonds":[]} and plain["sw"][0]["a"]==obs["desktop"]
                    and plain["sw"][0]["n"]==len(record["cp"]),"Different desktop choice")
            print(json.dumps(dict(seed=seed,sample=record),allow_nan=False,separators=(",",":")),file=f)
            count+=1
    branch.save(out/"capture.json",dict(plan=digest(folder/"frozen.json"),native=digest(original),
                probe=digest(diag),records=digest(out/"desktop.jsonl"),captured=count,
                script=digest(Path(__file__)),team=False,offline=True,verifiedLive=False,deviceInputs=0))
    print("Captured",count)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","prior","latest","kit","out"):
        cli.add_argument(k,type=Path)
    a=cli.parse_args()
    capture(a.source.resolve(),a.prior.resolve(),a.latest.resolve(),a.kit.resolve(),a.out.resolve())
