"""Fit paired R8-R13 changes on the GPU. Never load the evaluation openings."""
import argparse
import json
from pathlib import Path
import torch
from train_seven import paired as previous_reward, PREFIX as SEVEN
from train_silver_six import dump, fit_batch

ROOT = Path(__file__).resolve().parents[1] / 'runs/bond-training/court-08'
PREFIX = 'silver-eight-v1-'
PLANS = ('merge', 'invest', 'guard', 'exit', 'feed', 'pair')


def paired(data):
    plan = data['rule'].removeprefix(PREFIX)
    if plan not in PLANS or data['rule'] != PREFIX + plan:
        raise ValueError('未知的第八轮策略')
    court = plan not in ('feed', 'pair')
    source = dict(data, rule=SEVEN + ('court-guard' if court else 'variety-guard'))
    features, rows, goal, weights, caps, deltas = previous_reward(source)
    # Give credit to real stage progression and a second high without
    # replacing the prior main/hidden and capped-bond objectives.
    weights.update(earlyElite=0.5 if court else 0., second=0.7, secondHigh=1.0,
                   rare=0.7 if not court else 0., rareMid=0.18 if not court else 0.)
    caps.update(second=501, rare=501)

    def bonus(o):
        second, rare = o['second'], o['rare']
        if (type(o['elite']) is not bool or any(type(n) is not int or not 0 <= n <= o['peak']
                for n in (second, rare)) or (o['high'] >= 2) != (second > 500)):
            raise ValueError('次高、稀有或精锐记录不一致')
        if not o['hiddenCleared']:
            return 0.
        return (weights['earlyElite'] * o['elite'] + weights['second'] * min(1., second / caps['second']) ** 2
                + weights['secondHigh'] * (second > 500) + weights['rare'] * min(1., rare / caps['rare'])
                + weights['rareMid'] * (rare >= 200))

    for i, row in enumerate(rows):
        deltas[i] += bonus(row['alternative']) - bonus(row['baseline'])
    return features, rows, goal, weights, caps, deltas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--device', choices=['cuda', 'cpu', 'auto'], default='auto')
    args = ap.parse_args()
    dev = ('cuda' if torch.cuda.is_available() else 'cpu') if args.device == 'auto' else args.device
    print('Device', torch.cuda.get_device_name() if dev == 'cuda' else 'CPU')
    for plan in PLANS:
        data = json.loads((ROOT / 'data' / (plan + '.json')).read_text(encoding='utf-8'))
        if data['rule'] != PREFIX + plan:
            raise ValueError('方案名称与数据不符')
        net, _ = fit_batch(data, dev, make_examples=paired, rule_prefix=PREFIX)
        dump(ROOT / 'net', plan, net)
        print(plan, net['training']['rows'], round(net['training']['rmse'], 5))


if __name__ == '__main__':
    main()
