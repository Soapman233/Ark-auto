"""Fit alternative vs eighth-round play from identical opening states."""
import argparse
import json
from pathlib import Path
import torch
from train_bond_ranker import training_examples, PEAK_GOAL
from train_silver_six import dump, fit_batch

ROOT = Path(__file__).resolve().parents[1] / 'runs/bond-training/court-09'
PREFIX = 'silver-nine-v1-'
PLANS = ('early', 'commit', 'core', 'relay', 'engine')


def paired(data):
    features, rows, goal, weights, caps, deltas = training_examples(data)
    plan = data['rule'].removeprefix(PREFIX)
    if data['rule'] != PREFIX+plan or plan not in PLANS or goal != PEAK_GOAL:
        raise ValueError('第九轮策略或阈值错误')
    weights = dict(weights, clear=4., outside=1.6, target=1.4, kept=.4, mid=.5,
                   multi=1., court=1.2, targetHigh=.9, outsideHigh=1.5)
    caps = dict(caps, target=501, outside=501)

    def bonus(o):
        target, outside = o['target'], o['outside']
        if (type(o['courtHigh']) is not bool or
                any(type(v) is not int or not 0 <= v <= o['peak'] for v in [outside, target])
                or target > outside or (o['courtHigh'] and o['peak'] <= 500)):
            raise ValueError('第九轮追叠记录异常')
        if not o['hiddenCleared']:
            return 0.
        return (weights['clear'] + weights['outside'] * min(outside / caps['outside'], 1.) ** 2
                + weights['outsideHigh'] * (outside > 500)
                + weights['target'] * min(target / caps['target'], 1.)
                + weights['kept'] * (target > 0) + weights['mid'] * (target >= 200)
                + weights['targetHigh'] * (target > 500) + weights['multi'] * (o['high'] >= 2)
                + weights['court'] * o['courtHigh'])

    for i, row in enumerate(rows):
        deltas[i] += bonus(row['alternative']) - bonus(row['baseline'])
    return features, rows, goal, weights, caps, deltas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--device', choices=['cuda', 'cpu', 'auto'], default='auto')
    args = ap.parse_args()
    device = ('cuda' if torch.cuda.is_available() else 'cpu') if args.device == 'auto' else args.device
    print('Device', torch.cuda.get_device_name() if device == 'cuda' else 'CPU')
    for p in PLANS:
        data = json.loads((ROOT / 'data' / (p + '.json')).read_text(encoding='utf-8'))
        if data['rule'] != PREFIX+p:
            raise ValueError('训练数据来源错误')
        model, _ = fit_batch(data, device, make_examples=paired, rule_prefix=PREFIX)
        dump(ROOT / 'net', p, model)
        print(p, model['training']['rows'], round(model['training']['rmse'], 5))


if __name__ == '__main__':
    main()
