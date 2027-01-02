"""Training only. Re-run one control, one hand sale and an optional economic stop."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_series_build as engine
import ark_reoffer_point as point
import ark_fund_audit as audit
from ark_fund_audit import guard, require, read, seal, digest, stock, replay, MATCH, FLAGS

ROOT = "assessment161/reoffer"
SOURCE = "assessment142/train"


def register(base):
    control,template = stock.audit.source(base/"assessment134",base/"assessment142","train")
    train = read(base/SOURCE/"verified.json",stock.TRAIN)
    require(train["split"]=="train" and train["plan"]==stock.audit.PINS["train"]
            and not train["quarantined"] and len(train["rows"])==1200
            and template["teacher"]=="unmasked-0.4.0","Wrong training set")
    actor = engine.build(verify=True)
    cores = replay.shield.families()
    tasks = []
    for g,row in zip(template["groups"],train["rows"],strict=True):
        home = base/SOURCE/str(g["seed"])
        require(all(row[k]==v for k,v in g.items()) and not row["fallback"],"Wrong seed")
        MATCH(guard.read(home/"plan.json"),stock.audit.invocation(control,home,template,g),"Wrong control")
        q = point.first(home,cores)
        if q:
            tasks.append(dict(**g,**q))
    files = [Path(__file__),Path(point.__file__),Path(point.hand.__file__),Path(engine.__file__),
             engine.ADAPTER,Path(audit.__file__),Path(audit.prior.__file__),Path(guard.pairs.__file__)]
    return dict(**FLAGS,openings=1200,tasks=tasks,training=stock.TRAIN,actor=digest(actor),
                scripts={f.name:digest(f) for f in files},features=list(point.FEATURES),later=list(point.LATER),
                selection="first last-copy sale with eligible one-gold hand substitute",
                follow="first same-UID sale in same round, if still last and end is legal",
                fallback="report and quarantine entire opening",absent="unchanged",
                receiptVeto="no intervention on true pre-action overflow or blocked offer"),actor


def launch_spec(home,dst,seed,actor,pin,changes):
    spec = guard.pairs.spec_for(home,dst,dict(seed=seed,plan=None),actor,pin)
    cfg = spec["settings"]
    require(cfg.pop("ARK_SCOUT")=="labels" and cfg.pop("ARK_OFFLINE_BRANCH")==json.dumps({str(seed):None})
            and not any(k.startswith("ARK_") for k in cfg) and spec["args"][2:5]==["policy","1",str(seed)],
            "Foreign override")
    cfg["ARK_SERIES"] = json.dumps(dict(seed=seed,changes=changes),sort_keys=True)
    return spec


def receipt(dst,q,changes):
    holds,ops,finish = audit.prior.receipts(dst,q["seed"])
    events = replay.shield.retain.raw(dst,b"ARK_SERIES ")
    require(not holds and len(events)==len(changes),"Missing or repeated operation")
    for change,e in zip(changes,events,strict=True):
        a,b = ops[change["step"]]
        MATCH(e,dict(**change,seed=q["seed"],original=e["original"],chosen=a["act"]),"Wrong override")
        require(b["ok"] and a["round"]==q["round"],"Rejected operation")
    return ops,finish,events


def branch(base,plan,actor,q,side,changes,mode):
    seed = q["seed"]
    dst = base/ROOT/side/str(seed)
    spec = launch_spec(base/SOURCE/str(seed),dst,seed,actor,plan["actor"],changes)
    if mode=="launch" or mode=="resume" and not dst.exists():
        guard.collect.run(dst,spec)
    MATCH(guard.read(dst/"plan.json"),spec,"Unexpected intervention")
    return dst,stock.check_launch(dst,None),receipt(dst,q,changes)


def play(base,plan,actor,q,mode):
    first = q["first"]
    origin,n,(ops,_,_) = branch(base,plan,actor,q,"original",[],mode)
    before = ops[first["step"]][0]
    if blocked(before):
        return dict(seed=q["seed"],uid=None,later=None,fallback=dict(original=n),veto=True)
    uid = audit.prior.prior.bound_sale(before,point._inputs(origin,first["step"]),first["expected"])
    swap,m,(ops,_,events) = branch(base,plan,actor,q,"swap",[first],mode)
    MATCH(json.loads(events[0]["original"]),dict(kind="sell",uid=uid),"Original identity changed")
    later = point.follow(swap,q,ops,uid,replay.shield.families())
    if later and blocked(ops[later["second"]["step"]][0]):
        later = None
    fallback = dict(original=n,swap=m)
    if later:
        _,k,_ = branch(base,plan,actor,q,"end",[first,later["second"]],mode)
        fallback["end"] = k
    return dict(seed=q["seed"],uid=uid,later=later,fallback=fallback,veto=False)


def blocked(before):
    require(type(before["overflow"]) is bool and type(before["offers"]) is int and before["offers"]>=0,
            "Invalid inventory flags")
    return before["overflow"] or before["offers"]>0


def run(base,mode,jobs):
    root = base/ROOT
    plan,actor = register(base)
    if mode=="launch":
        root.mkdir(parents=True,exist_ok=False)
    frozen = root/"screened.json"
    if mode=="resume" and not frozen.exists():
        # One older collection was interrupted by a hidden overflow. Keep
        # every source, sampled opening and proposed intervention identical.
        old = read(root/"frozen.json","6b7388e946585dd62fde9c7aeb3176b03e96851c3431671b41abe4afe000c834")
        old["scripts"][Path(__file__).name] = digest(Path(__file__))
        MATCH(old,{k:v for k,v in plan.items() if k!="receiptVeto"},"Changed initial sample")
    pin = seal(frozen,plan,mode=="launch" or mode=="resume" and not frozen.exists())
    print(pin,len(plan["tasks"]),flush=True)
    start = monotonic()
    def one(q):
        try:
            return play(base,plan,actor,q,mode)
        except Exception as e:
            raise ValueError(f"Invalid trial {q['seed']}") from e
    summary = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,plan["tasks"]):
            summary.append(row)
            if len(summary)%20==0:
                print(len(summary),round(monotonic()-start,1),flush=True)
    done = root/"complete.json"
    print(seal(done,dict(plan=pin,rows=summary),mode!="verify" and not done.exists()))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,11),default=6)
    args = cli.parse_args()
    run(args.base.resolve(),args.mode,args.jobs)
