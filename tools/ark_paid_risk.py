"""One paid-policy decision per registered four-seat opening.

Only the first shared, actionable paid purchase supplies features. Targets
describe the full subsequent branch. Risk is a signed label, not a probability.
Run with --check to recompute the 063 training folds and final fit in memory.
Requires the private registered training archive and NumPy for fitting only.
No device actions, export of model weights or independent validation.
"""
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

if __package__:
    from . import ark_branch_rank as rank, ark_branch_audit as audit
else:
    import ark_branch_rank as rank
    import ark_branch_audit as audit


METHOD = "063-paid-risk-064-v1"
SPLIT = "abyss_split_train063"
FIELDS = ("round", "lp", "priorPrepDrop", "missing", "cashReserve", "extraSpend")
LOSSES = ("win", "hiddenReached", "hidden", "alive")
METRICS = (*LOSSES, "formed", "formedWin", "passed", "life", "lpLost", "leaks", "buys", "utility")
require = rank.require


def _quote(shop, action):
    kind = action["kind"]
    if kind == "buy":
        index = action["idx"]
        require(type(index) is int and 0 <= index < len(shop["slots"]), "invalid shop index")
        slot = shop["slots"][index]
        require(slot and slot["kind"] == "chess" and slot["sold"] is False, "invalid shop slot")
        return slot["price"]
    if kind == "level":
        return shop["upgradePrice"]
    if kind == "refresh":
        return shop["refreshPrice"]
    require(kind == "end", "unknown comparator")
    return 0


def feature(style, event):
    """Use the audit extractor signature. Style identifies a fold, never a predictor."""
    fixture = event["fixture"]
    state = fixture["state"]
    me = state["self"]
    require(state["config"]["modeId"] == rank.ABYSS and me["bandId"] == "band_bonus", "mode")
    require(event["action"]["kind"] == event["proposal"] == "buy", "not paid proposal")
    price = _quote(me["shop"], event["action"])
    original = _quote(me["shop"], event["original"])
    lp, prior, turn = me["lp"], fixture["priorLp"], event["round"]
    require(prior is not None or turn == 1, "missing prior prep LP")
    counters = (me["funds"], price, original, lp, me["deployCap"], me["deployCount"],
                lp if prior is None else prior, turn)
    require(all(type(v) is int and v >= 0 for v in counters), "impossible counters")
    require(0 < price <= me["funds"] and original <= me["funds"], "quote")
    values = (turn, lp, 0 if prior is None else max(0, prior - lp),
              max(0, me["deployCap"] - me["deployCount"]), me["funds"] - price, price - original)
    return dict(zip(FIELDS, map(float, values), strict=True))


def metrics(arm):
    values = {k: arm[k] for k in METRICS[:-2] if k != "formedWin"}
    buys = sum(e["adopted"] and e["proposal"] == "buy" for e in arm["events"])
    return dict(values, formedWin=arm["formed"] and arm["win"], buys=buys,
                utility=rank.utility(arm, rank.ABYSS))


def targets(base, alt):
    """Keep team utility separate from harm to the individual seat."""
    harm = [k for k in LOSSES if base[k] and not alt[k]]
    if alt["life"] < base["life"]:
        harm.append("life")
    harm.extend(k for k in ("lpLost", "leaks") if alt[k] > base[k])
    return dict(harm=harm, risk=1 if harm else -1, benefit=alt["utility"] - base["utility"])


def build(pair):
    require(pair["split"] == SPLIT, "unregistered training split")
    # Validate receipts and the common history before projecting pre-action fields.
    x = audit.paired_input(pair, rank.ABYSS, feature, branch="buy")
    base = metrics(pair["base"])
    buy = metrics(pair["guided"]["buy"])
    require(x is not None or base == buy, "changed without opportunity")
    return dict(seed=pair["seed"], style=pair["style"], x=x, base=base, buy=buy, **targets(base, buy))


def fit(rows):
    eligible = [row for row in rows if row["x"] is not None]
    signs = sorted({row["risk"] for row in eligible})

    def ridge(key):
        return rank.fit([(row["x"], row[key]) for row in eligible]) if eligible else None

    return dict(method=METHOD, fields=list(FIELDS), n=len(eligible), riskSigns=signs,
                threshold=rank.THRESHOLD, risk=ridge("risk") if len(signs) == 2 else None,
                benefit=ridge("benefit"))


def predict(model, x):
    """Decide once at the first possible paid switch. Do not re-score later purchases."""
    require(model["method"] == METHOD and model["threshold"] == rank.THRESHOLD
            and model["fields"] == list(FIELDS), "method mismatch")
    if x is None:
        return dict(benefitScore=None, riskScore=None, reference=False, guarded=False)
    require(set(x) == set(FIELDS) and all(type(v) in (float, int) and math.isfinite(v)
                                         for v in x.values()), "schema")
    value = rank.score(model["benefit"], x)
    signs = model["riskSigns"]
    supported = signs == [-1, 1]
    if supported:
        risk = rank.score(model["risk"], x)
        require(risk is not None, "missing risk model")
    else:
        risk = float(signs[0]) if signs else None
    require(all(z is None or math.isfinite(z) for z in (risk, value)), "invalid score")
    take = value is not None and value > rank.THRESHOLD
    return dict(benefitScore=value, riskScore=risk, reference=take, guarded=take and supported and risk < 0)


def leave_one_out(rows):
    require(len(rows) > 1 and len(rows) == len({x["seed"] for x in rows}) == len({x["style"] for x in rows}),
            "one opening per distinct seed and style required")
    for i, row in enumerate(rows):
        model = fit(rows[:i] + rows[i+1:])
        pred = predict(model, row["x"])
        yield dict(seed=row["seed"], style=row["style"], trainN=model["n"], signs=model["riskSigns"], **pred)


