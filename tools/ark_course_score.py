"""Score frozen R10 development forecasts. No private engine or device required."""
from argparse import ArgumentParser
from collections import Counter
from math import comb
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_course_trial as trial
from ark_course_trial import ARMS, SCENARIOS, course, digest, read, require, seal

VERIFIED = "6a66523e0fc5b0d0d0f7b87aa8a65cd8199ff822ab3b0844165a998b00d00e18"
METRICS = ("win", "hid", "hcl")


def picks(task, scenario, two_buys):
    """The stricter sensitivity test may only veto on the pre-purchase observation."""
    blank = dict.fromkeys(ARMS, False)
    if task["status"] == "absent":
        return False, blank
    answer = task["answers"][scenario]
    allowed, choices = answer["eligible"], answer["picks"]
    require(type(allowed) is bool and set(choices) == set(ARMS) and choices["original"] is False
            and all(type(v) is bool for v in choices.values()), "Bad policy decision")
    require(task["status"] in ("replay", "retain") and
            (not any(choices.values()) or (allowed and task["status"] == "replay")), "Untraced decision")
    if two_buys and allowed:
        gate = course.budget(task["offer"], task["x"], scenario)
        require(gate["status"] == "eligible", "Changed clock")
        if gate["remainingMs"] <= gate["readyMs"]+2*(gate["buyMs"]+gate["scanMs"]):
            return False, blank
    return allowed, choices


def paired(current, previous):
    """Report exact paired flips. All probabilities are descriptive."""
    gain, loss = [], []
    for (s, a), (t, b) in zip(current, previous, strict=True):
        require(s == t, "Different opening order")
        if a != b:
            (gain if a else loss).append(s)
    n = len(gain)+len(loss)
    p = 2*sum(comb(n, k) for k in range(min(len(gain), len(loss))+1))/(2**n)
    return dict(gain=gain, loss=loss, p=min(1., p))


def measure(batch, arm):
    changed, refreshed, conflicts = [], [], []
    sale = Counter()
    totals = {phase: Counter() for phase in ("buy", "final")}
    scores = {phase: [] for phase in totals}
    for r, _, choices in batch:
        seed = r["seed"]
        yes = choices[arm]
        if yes:
            changed.append(seed)
        original = r.get("original", r)
        buy = r["changed"] if yes else original
        final = r["refresh"] if yes and "refresh" in r else buy
        if yes and "refresh" in r:
            refreshed.append(seed)
        if yes and not buy["proof"]["verifiedPayment"]:
            require("refresh" not in r, "Refresh after payment conflict")
            conflicts.append(seed)
        for phase, result in (("buy", buy), ("final", final)):
            require(all(type(result[m]) is bool for m in METRICS)
                    and result["hcl"] <= result["hid"] <= result["win"], "Bad settlement")
            totals[phase].update({m: int(result[m]) for m in METRICS})
            scores[phase].append((seed, result["hcl"]))
        if "original" in r:
            sale.update(traced=1, last=final["last"], buyLast=buy["last"], cores14=final["cores14"],
                        actions=len(final["actions"]), offers=final["actions"].count("offer"))
    base = [(r["seed"], r["hcl"]) for r, _, _ in batch]
    return dict(changed=changed, refreshed=refreshed, conflicts=conflicts, tracedOnly=dict(sale),
                buy=dict(totals["buy"]), final=dict(totals["final"]),
                buyVsOriginal=paired(scores["buy"], base), vsBuy=paired(scores["final"], scores["buy"]),
                vsOriginal=paired(scores["final"], base))


def table(batch):
    arms = {a: measure(batch, a) for a in ARMS}
    return dict(openings=len(batch), eligible=sum(ok for _, ok, _ in batch), arms=arms,
                sameChoices=arms["bond"]["changed"] == arms["pooled"]["changed"])


def criteria(arms):
    candidate, original = arms["pooled"], arms["original"]
    return dict(beatsOriginal=candidate["final"]["hcl"] > original["final"]["hcl"],
                beatsBond=candidate["final"]["hcl"] > arms["bond"]["final"]["hcl"],
                main=candidate["final"]["win"] >= original["final"]["win"],
                entry=candidate["final"]["hid"] >= original["final"]["hid"],
                last=candidate["tracedOnly"]["last"] <= original["tracedOnly"]["last"],
                cleanProtocol=not any(a["conflicts"] for a in arms.values()))


def evaluate(tasks, rows, scenario, two_buys=False):
    batch, seen = [], set()
    for task, r in zip(tasks, rows, strict=True):
        seed = task["seed"]
        require(type(seed) is int and seed not in seen and r["seed"] == seed and
                r["cohort"] == task["cohort"] and r["cohort"] in course.GROUPS, "Opening mismatch")
        seen.add(seed)
        replay = task["status"] == "replay"
        require(("original" in r) == ("changed" in r) == replay and (replay or "refresh" not in r)
                and (not replay or all(r[m] is r["original"][m] for m in METRICS)), "Bad control")
        batch.append((r, *picks(task, scenario, two_buys)))
    report = table(batch)
    report["teams"] = {g: table([v for v in batch if v[0]["cohort"] == g])
                       for g in course.GROUPS if any(v[0]["cohort"] == g for v in batch)}
    return report


def score(base, save=False):
    root = base/"assessment150"
    verified = read(root/"verified.json", VERIFIED)
    forecast = read(root/"forecasts.json", verified["forecasts"])
    plan = read(root/"control/frozen.json", forecast["plan"])
    tasks, rows = forecast["tasks"], verified["rows"]
    require(len(tasks) == trial.SIZE and plan["primaryScenario"] == trial.PRIMARY and
            plan["candidate"] == "pooled" and plan["arms"] == list(ARMS) and
            plan["scenarios"] == list(SCENARIOS) and all(o[k] is v for k, v in trial.FLAGS.items()
            for o in (plan, forecast, verified)), "Wrong cohort")
    require(all(want == {k: t[k] for k in want} for want, t in zip(plan["groups"], tasks, strict=True)),
            "Different registered teams")
    results = {s: evaluate(tasks, rows, s) for s in SCENARIOS}
    sensitivity = {s: evaluate(tasks, rows, s, True) for s in ("adb", "pc", "long")}
    primary = results[trial.PRIMARY]["arms"]
    report = dict(**trial.FLAGS, verified=VERIFIED, forecasts=verified["forecasts"],
                  runner=digest(Path(__file__)), primary=trial.PRIMARY, results=results,
                  twoOrdinaryBuys=sensitivity, criteria=criteria(primary), promotion=False,
                  change="Debit conflict retained, no second intervention. Development only.")
    print(seal(root/"score.json", report, save), report["criteria"])
    for key, v in primary.items():
        print(key, len(v["changed"]), len(v["refreshed"]), v["buy"], v["final"], v["tracedOnly"], v["vsOriginal"])


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path)
    cli.add_argument("--save", action="store_true")
    args = cli.parse_args()
    score(args.base.resolve(), args.save)
