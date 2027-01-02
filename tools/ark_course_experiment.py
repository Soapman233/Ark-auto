"""Train on complete purchase courses, including openings without any follow-up.

The model sees only the first observation. After buying, a second observation
can replace an immediate greedy buyback with a single legal safe-shelf refresh.
Any other greedy continuation is preserved. No simulator input reaches a device.
"""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_equal_experiment as equal
import ark_second_policy as second
import ark_second_audit as audit
from ark_second_collect import FLAGS, PARENT, read, require, digest, seal, first
from ark_equal_experiment import policy, risk, INPUTS, GROUPS

TRIPLES = "b1b59925b2c0c5ba502f9418b71f6c4d5d9a868c19cfb989f45f288bde8be86f"
ARMS = ("original", "always", "bond", "raw", "pc", "adb", "long", "weak", "late", "sale")


def refresh_after_purchase(obs):
    return all(obs.get(k) is False for k in ("overflow", "unsettled", "core", "merge"))


def budget(q, x, name):
    """Charge the possible second action before the first decision, without observing its outcome."""
    v = risk.scenario(q, device="adb" if name == "adb" else "pc")
    v["deployed"] = int(x[INPUTS.index("deployed")])
    if name == "long":
        v.update(initialMs=121000, hudMs=120000)
    if name == "weak":
        v["scores"] = dict.fromkeys(risk.SCORES, .94)
    if name == "late":
        v.update(initialMs=51000, hudMs=50000)
    if name == "sale":
        v["unresolvedSale"] = True
    gate = risk.assess(q, v)
    if gate["status"] != "eligible":
        return gate
    if q["room"] < policy.RULE["reserveSlots"]:
        return dict(gate, status="rejected", reason="lastSlot")
    ready, left = gate["readyMs"], gate["remainingMs"]
    refresh = round(risk.PrepClock()._reserve_for("refresh", False)*1000)-ready
    need = gate["requiredMs"]+refresh+gate["scanMs"]
    if left <= need:
        return dict(gate, status="rejected", reason="sequenceTime", requiredMs=need)
    cost = .4*(1-min(v["scores"].values()))+.05*(need-ready)/(left-ready)
    return dict(gate, requiredMs=need, cost=cost)


def predict(net, q, x):
    """No follow-up feature or eligibility flag is available here."""
    pred = policy.predict(net, x)
    checks = {k: policy.select(pred, budget(q, x, k)) for k in ARMS[4:]}
    changes = dict(original=False, always=True, bond=x[INPUTS.index("bondDelta")] > 0.,
                   raw=bool(pred and pred["delta"] > 0), **{k: v["change"] for k, v in checks.items()})
    require(not any(changes[k] for k in ("weak", "late", "sale")), "Missing veto")
    return dict(changes=changes, scores=pred, checks=checks)


def courses(src, out, parents):
    """Construct training targets only, never model inputs."""
    plan = read(out/"frozen.json", audit.PLAN)
    trials = read(out/"verified.json", TRIPLES)
    require(trials["plan"] == audit.PLAN and not any(r["fallback"] for r in trials["rows"]), "Unknown trials")
    follow = {}
    for t, row in zip(plan["tasks"], trials["rows"], strict=True):
        s = row["seed"]
        require(s == t["first"]["seed"] and s not in follow, "Wrong second step")
        obs = second.observe(src/"changed"/str(s), t)
        require(row["overflow"] is obs["overflow"], "Changed reserve")
        follow[s] = row["refresh"] if refresh_after_purchase(obs) else None
    require(len(follow) == 438 and sum(v is not None for v in follow.values()) == 414, "Scope changed")
    combined = []
    for row in parents["rows"]:
        new = follow.get(row["seed"])
        if new is not None:
            require("effects" in row, "Unpaired change")
            row = dict(row, changed=new, effects=first.effects(row["original"], new))
        combined.append(row)
    return dict(parents, rows=combined), {s for s, v in follow.items() if v is not None}


def measure(base, pairs, pred, seconds, key, group=None):
    n = Counter()
    rows = {r["seed"]: r for r in pairs["rows"]}
    require(set(pred) == {s for s, row in rows.items() if not row["inventoryConflict"]}, "Dropped predictions")
    for g in base["rows"]:
        if group is not None and g["cohort"] != group:
            continue
        s = g["seed"]
        change = s in pred and pred[s]["changes"][key]
        r = rows[s]["changed"] if change else g
        n.update(openings=1, changed=int(change), refresh=int(change and s in seconds),
                 fallback=int(change and bool(rows[s]["fallback"])), win=int(r["win"]), hid=int(r["hid"]),
                 hcl=int(r["hcl"]), gain=int(r["hcl"] and not g["hcl"]), loss=int(g["hcl"] and not r["hcl"]))
        if s in rows and "effects" in rows[s]:
            outcome = rows[s]["changed" if change else "original"]
            n.update(last=len(outcome["buy"]["lastCoreSales"]), sold=int(outcome["buy"]["sold"]),
                     cores14=outcome["cores14"], full14=int(outcome["full14"]))
    return dict(n)


def train(batch, src, out, dest, save):
    frozen = read(src/"frozen.json", first.PLAN)
    observed = equal.observations(batch, src, frozen)
    base = read(batch/"train"/"verified.json", first.collect.TRAIN)
    parents = read(src/"verified.json", PARENT)
    pairs, seconds = courses(src, out, parents)
    rows = equal.join(frozen, observed, pairs, base)
    nets = {g: policy.ensemble(rows, g) for g in GROUPS}
    sources = [Path(__file__), *(Path(m.__file__) for m in (policy, equal, equal.features, risk, second, equal.ark_move_policy))]
    models = dict(**FLAGS, version="ark-course-1", parent=PARENT, triples=TRIPLES, primary="pc", synthetic=True,
                  groups=nets, full=policy.ensemble(rows), sources={p.name: digest(p) for p in sources})
    if save:
        dest.mkdir(parents=True, exist_ok=False)
    model_sha = seal(dest/"models.json", models, save)
    pred = {}
    for q, obs in zip(frozen["tasks"], observed, strict=True):
        if obs["x"] is None:
            continue
        view = {k: v for k, v in q.items() if k not in ("block", "seed", "cohort")}
        pred[q["seed"]] = predict(nets[q["cohort"]], view, obs["x"])
    sha = seal(dest/"held-teams.json", dict(**FLAGS, model=model_sha, forecasts=pred), save)
    def table(team=None):
        return {k: measure(base, pairs, pred, seconds, k, team) for k in ARMS}
    score = dict(**FLAGS, synthetic=True, predictions=sha, training=len(rows), results=table(),
                 teams={g: table(g) for g in GROUPS})
    report = seal(dest/"scores.json", score, save)
    print("model", model_sha, "predictions", sha, "report", report)
    for k, v in score["results"].items():
        print(k, v)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for k in ("batch", "src", "out", "dest"):
        parser.add_argument(k, type=Path)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    train(args.batch.resolve(), args.src.resolve(), args.out.resolve(), args.dest.resolve(), args.save)