def summarize(rows, preds):
    require(len(rows) == len(preds) > 0, "incomplete folds")
    records = []
    confusion = dict(tp=0, tn=0, fp=0, fn=0, unsupported=0)
    for row, pred in zip(rows, preds, strict=True):
        require((row["seed"], row["style"]) == (pred["seed"], pred["style"]), "fold order")
        if row["x"] is not None:
            if pred["riskScore"] is None:
                confusion["unsupported"] += 1
            else:
                positive = pred["riskScore"] >= 0
                actual = row["risk"] > 0
                confusion[("t" if actual == positive else "f") + ("p" if positive else "n")] += 1
        delta = {k: row["buy"][k] - row["base"][k] for k in METRICS}
        records.append(dict(**row, prediction=pred, delta=delta))

    def summary(name):
        if name == "buy":
            use = [row["x"] is not None for row in rows]
        elif name == "base":
            use = [False] * len(rows)
        else:
            use = [pred[name] for pred in preds]
        arm = [row["buy" if yes else "base"] for row, yes in zip(rows, use, strict=True)]
        transitions = {}
        for key in ("win", "hiddenReached", "hidden", "formed", "alive"):
            transitions[key] = {
                label: [row["style"] for row, chosen in zip(rows, arm, strict=True)
                        if row["base"][key] == before and chosen[key] != before]
                for label, before in (("gains", False), ("losses", True))
            }
        totals = {k: sum(x[k] for x in arm) for k in METRICS}
        delta = {k: totals[k] - sum(row["base"][k] for row in rows) for k in METRICS}
        adverse = sum(yes and row["risk"] > 0 for yes, row in zip(use, rows, strict=True))
        return dict(n=len(arm), switches=sum(use), adverseSwitches=adverse, reverseProfit=None,
                    changes=transitions, deltaVsBase=delta, **totals)

    arms = {a: summary(a) for a in ("base", "buy", "reference", "guarded")}
    return dict(n=len(rows), eligible=sum(r["x"] is not None for r in rows),
                confusion=confusion, arms=arms, rows=records)


# Immutable training allocation. There is no directory or split override.
REGISTRATION = "51ee8bc5b30977e87572ed741824699f793054d8d4ecd51bedb307f69ceb616f"
RUN_LOG = "02d227ef18800a9714542d046b5a0be25d204ffef4e642e5ce2fe82444ec7a99"
ENGINES = {
    rank: "5e03ebee809e039abc2c005e87a5d876e71d7d7d62d4fec449e92167d257bc8c",
    audit: "ead40cf3a970e4fa5d232d55aae278e81934d4ed5c16d0f4646338fd65ccd80d",
}
# Canonical JSON of the original payloads, excluding private script/runner/plan hashes.
EXPECTED = {
    "model": "1749846caf19f3e342a7da3cf59bd4223519358dfc9846e26a68ac3d1168ee12",
    "oof": "5c8b3bc0948617061aacccae5504174f104a911d7bee70e0f830397f105fdb52",
}


def _read(path, expected):
    require(path.resolve() == path, "redirected training file")
    data = path.read_bytes()
    require(sha256(data).hexdigest() == expected, "training file changed")
    return json.loads(data)


def checked_inputs():
    """Read only the 13 registered training pairs. Ignore the free-offer arm."""
    for module, digest in ENGINES.items():
        code = Path(module.__file__).read_bytes().replace(b"\r\n", b"\n")
        require(sha256(code).hexdigest() == digest, "engine changed")
    root = Path(__file__).resolve().parents[1] / "runs/desktop/assessment063/training"
    registration = _read(root / "registration.json", REGISTRATION)
    log = _read(root / "run-log.json", RUN_LOG)
    seal = root / "seal.json"
    require(seal.resolve() == seal and json.loads(seal.read_bytes())["sha256"] == REGISTRATION
            == log["registration"], "invalid training seal")
    require(registration["trainingOnly"] is True and registration["deploy"] is False
            and registration["split"] == SPLIT and registration["mode"] == rank.ABYSS
            and len(registration["jobs"]) == len(log["rows"]) == 13, "training scope")
    rows = []
    for job, entry in zip(registration["jobs"], log["rows"], strict=True):
        start = job["start"]
        name = f"pairs/{start}.json"
        require(entry["name"] == name, "unregistered pair")
        pair = _read(root / name, entry["sha256"])
        require(pair["style"] == job["style"] == entry["style"]
                and pair["start"] == start <= pair["seed"] == entry["seed"] < start + 500,
                "unregistered opening")
        pair["guided"] = {"buy": pair["guided"]["buy"]}
        rows.append(build(pair))
    return rows


def fingerprint(payload):
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return sha256(data.encode("utf8")).hexdigest()


def reproduce():
    rows = checked_inputs()
    summary = summarize(rows, list(leave_one_out(rows)))
    meta = dict(method=METHOD, trainingOnly=True, deployed=False, deviceInputs=0, independentValidation=False)
    return dict(model=dict(**meta, model=fit(rows)), oof=dict(**meta, **summary))


def check():
    results = reproduce()
    for name, expected in EXPECTED.items():
        require(fingerprint(results[name]) == expected, f"{name} differs from the frozen reference")
    return dict(method=METHOD, trainingOnly=True, independentValidation=False, deployed=False,
                deviceInputs=0, modelMatched=True, oofMatched=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["--check"]:
        raise SystemExit("usage: ark_paid_risk.py --check")
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[key] = "1"
    try:
        print(json.dumps(check()))
    except FileNotFoundError:
        raise SystemExit("The registered 063 training archive is required.") from None
