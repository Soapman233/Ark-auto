"""Leave one team out. The second choice is conditional on a completed first purchase."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_move_policy as solver
import ark_second_audit as audit
import ark_second_policy as model
from ark_second_collect import PARENT, first, read, seal, require, digest, FLAGS, ACTIONS

FORECAST = "b791fcf1e34bc47fdd31620044570f64f321bb3a040d96eae16869ce09731b12"
ARMS = ("original", "changed", "end", "refresh", "raw", "pc", "adb", "long", "weak", "sale", "late")
GROUPS = model.policy.GROUPS


def join(plan, inputs, labels):
    rows = []
    for task, obs, row in zip(plan["tasks"], inputs, labels["rows"], strict=True):
        q = task["first"]
        require(row["seed"] == q["seed"] and row["cohort"] == q["cohort"] and row["free"] == obs["free"]
                and row["overflow"] is obs["overflow"], "Mixed decisions")
        if row["fallback"] or row["overflow"]:
            require("effects" not in row, "Unverified target")
            continue
        effects = {k: first.effects(row["changed"], row[k]) for k in ACTIONS}
        audit.match(row["effects"], effects, "Inconsistent labels")
        rows.append(dict(seed=q["seed"], cohort=q["cohort"], x=obs["x"], effects=effects))
    return rows


def choices(net, q, obs):
    scores = model.predict(net, obs["x"])
    values = {"changed": 0., **{k: v["gain"]-v["loss"] for k, v in scores.items()}}
    raw = max(values, key=values.__getitem__)
    selections = dict(original="original", changed="changed", end="end", refresh="refresh", raw=raw)
    # Abstention keeps the simulator's greedy continuation. It never rewinds
    # a purchase or grants permission to proceed on a real device.
    reports = {}
    for name in ARMS[5:]:
        v = model.risk.scenario(q, device="adb" if name == "adb" else "pc")
        v["deployed"] = int(obs["x"][model.INPUTS.index("deployed")])
        if name == "long":
            v.update(initialMs=121000, hudMs=120000)
        if name == "weak":
            v["scores"] = dict.fromkeys(model.risk.SCORES, .94)
        if name == "sale":
            v["unresolvedSale"] = True
        if name == "late":
            v.update(initialMs=51000, hudMs=50000)
        reports[name] = model.compare(q, obs, scores, v)
        selections[name] = reports[name]["choice"] or "changed"
    require(tuple(selections) == ARMS and all(selections[k] == "changed" for k in ("weak", "sale", "late")),
            "Risk veto changed action")
    return dict(scores=scores, checks=reports, picks=selections)


def measures(labels, forecasts, arm, team=None):
    n = Counter()
    for row in labels["rows"]:
        if team is not None and row["cohort"] != team:
            continue
        chosen = forecasts[row["seed"]]["picks"][arm]
        r, control = row[chosen], row["changed"]
        trade = r["buy"]
        n.update(openings=1, ends=int(chosen == "end"), refreshes=int(chosen == "refresh"),
                 win=int(r["win"]), hid=int(r["hid"]), hcl=int(r["hcl"]),
                 gain=int(r["hcl"] and not control["hcl"]), loss=int(control["hcl"] and not r["hcl"]),
                 last=len(trade["lastCoreSales"]), firstResold=int(trade["sold"]),
                 cores14=r["cores14"], full14=int(r["full14"]), fallback=int(chosen in row["fallback"]))
        if chosen != "original":
            s = r["second"]
            n.update(debit=s["debit"], secondResold=int(s["soldStep"] is not None),
                     subsequent=s["remainingSteps"])
    return dict(n)


def chained(batch, src, labels, forecasts):
    """Do not use a known future buyback to decide whether to make the first purchase."""
    prior = read(src/"held-teams.json", FORECAST)["forecasts"]
    original = read(batch/"train"/"verified.json", first.collect.TRAIN)["rows"]
    parents = {r["seed"]: r for r in read(src/"verified.json", PARENT)["rows"]}
    triples = {r["seed"]: r for r in labels["rows"]}
    require(len(original) == len({r["seed"] for r in original}) == 1200 and
            {s for s, r in parents.items() if "effects" in r} == set(map(int, prior)), "Missing controls")
    result = {}
    for arm in ("original", "changed", "pc", "adb", "long"):
        n = Counter()
        for control in original:
            s = control["seed"]
            selected = "protected" if arm != "adb" else "emulator"
            active = arm != "original" and prior.get(str(s), {}).get("changes", {}).get(selected, False)
            r = control
            if active:
                n["first"] += 1
                r = parents[s]["changed"]
                if s in triples:
                    n["eligible"] += 1
                    pick = forecasts[s]["picks"][arm]
                    n["second"] += int(pick in ACTIONS)
                    r = triples[s][pick]
            n.update(openings=1, win=int(r["win"]), hid=int(r["hid"]), hcl=int(r["hcl"]),
                     gain=int(r["hcl"] and not control["hcl"]), loss=int(control["hcl"] and not r["hcl"]))
        result[arm] = dict(n)
    return result


def train(batch, src, out, pin, save):
    plan = read(out/"frozen.json", audit.PLAN)
    inputs = [model.observe(src/"changed"/str(t["first"]["seed"]), t) for t in plan["tasks"]]
    labels = read(out/"verified.json", pin)
    require(labels["plan"] == audit.PLAN and all(labels[k] is v for k, v in FLAGS.items()) and
            labels["sources"][Path(audit.__file__).name] == digest(Path(audit.__file__)), "Unverified training data")
    rows = join(plan, inputs, labels)
    estimators = {g: model.ensemble(rows, g) for g in GROUPS}
    files = [Path(__file__)] + [Path(m.__file__) for m in (model, solver, model.features, model.risk, model.policy)]
    raw = dict(**FLAGS, labels=pin, primary="pc", synthetic=True, groups=estimators, full=model.ensemble(rows),
               prior=FORECAST, sources={p.name: digest(p) for p in files})
    model_sha = seal(out/"models.json", raw, save)
    pred = {}
    for t, obs in zip(plan["tasks"], inputs, strict=True):
        q = t["first"]
        point = {k: v for k, v in q.items() if k not in ("seed", "block", "cohort")}
        pred[q["seed"]] = choices(estimators[q["cohort"]], point, obs)
    sha = seal(out/"held-teams.json", dict(**FLAGS, model=model_sha, forecasts=pred), save)
    def table(g=None):
        return {k: measures(labels, pred, k, g) for k in ARMS}
    results = dict(**FLAGS, predictions=sha, conditional=table(), training=len(rows),
                   teams={g: table(g) for g in GROUPS}, chained=chained(batch, src, labels, pred))
    score = seal(out/"scores.json", results, save)
    print("model", model_sha, "held teams", sha, "score", score)
    for k, v in results["conditional"].items():
        print(k, v)
    print("all openings", results["chained"])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for k in ("batch", "src", "out"):
        parser.add_argument(k, type=Path)
    parser.add_argument("--verified", required=True)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    train(args.batch.resolve(), args.src.resolve(), args.out.resolve(), args.verified, args.save)
