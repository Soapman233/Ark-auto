"""Fit the advantage of committing to one visible specialist proposal."""
import json
import math
import sys
import torch
from train_bond_ranker import PEAK_GOAL
from train_silver_six import fit_batch

PREFIX = 'special-v1-'
MODES = {'build', 'sustain', 'level', 'merge', 'entry', 'grow', 'hold', 'pivot', 'focus'}


def examples(data):
    features, rows = data['features'], data['rows']
    if not features or len(set(features)) != len(features) or not rows:
        raise ValueError('缺少专项样本或特征名有重复')
    for row in rows:
        if (len(row['x']) != len(features) or type(row['seed']) is not int
                or not all(math.isfinite(x) for x in [*row['x'], row['delta']])):
            raise ValueError('训练行无效')
    # JS computes the same per-arm return for training and validation.
    return features, rows, PEAK_GOAL, {'objective': 'special-v1'}, {}, [r['delta'] for r in rows]


def run(request):
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    nets = {}
    for k, d in request['datasets'].items():
        if k not in MODES or d['rule'] != PREFIX + k or d['goal'] != PEAK_GOAL:
            raise ValueError('专项来源与目标不匹配')
        nets[k], _ = fit_batch(d, device, make_examples=examples, rule_prefix=PREFIX)
    return dict(device=device, nets=nets)


if __name__ == '__main__':
    json.dump(run(json.load(sys.stdin)), sys.stdout, ensure_ascii=False, allow_nan=False)
