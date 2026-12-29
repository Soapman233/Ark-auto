"""Offline retraining for reviewed supply lookalikes. No action interface.

Compare against the original one-pass protocol, then give the archive half
of the negative class. Repeat mining on development rows only. An abstention
on a reviewed negative is also a miss. Never generate a second copy of a row.
"""
from collections import Counter
import numpy as np

import ark_supply_retrain as prior
import ark_supply_vision as vision


def _weights(original, negatives):
    # Each class gets an equal share. Within each class and source family,
    # split equally by recording first, then by frame, as in the original fit.
    counts = Counter((r["label"], r["match"].casefold()) for r in original)
    matches = Counter(label for label, _ in counts)
    extra = Counter(r["match"].casefold() for r in negatives)
    n = len(matches)
    weights = [(.5 if extra and r["label"] == "other" else 1.) /
               (n * matches[r["label"]] * counts[r["label"], r["match"].casefold()])
               for r in original]
    weights.extend(.5 / (n * len(extra) * extra[r["match"].casefold()]) for r in negatives)
    return np.asarray(weights)


def _fit(original, negatives, baseline):
    if not negatives:
        return baseline
    rows = original + negatives
    weights = _weights(original, negatives)
    classes = baseline["classes"]
    x = np.vstack([r["features"] for r in rows])
    y = np.eye(len(classes))[[classes.index(r["label"]) for r in rows]]
    center, offset = weights @ x, weights @ y
    if not np.allclose(offset, 1. / len(classes)):
        raise ValueError("类别权重不平衡")
    a = (x-center) * np.sqrt(weights[:, None])
    b = (y-offset) * np.sqrt(weights[:, None])
    if len(a) < a.shape[1]:
        coef = a.T @ np.linalg.solve(a @ a.T + .015*np.eye(len(a)), b)
    else:
        coef = np.linalg.solve(a.T @ a + .015*np.eye(a.shape[1]), a.T @ b)
    return dict(baseline, coef=coef.tolist(), bias=(offset-center @ coef).tolist())


def experiment(original, development, holdout):
    """Compare two fixed passes to the earlier method, with creator-out folds."""
    original, development, holdout = map(list, (original, development, holdout))
    if any(r.get("label") not in vision.CLASSES for r in original):
        raise ValueError("原始标注不完整")
    # Reproduce the previous comparison and its SHA, identity and leakage checks.
    previous = prior.experiment(original, development, holdout)
    vision.check_splits(original, development)
    baseline = vision.fit(original)

    def train(pool, unseen, first):
        vision.check_splits(original + pool, unseen)
        model = baseline
        used = set()
        passes = []
        for _ in range(2):
            extra = [r["sha256"] for r in pool if r["sha256"] not in used and
                     prior._prediction(model, r) != "other"]
            if not passes and extra != first["added"]:
                raise ValueError("首轮错例集合已变化")
            if extra:
                used.update(extra)
                model = _fit(original, [r for r in pool if r["sha256"] in used], baseline)
            passes.append(dict(added=extra, total=len(used),
                               unresolved=sum(prior._prediction(model, r) != "other" for r in pool)))
        stats = prior._stats(baseline, model, unseen)
        stats.update(passes=passes, previous=first["transitions"])
        return model, stats

    folds = {}
    for creator, first in previous["folds"].items():
        pool = [r for r in development if r["creator"].casefold() != creator]
        group = [r for r in development if r["creator"].casefold() == creator]
        _, folds[creator] = train(pool, group, first)
    model, held = train(development, holdout, previous["holdout"])
    return dict(offline=True, deployable=False, canClick=False, deviceInputs=0,
                verifiedLive=False, receiptVerified=False, independentStandardPositive=False,
                weights=model, folds=folds, holdout=held,
                originalInSample=prior._stats(baseline, model, original))
