"""Predict the change from the same opening, before a late lineup choice."""
import argparse
import json
from pathlib import Path
import torch
from train_bond_ranker import training_examples, PEAK_GOAL
from train_silver_six import dump, fit_batch

ROOT = Path(__file__).resolve().parents[1] / 'runs/bond-training/court-07'
PREFIX = 'silver-seven-v1-'
PLANS = ('court-anchor', 'court-guard', 'court-relay', 'variety-guard', 'variety-push')


def paired(data):
    features, rows, goal, weights, caps, deltas = training_examples(data)
    court = data['rule'].startswith(PREFIX + 'court-')
    if goal != PEAK_GOAL or data['rule'] not in [PREFIX + k for k in PLANS]:
        raise ValueError('不支持的第七轮目标')
    weights = {**weights, 'target': 0.6, 'targetHigh': 0.7, 'multi': 0.5, 'doubleHigh': 1.0}
    caps = {**caps, 'target': 999}
    if court:
        weights.update(streak=0.22, rear=0.6, courtCap=2.0)
        caps.update(streak=6, rear=240)

    def extra(o):
        t, s, rear = o['target'], o['streak'], o['rear']
        if (any(type(v) is not int for v in [t, s, rear]) or
                not 0 <= t <= o['peak'] or not 0 <= s <= 15 or rear < 0 or
                (s > 0) != (rear > 0)):
            raise ValueError('目标层数或身后实加不一致')
        if not o['hiddenCleared']:
            return 0.
        score = (weights['target'] * t / caps['target'] + weights['targetHigh'] * (t > 500)
                 + weights['multi'] * (o['high'] >= 2) + weights['doubleHigh'] * (o['high'] > 0))
        if court:
            score += (weights['streak'] * min(s, caps['streak'])
                      + weights['rear'] * min(rear / caps['rear'], 1)
                      + weights['courtCap'] * (s > 0 and t == 999))
        return score

    for i, row in enumerate(rows):
        deltas[i] += extra(row['alternative']) - extra(row['baseline'])
    return features, rows, goal, weights, caps, deltas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--device', choices=['cuda', 'cpu', 'auto'], default='auto')
    args = ap.parse_args()
    dev = ('cuda' if torch.cuda.is_available() else 'cpu') if args.device == 'auto' else args.device
    print('Device', torch.cuda.get_device_name() if dev == 'cuda' else 'CPU')
    for k in PLANS:
        data = json.loads((ROOT / ('data/' + k + '.json')).read_text(encoding='utf-8'))
        if data['rule'] != PREFIX + k:
            raise ValueError('训练文件与模型不符')
        model, _ = fit_batch(data, dev, make_examples=paired, rule_prefix=PREFIX)
        dump(ROOT / 'net', k, model)
        print(k, model['training']['rows'], model['training']['rmse'])


if __name__ == '__main__':
    main()
