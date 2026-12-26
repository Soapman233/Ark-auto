"""Train paired reward differences. Each opening appears once per branch."""
import argparse
import json
from pathlib import Path
import torch
from train_bond_ranker import training_examples, PEAK_GOAL
from train_silver_six import dump, fit_batch

ROOT = Path(__file__).resolve().parents[1] / 'runs/bond-training/court-11'
PREFIX = 'silver-eleven-v1-'
ARMS = ('pallas', 'sargon', 'variety')


def paired(data):
    features, rows, goal, weights, caps, deltas = training_examples(data)
    arm = data['rule'].removeprefix(PREFIX)
    if goal != PEAK_GOAL or arm not in ARMS or data['rule'] != PREFIX + arm:
        raise ValueError('第十一轮训练目标无效')
    weights = dict(weights, cleared=10., target=2., mid=.4, near=.9, crossed=4.,
                   diversity=1., double=1., support=.35, active=.45, court=2., streak=.15)
    caps = dict(caps, target=501, streak=5)

    def extra(o):
        t = o['target']
        if (type(t) is not int or not 0 <= t <= o['peak'] or
                type(o['otherHigh']) is not int or not 0 <= o['otherHigh'] <= o['high'] or
                type(o['streak']) is not int or not 0 <= o['streak'] <= 15 or
                any(type(o[k]) is not bool for k in ('doublePallas','doubleRose','courtCap')) or
                (o['courtCap'] and (o['peak'] != 999 or not o['streak']))):
            raise ValueError('叠层或阵容记录不一致')
        if not o['hiddenCleared']:
            return 0.
        return (weights['cleared'] + weights['target'] * min(1., t / caps['target']) ** 2
                + weights['mid'] * (t >= 200) + weights['near'] * (t >= 400)
                + weights['crossed'] * (t > 500) + weights['diversity'] * o['otherHigh']
                + weights['court'] * o['courtCap'] + weights['streak'] * min(5, o['streak'])
                + weights['active'] * (arm == 'sargon' and t > 0)
                + (weights['double'] * o['doublePallas'] + weights['support'] * o['doubleRose'])
                * (arm == 'pallas' and t >= 200))

    for i, row in enumerate(rows):
        deltas[i] += extra(row['alternative']) - extra(row['baseline'])
    return features, rows, goal, weights, caps, deltas


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('round', type=int)
    ap.add_argument('--device', choices=['cuda','cpu'], default='cuda')
    args = ap.parse_args()
    if args.round <= 0:
        raise ValueError('无效轮次')
    root = ROOT / 'cycles' / str(args.round)
    print('Training', args.round, torch.cuda.get_device_name() if args.device == 'cuda' else 'CPU')
    for p in ARMS:
        d = json.loads((root / (p+'.json')).read_text(encoding='utf-8'))
        if d['rule'] != PREFIX+p:
            raise ValueError('训练分支与数据源不符')
        model, _ = fit_batch(d, args.device, make_examples=paired, rule_prefix=PREFIX)
        dump(root/'nets', p, model)
        print(p, model['training']['rows'], round(model['training']['rmse'], 5))