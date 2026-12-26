"""Fit an alternative-minus-baseline return from paired Stronghold runs."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

import torch
from torch import nn


SEED = 20261220
HIDDEN = 4
STEPS = 150
LR = 0.025
L2 = 0.025
DT = torch.float64
GOAL = dict(total=1000, kinds=5, floor=50)
# A lost hidden core costs more than all layer and diversity bonuses combined.
WEIGHTS = dict(main=5.0, hidden=3.0, joint=1.0, thousand=0.3, layers=0.4, kinds=0.4)
CAPS = dict(layers=2000, kinds=8)
PEAK_GOAL = dict(cap=999, highAbove=500, lowBelow=200)
PEAK_WEIGHTS = dict(main=10.0, hidden=5.0, capped=2.5, high=1.0, peak=1.2, total=0.25)
PEAK_CAPS = dict(capped=2, high=3, peak=PEAK_GOAL['cap'], total=3000)
COURT_WEIGHTS = dict(courtRounds=0.2, courtHigh=1.0, courtCapped=2.5)


def validate_goal(goal):
    if (not isinstance(goal, dict) or any(type(v) is not int for v in goal.values())
            or goal not in (GOAL, PEAK_GOAL)):
        raise ValueError('不支持的盟约训练目标')
    return goal


def _peak_reward(game):
    peak, high, capped = (game.get(k) for k in ('peak', 'high', 'capped'))
    cap, threshold = PEAK_GOAL['cap'], PEAK_GOAL['highAbove']
    if ('kinds' in game or any(type(v) is not int for v in (peak, high, capped))
            or not 0 <= peak <= cap or not 0 <= capped <= high
            or (peak > threshold) != (high > 0) or (peak == cap) != (capped > 0)):
        raise ValueError('最高层、高层种数或满层种数不合法')
    # Count the peak once, then the minimum layers implied by all other high bonds.
    other_capped = max(0, capped - 1)
    other_high = max(0, high - 1) - other_capped
    minimum = peak + other_capped * cap + other_high * (threshold + 1)
    total = game['total']
    if total < minimum or (peak == 0 and total != 0):
        raise ValueError('总层数与终局生效盟约不一致')
    if not game['win']:
        return 0.0
    return (PEAK_WEIGHTS['main'] + PEAK_WEIGHTS['hidden'] * game['hiddenCleared']
            + PEAK_WEIGHTS['capped'] * min(capped, PEAK_CAPS['capped'])
            + PEAK_WEIGHTS['high'] * min(high, PEAK_CAPS['high'])
            + PEAK_WEIGHTS['peak'] * (peak / PEAK_CAPS['peak']) ** 2
            + PEAK_WEIGHTS['total'] * min(total / PEAK_CAPS['total'], 1))


def reward(game, goal=GOAL):
    validate_goal(goal)
    win, hidden, total = (game.get(k) for k in ('win', 'hiddenCleared', 'total'))
    if (type(win) is not bool or type(hidden) is not bool or (hidden and not win)
            or type(total) is not int or total < 0):
        raise ValueError('通关状态或总层数不合法')
    if goal == PEAK_GOAL:
        return _peak_reward(game)
    kinds = game.get('kinds')
    if (any(k in game for k in ('peak', 'high', 'capped')) or type(kinds) is not int
            or kinds < 0 or total < GOAL['floor'] * kinds):
        raise ValueError('对局结果或有效盟约数不合法')
    if not win:
        return 0.0
    thousand = total >= GOAL['total']
    return (WEIGHTS['main'] + WEIGHTS['hidden'] * hidden
            + WEIGHTS['joint'] * (thousand and kinds >= GOAL['kinds'])
            + WEIGHTS['thousand'] * thousand
            + WEIGHTS['layers'] * min(total / CAPS['layers'], 1)
            + WEIGHTS['kinds'] * min(kinds / CAPS['kinds'], 1))


def training_examples(data):
    features, rows = data['features'], data['rows']
    goal = validate_goal(data.get('goal', GOAL))
    weights, caps = (PEAK_WEIGHTS, PEAK_CAPS) if goal == PEAK_GOAL else (WEIGHTS, CAPS)
    if (not isinstance(features, list) or not features
            or any(not isinstance(s, str) or not s.strip() for s in features)
            or len(set(features)) != len(features)):
        raise ValueError('特征名必须非空且不重复')
    if not isinstance(rows, list) or not rows:
        raise ValueError('没有可训练的成对样本')
    use_court = goal == PEAK_GOAL and str(data.get('rule')).startswith(
        ('court-999-rush-v2-', 'silver-conditional-v3-', 'silver-review-v1-', 'silver-check-v1-', 'silver-six-v1-'))
    if use_court:
        weights = {**weights, **COURT_WEIGHTS}
        caps = {**caps, 'courtRounds': 3}

    def value(game):
        score = reward(game, goal)
        if not use_court:
            return score
        rounds, peak = game.get('courtRounds'), game.get('courtPeak')
        if (type(rounds) is not int or not 0 <= rounds <= 15 or type(peak) is not int
                or not 0 <= peak <= game['peak'] or (rounds == 0 and peak != 0)):
            raise ValueError('四合院有效回合或受益盟约层数无效')
        if not game['win']:
            return 0.0
        return (score + weights['courtRounds'] * min(rounds, caps['courtRounds'])
                + weights['courtHigh'] * (peak > goal['highAbove'])
                + weights['courtCapped'] * (peak == goal['cap']))

    deltas = []
    for row in rows:
        x = row['x']
        if (type(row['seed']) is not int or not isinstance(x, list) or len(x) != len(features)
                or any(type(v) not in (int, float) or not math.isfinite(v) for v in x)):
            raise ValueError('种子或训练特征无效')
        deltas.append(value(row['alternative']) - value(row['baseline']))

    return features, rows, goal, weights, caps, deltas


def fit(data):
    features, rows, goal, weights, caps, deltas = training_examples(data)
    torch.set_num_threads(1)
    torch.manual_seed(SEED)
    # Several decision points from one seed have the same combined weight
    # as one decision point from any other seed.
    counts = Counter(r['seed'] for r in rows)
    source_seeds = data.get('seeds', sorted(counts))
    if (not isinstance(source_seeds, list) or any(type(s) is not int for s in source_seeds)
            or len(set(source_seeds)) != len(source_seeds) or not counts.keys() <= set(source_seeds)):
        raise ValueError('训练样本种子与来源开局不匹配')
    weight = torch.tensor([1 / counts[r['seed']] for r in rows], dtype=DT) / len(counts)
    x = torch.tensor([r['x'] for r in rows], dtype=DT)
    y = torch.tensor(deltas, dtype=DT)
    mean = weight @ x
    std = (weight @ (x - mean).square()).sqrt()
    constant = x.amin(0) == x.amax(0)
    scale = std.masked_fill(constant, 1)
    z = (x - mean) / scale
    y_mean = weight @ y
    first = nn.Linear(len(features), HIDDEN, dtype=DT)
    last = nn.Linear(HIDDEN, 1, dtype=DT)
    model = nn.Sequential(first, nn.Tanh(), last)
    with torch.no_grad():
        first.weight[:, constant] = 0
        first.bias.zero_()
        last.weight.zero_()
        last.bias.fill_(y_mean.item())
    # A constant target (especially all ties) must not yield a spurious
    # positive recommendation from a randomly initialised network.
    steps = 0 if y.min() == y.max() or constant.all() else STEPS
    opt = torch.optim.Adam(model.parameters(), lr=LR)
    for _ in range(steps):
        opt.zero_grad()
        errors = model(z).squeeze(1) - y
        penalty = first.weight.square().sum() + last.weight.square().sum()
        loss = weight @ errors.square() + L2 * penalty
        loss.backward()
        opt.step()

    with torch.no_grad():
        first.weight[:, constant] = 0
        pred = model(z).squeeze(1)
        rmse = (weight @ (pred - y).square()).sqrt()
    checks = sorted({0, len(rows) // 2, len(rows) - 1, pred.argmin().item(), pred.argmax().item()})
    return {
        'format': 'bond-ranker-v1', 'features': features,
        'mean': mean.tolist(), 'scale': scale.tolist(),
        'w1': first.weight.tolist(), 'b1': first.bias.tolist(),
        'w2': last.weight[0].tolist(), 'b2': last.bias.item(),
        'checks': [{'x': x[i].tolist(), 'score': pred[i].item()} for i in checks],
        'training': {
            'rows': len(rows), 'seeds': sorted(counts), 'goal': goal,
            'rule': data.get('rule'), 'sourceSeeds': sorted(source_seeds),
            'weights': weights, 'caps': caps, 'seed': SEED, 'steps': steps,
            'learningRate': LR, 'l2': L2, 'loss': 'seed-weighted MSE + L2',
            'meanDelta': y_mean.item(), 'rmse': rmse.item(),
            'constantRmse': (weight @ (y - y_mean).square()).sqrt().item(),
            'torch': str(torch.__version__), 'device': 'cpu',
        },
    }


def combine(batches):
    """Combine disjoint batches, including openings that produced no example."""
    goal = validate_goal(batches[0].get('goal', GOAL))
    if len(batches) == 1:
        return batches[0]
    first = batches[0]
    if not first.get('rule'):
        raise ValueError('合并训练数据需要明确的决策规则')
    result = dict(rule=first['rule'], features=first['features'], seeds=[], rows=[])
    if 'goal' in first:
        result['goal'] = goal
    seen = set()
    for batch in batches:
        if validate_goal(batch.get('goal', GOAL)) != goal:
            raise ValueError('训练批次的目标不一致')
        if batch['rule'] != first['rule'] or batch['features'] != first['features']:
            raise ValueError('训练批次的基线、规则或特征不一致')
        if seen.intersection(batch['seeds']):
            raise ValueError('训练批次开局重复')
        seeds = set(batch['seeds'])
        if not all(r['seed'] in seeds for r in batch['rows']):
            raise ValueError('样本不在所属批次内')
        seen.update(seeds)
        result['seeds'].extend(batch['seeds'])
        result['rows'].extend(batch['rows'])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--extra', type=Path, action='append', default=[])
    args = parser.parse_args()
    paths = [args.input, *args.extra]
    if any(path.resolve() == args.output.resolve() for path in paths):
        parser.error('输入与输出路径必须不同')
    model = fit(combine([json.loads(path.read_text(encoding='utf-8-sig')) for path in paths]))
    payload = json.dumps(model, ensure_ascii=False, allow_nan=False, indent=2)
    args.output.write_text(payload, encoding='utf-8')
    print(json.dumps({k: len(v) if isinstance(v, list) else v
                      for k, v in model['training'].items()}, ensure_ascii=False))


if __name__ == '__main__':
    main()
