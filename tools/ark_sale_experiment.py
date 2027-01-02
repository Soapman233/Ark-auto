"""Fit and compare at most one change to the first eligible last-copy sale per opening."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_sale_audit as audit
import ark_sale_policy as policy
import ark_equal_features as features
from ark_sale_collect import ARMS, FLAGS, digest, require, read, seal, stock
from desktop_clock import _AWARDS

SCENARIOS = ("pc","adb","weak","late","unresolved")
ACTIONS = (*ARMS,"raw",*SCENARIOS)


def targets(task, outcome):
    base = outcome["original"]
    labels = {}
    for k in policy.ARMS:
        v = outcome[k]
        labels[k] = dict(hidden=int(v["hcl"])-int(base["hcl"]), main=int(v["win"])-int(base["win"]),
                         entry=int(v["hid"])-int(base["hid"]), extraLast=int(v["last"] > base["last"]),
                         resold=int(v["soldStep"] is not None), retained=int(v["familyHeld"]))
    return dict(seed=task["seed"],cohort=task["cohort"],x=task["x"],effects=labels)


def forecast(net, x, award):
    """Only public card properties and features from before the sale are available."""
    scores = policy.predict(net,x)
    raw = max(("original",*policy.ARMS), key=lambda k:scores.get(k,{}).get("delta",0.))
    views = {k:policy.scenario(award=award,device="adb" if k=="adb" else "pc") for k in SCENARIOS}
    views["weak"]["scores"]["price"] = .94
    views["late"]["remainingMs"] = 12000
    views["unresolved"]["unresolvedSale"] = True
    decisions = {k:policy.choice(scores,x,v) for k,v in views.items()}
    choices = {**{a:a for a in ARMS},"raw":raw,**{k:d["arm"] for k,d in decisions.items()}}
    require(all(choices[k]=="original" for k in ("weak","late","unresolved")), "Missing review")
    return dict(choices=choices,scores=scores,decisions=decisions,award=award)


def summarize(controls, records, forecasts, arm, team=None):
    stats = Counter()
    flips = {"gain":[],"loss":[]}
    for row in controls:
        if team and row["cohort"] != team:
            continue
        s = row["seed"]
        selected = forecasts[s]["choices"][arm] if s in forecasts else "original"
        v = records[s][selected] if s in records else row
        stats.update(openings=1,win=int(v["win"]),hid=int(v["hid"]),hcl=int(v["hcl"]))
        if v["hcl"] != row["hcl"]:
            flips["gain" if v["hcl"] else "loss"].append(s)
        if s in records:
            stats.update(traced=1, other=int(selected=="other"), end=int(selected=="end"),
                         held=int(v["uidHeld"]), family=int(v["familyHeld"]), fielded=int(v["fielded"]),
                         sold=int(v["soldStep"] is not None), later=int(bool(v["laterSale"])),
                         nextSale=int(v["soldStep"] == records[s]["original"]["soldStep"]+1),
                         finalUid=int(v["finalUid"]), finalFamily=int(v["finalFamily"]),
                         last=v["last"], extra=v["extra"], offers=v["offers"], cores14=v["cores14"])
    return dict(stats,**flips)


def run(base, pin, save):
    src = base/"assessment152/sales"
    plan = read(src/"frozen.json",audit.PIN)
    data = read(src/"verified.json",pin)
    require(data["plan"] == audit.PIN and data["runner"] == digest(Path(audit.__file__))
            and all(data[k] is v for k,v in FLAGS.items())
            and all(digest(Path(__file__).with_name(name)) == code for name,code in plan["scripts"].items()),
            "Unbound training archive")
    controls = read(base/"assessment142/train/verified.json",stock.TRAIN)["rows"]
    original = {r["seed"]:r for r in controls}
    train, records = [], {}
    for q,row in zip(plan["tasks"],data["rows"],strict=True):
        s = q["seed"]
        require(row["seed"]==s and s not in records and row["cohort"]==q["cohort"]==original[s]["cohort"]
                and all(row["original"][k] is original[s][k] for k in ("win","hid","hcl")),
                "Mismatched training label")
        records[s] = row
        if not row["fallback"]:
            train.append(targets(q,row))
    require(len(records)==155 and len(original)==len(controls)==1200, "Selection drift")
    folds = {g:policy.train(train,g) for g in policy.TEAMS}
    model = dict(**FLAGS, archive=pin, full=policy.train(train), folds=folds,
                 source=digest(Path(policy.__file__)),runner=digest(Path(__file__)))
    root = src.parent/"model"
    if save:
        root.mkdir(exist_ok=False)
    key = seal(root/"model.json",model,save)
    cards = features._cards()[0]
    forecasted = {}
    for q in plan["tasks"]:
        if not records[q["seed"]]["fallback"]:
            award = cards[q["other"]["code"]]["chessId"] in _AWARDS["rewardSales"]
            forecasted[q["seed"]] = forecast(folds[q["cohort"]],q["x"],award)
    summary = {k:summarize(controls,records,forecasted,k) for k in ACTIONS}
    teams = {g:{k:summarize(controls,records,forecasted,k,g) for k in ACTIONS} for g in policy.TEAMS}
    report = dict(**FLAGS, model=key, selected=len(records), train=len(train), synthetic=True,
                  comparison="leave one team out on training openings only", promotion=False,
                  forecasts=forecasted, summary=summary, teams=teams)
    print(key,seal(root/"results.json",report,save))
    for k in ACTIONS:
        print(k,summary[k])


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path)
    cli.add_argument("--verified",required=True)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    run(args.base.resolve(),args.verified,args.save)
