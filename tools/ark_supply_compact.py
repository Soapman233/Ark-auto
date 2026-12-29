"""Offline two-class ablation with no action or equipment-receipt outputs.

Isolate the title and six card slots. Discard player prompts, inventory and
popup/button regions. The full frame signature remains for split checks.
"""
import numpy as np
import ark_supply_vision as vision
import ark_supply_replay_fit as replay

TITLE = 2 * 16 * 6
SLOTS = 6 * 7
WIDTH = sum(2*w*h for *_,w,h in vision.REGIONS) + SLOTS


def project(row):
    x = np.asarray(row["features"], dtype=float)
    if x.shape != (WIDTH,) or not np.isfinite(x).all() or vision.REGIONS[0][-2:] != (16, 6):
        raise ValueError("原始特征不完整")
    return dict(row,features=np.concatenate((x[:TITLE],x[-SLOTS:])))


def experiment(original,development,holdout):
    batches = [list(map(project,rows)) for rows in (original,development,holdout)]
    if {r["label"] for r in batches[0]} != {"other","peer"}:
        raise ValueError("仅支持队友和其他页面对照")
    result = replay.experiment(*batches)
    # Different input width. Keep the offline wrapper and mark the projection.
    return dict(result,projection="title-six-slots-v1",inputWidth=WIDTH,width=TITLE+SLOTS)
