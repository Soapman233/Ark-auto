"""Five team holdouts, per-stage value estimates and whole-game scoring on training data."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_reoffer_policy as policy
from ark_reoffer_audit import PIN, ROOT, SOURCE, FLAGS, require, digest, seal, read
from ark_reoffer_collect import stock

ARMS = ("original","swap","end","rawFirst","raw","pc","adb","weak","late","unsettled","wrongUid")


def samples(plan,verified):
    require(verified["plan"]==PIN and all(v[k] is x for v in (plan,verified) for k,x in FLAGS.items())
            and all(digest(Path(__file__).with_name(k))==h for v in (plan,verified) for k,h in v["scripts"].items()),
            "Unbound trial or audit")
    rows = {s:[] for s in policy.STAGES}
    for q,r in zip(plan["tasks"],verified["rows"],strict=True):
        require(r["seed"]==q["seed"] and q["cohort"]==r["cohort"] and ("end" in r)==bool(r["later"])
                and ("swap" in r)!=r["veto"],"Unmatched trajectory")
        if any(r["fallback"].values()) or r["veto"]:
            continue
        for side,prev in zip(policy.STAGES,("original","swap")):
            if side in r:
                feat = q["x"] if side=="swap" else q["x"]+r["later"]["y"]
                rows[side].append(dict(seed=q["seed"],cohort=q["cohort"],x=feat,
                                       labels=policy.effects(r[prev],r[side])))
    return rows


def scenario(arm):
    view = policy.scenario("adb" if arm=="adb" else "pc")
    if arm=="weak":
        view["scores"]["seller"] = .94
    if arm=="late":
        view["left"] = 5000
    if arm=="unsettled":
        view["reconciled"] = False
    if arm=="wrongUid":
        view["sameUid"] = False
    return view


def forecast(models,x,later):
    """The original and the forced arms are references only. No results enter this function."""
    out = dict(original="original",swap="swap",end="end" if later else "swap")
    for arm in ARMS[3:]:
        def follow():
            if later is None or arm=="rawFirst":
                return None
            view = scenario(arm)
            # Budget elapsed time for the intervening steps in this synthetic stress case.
            view["left"] -= later["y"][0]*2000
            return later["y"],view
        result = policy.decide(models,x,follow,scenario(arm),raw=arm in ("rawFirst","raw"))
        out[arm] = result["arm"]
    require(all(out[k]=="original" for k in ("weak","late","unsettled","wrongUid")),"Unsafe intervention")
    return out


def summarize(control,tasks,choices,arms):
    index = {r["seed"]:r for r in tasks}
    seeds = {r["seed"] for r in control}
    require(len(control)==len(seeds) and set(index)<=seeds and len(index)==len(tasks)
            and set(index)==set(choices),"Invalid denominator")
    results = {}
    for arm in arms:
        counts = Counter()
        for original in control:
            seed = original["seed"]
            side = "original"
            row = index.get(seed)
            if row:
                side = choices[seed][arm]
                require(all(row["original"][k] is original[k] for k in ("win","hid","hcl")),
                        "Mismatched original result")
                if row["veto"]:
                    require(side=="original","Cannot trade from an unsettled receipt")
                else:
                    chosen = row[side]
                    counts.update(dict(compared=1,held=chosen["current"]["uid"],board=chosen["current"]["onBoard"],
                                       final=chosen["final"]["uid"],family=chosen["final"]["family"],
                                       sameSale=chosen["sold"]==row["original"]["sold"],
                                       laterSale=chosen["sold"] is not None and chosen["sold"]>row["original"]["sold"],
                                       actions=chosen["remaining"],cores14=chosen["cores14"]))
                result = row[side]
            else:
                result = original
            counts.update(dict(total=1,change=side!="original",end=side=="end",
                               win=result["win"],hid=result["hid"],hcl=result["hcl"],
                               gains=result["hcl"] and not original["hcl"],
                               losses=original["hcl"] and not result["hcl"]))
        results[arm] = dict(counts)
    return results


def fit(base,pin,save):
    root = base/ROOT
    plan = read(root/"screened.json",PIN)
    verified = read(root/"verified.json",pin)
    full = read(base/SOURCE/"verified.json",stock.TRAIN)["rows"]
    training = samples(plan,verified)
    path = root/"model"
    if save:
        path.mkdir(exist_ok=False)
    files = [Path(m.__file__) for m in (policy,policy.level,sys.modules["ark_move_policy"],
                                         sys.modules["desktop_clock"],sys.modules["desktop_joint"])]
    def models(held=None):
        return {stage:policy.train(training[stage],stage,held) for stage in policy.STAGES}
    net = dict(**FLAGS,plan=PIN,archive=pin,full=models(),scripts={p.name:digest(p) for p in [*files,Path(__file__)]})
    model = seal(path/"model.json",net,save)
    print("Model",model,flush=True)
    folds = {team:models(team) for team in policy.GROUPS}
    fold = seal(path/"folds.json",folds,save)
    choices = {}
    for q,row in zip(plan["tasks"],verified["rows"],strict=True):
        out = dict.fromkeys(ARMS,"original") if row["veto"] else forecast(folds[q["cohort"]],q["x"],row["later"])
        choices[q["seed"]] = out
    report = dict(**FLAGS,model=model,folds=fold,primary="pc",openings=len(full),opportunities=len(verified["rows"]),
                  veto=sum(r["veto"] for r in verified["rows"]),laterVeto=sum(r["laterVeto"] for r in verified["rows"]),
                  fallback=[r["seed"] for r in verified["rows"] if any(r["fallback"].values())],
                  sizes={s:len(training[s]) for s in training},decisions={str(k):v for k,v in choices.items()},
                  results=summarize(full,verified["rows"],choices,ARMS))
    print("Report",seal(path/"report.json",report,save))
    print(report["sizes"],report["veto"],report["laterVeto"],report["fallback"])
    for key in ARMS[:7]:
        print(key,report["results"][key])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("archive",help="Digest from ark_reoffer_audit")
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    fit(args.base.resolve(),args.archive,args.save)
