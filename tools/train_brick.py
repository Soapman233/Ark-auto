"""Fit paired action advantages for bridge, protection and follow-up play."""
import json
import math
import sys

import torch
from train_bond_ranker import PEAK_GOAL
from train_silver_six import fit_batch

PREFIX = 'brick-v1-'
MODES = {'bridge', 'protect', 'relay'}


def examples(data):
    features, rows = data['features'], data['rows']
    if (not isinstance(features, list) or not features
            or any(not isinstance(name, str) or not name.strip() for name in features)
            or len(set(features)) != len(features) or not isinstance(rows, list) or not rows):
        raise ValueError('积木训练特征或样本无效')
    for row in rows:
        x = row['x']
        if (not isinstance(x, list) or len(x) != len(features) or type(row['seed']) is not int
                or any(type(v) not in (int, float) or not math.isfinite(v) for v in [*x, row['delta']])):
            raise ValueError('积木训练行无效')
    return features, rows, PEAK_GOAL, {'objective': 'brick-v1'}, {}, [row['delta'] for row in rows]


def run(request):
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    nets = {}
    for mode, data in request['datasets'].items():
        if mode not in MODES or data['rule'] != PREFIX + mode or data['goal'] != PEAK_GOAL:
            raise ValueError('积木训练来源与目标不匹配')
        nets[mode], _ = fit_batch(data, device, make_examples=examples, rule_prefix=PREFIX)
    return {'nets': nets, 'device': device}


if __name__ == '__main__':
    json.dump(run(json.load(sys.stdin)), sys.stdout, ensure_ascii=False, allow_nan=False)
