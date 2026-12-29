"""Offline negative mining on reviewed recording frames. Never export an action model.

Rows have the ark_supply_vision feature schema plus sha256 of the source frame.
Prior positive examples stay fixed. External rows must all be reviewed negatives.
"""
from collections import Counter
import re

import ark_supply_vision as vision


def _prediction(weights, row):
    return vision.predict(weights, row["features"], panel=row["panel"])[0]


def _stats(before, after, rows):
    pairs = [(_prediction(before,r), _prediction(after,r)) for r in rows]
    return {
        "frames": len(rows),
        "transitions": dict(Counter(a+"->"+b for a,b in pairs)),
        "regressions": [r["sha256"] for r,(a,b) in zip(rows,pairs,strict=True)
                        if a == r["label"] and b != r["label"]],
        "falseSupply": sum(r["label"] == "other" and b not in ("other",vision.UNKNOWN)
                           for r,(_,b) in zip(rows,pairs,strict=True)),
    }


def experiment(original, development, holdout):
    """Mine once per frame and split *before* mining, including easy negatives.

    Rebuild every fold from the original examples. Replaying this experiment
    does not append weights, duplicate frames or optimize on the held-out group.
    """
    original, development, holdout = map(list,(original,development,holdout))
    if not original or not development or not holdout:
        raise ValueError("需要原始样本、错例候选和完整留出组")
    if any(r.get("label")!="other" for r in development+holdout):
        raise ValueError("外部录像仅允许人工核对的非补给画面")
    seen = set()
    for r in original+development+holdout:
        digest = r.get("sha256")
        if not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest) or digest in seen:
            raise ValueError("画面摘要缺失或重复")
        seen.add(digest)
        if any(not isinstance(r.get(k),str) or not r[k].strip() or r[k]!=r[k].strip()
               for k in ("sourceSha","creator","match")):
            raise ValueError("作者、场次或来源缺失")
    vision.check_splits(original+development,holdout)
    baseline = vision.fit(original)
    authors = sorted({r["creator"].casefold() for r in development})
    if len(authors)<2:
        raise ValueError("逐作者留出至少需要两组开发录像")

    def fit_once(pool, unseen):
        vision.check_splits(original+pool,unseen)
        hard = [r for r in pool if _prediction(baseline,r)!="other"]
        candidate = vision.fit(original+hard) if hard else baseline
        result = _stats(baseline,candidate,unseen)
        result["added"] = [r["sha256"] for r in hard]
        return candidate, result

    folds = {}
    for key in authors:
        pool = [r for r in development if r["creator"].casefold()!=key]
        unseen = [r for r in development if r["creator"].casefold()==key]
        _,folds[key] = fit_once(pool,unseen)
    weights, held = fit_once(development,holdout)
    # The wrapper deliberately has no top-level coefficients or operational mode.
    return dict(offline=True, canClick=False, verifiedLive=False, deployable=False,
                receiptVerified=False, deviceInputs=0, independentStandardPositive=False,
                weights=weights, folds=folds, holdout=held,
                originalInSample=_stats(baseline,weights,original))
