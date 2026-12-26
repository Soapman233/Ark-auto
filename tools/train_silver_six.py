"""Train independent, reweighted two-layer nets in one tensor batch.

Each member sees the same legal decisions, with exponential weights per
opening. Export their exact mean as a single existing JS ranker.
"""
import argparse
import json
import math
import statistics
import time
from pathlib import Path
import torch
from train_bond_ranker import training_examples, PEAK_GOAL, SEED, LR, L2, STEPS, DT

ROOT = Path(__file__).resolve().parents[1] / 'runs/bond-training/court-06'
STAGES = ['collect', 'build', 'support']
MEMBERS, HIDDEN = 32, 6


def fit_batch(data, device, *, graph=True, members=MEMBERS, steps=STEPS,
              make_examples=training_examples, rule_prefix='silver-six-v1-'):
    features, rows, goal, weights, caps, deltas = make_examples(data)
    seeds, source = [r['seed'] for r in rows], data.get('seeds')
    if any(type(n) is not int or n < 1 for n in (steps, members)):
        raise ValueError('步数和集成规模必须是正整数')
    if (goal != PEAK_GOAL or not data['rule'].startswith(rule_prefix) or
            not isinstance(source, list) or any(type(s) is not int for s in source) or
            len(set(seeds)) != len(seeds) or len(source) != len(set(source)) or
            not set(seeds).issubset(source)):
        raise ValueError('样本来源或训练目标不一致')
    if device not in ('cuda', 'cpu') or (device == 'cuda' and not torch.cuda.is_available()):
        raise ValueError('所选设备不可用')
    torch.set_num_threads(1)
    gen = torch.Generator().manual_seed(SEED)
    x = torch.tensor([r['x'] for r in rows], dtype=DT)
    mean, std = x.mean(dim=0), x.std(dim=0, correction=0)
    constant = x.amax(0) == x.amin(0)
    std[constant] = 1.
    z = (x - mean) / std
    z[:, constant] = 0.
    y = torch.tensor(deltas, dtype=DT)
    scale = torch.empty((members, len(x)), dtype=DT).exponential_(generator=gen)
    scale /= scale.sum(dim=1, keepdim=True)
    d = len(features)
    w = torch.empty((members, d, HIDDEN), dtype=DT).uniform_(-1/math.sqrt(d), 1/math.sqrt(d), generator=gen)
    w[:, constant] = 0.
    b = torch.zeros((members, 1, HIDDEN), dtype=DT)
    v = torch.zeros((members, HIDDEN, 1), dtype=DT)
    a = (scale @ y).unsqueeze(1)
    params = [t.to(device).detach().requires_grad_() for t in (w,b,v,a)]
    w,b,v,a = params
    inputs = z.to(device).unsqueeze(0).expand(members,-1,-1)
    target, coeff = y.to(device), scale.to(device)
    capture = device == 'cuda' and graph and steps > 4
    opt = torch.optim.Adam(params, lr=LR, fused=True, capturable=capture)

    def forward():
        return torch.bmm(torch.tanh(torch.bmm(inputs,w)+b),v).squeeze(2)+a

    def step():
        opt.zero_grad(set_to_none=True)
        loss = ((forward()-target).square()*coeff).sum() + L2*(w.square().sum()+v.square().sum())
        loss.backward()
        opt.step()

    if capture:
        # Replay the exact number of optimizer steps, including warm-up.
        stream = torch.cuda.Stream()
        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
            for _ in range(3):
                step()
        torch.cuda.current_stream().wait_stream(stream)
        graph_obj = torch.cuda.CUDAGraph()
        with torch.cuda.graph(graph_obj, stream=stream):
            step()
        for _ in range(steps-3):
            graph_obj.replay()
    else:
        for _ in range(steps):
            step()
    with torch.no_grad():
        pred = forward().mean(0).cpu()
        w1 = w.transpose(1,2).reshape(-1,d).cpu()
        w2 = v.reshape(-1).cpu()/members
        b1 = b.reshape(-1).cpu()
        b2 = a.mean().item()
        exported = torch.tanh(z @ w1.T+b1) @ w2+b2
        if not torch.isfinite(pred).all() or not torch.allclose(exported,pred,atol=1e-9,rtol=1e-9):
            raise ValueError('导出模型与训练预测不一致')
        rmse = (pred-y).square().mean().sqrt().item()
        idx = sorted({0,len(rows)//2,len(rows)-1,int(pred.argmin()),int(pred.argmax())})
    model = {'format':'bond-ranker-v1','features':features,'mean':mean.tolist(),'scale':std.tolist(),
             'w1':w1.tolist(),'w2':w2.tolist(),'b1':b1.tolist(),'b2':b2,
             'checks':[{'x':x[i].tolist(),'score':pred[i].item()} for i in idx],
             'training':dict(rule=data['rule'],goal=goal,seeds=sorted(seeds),sourceSeeds=sorted(source),
                rows=len(seeds),weights=weights,caps=caps,steps=steps,seed=SEED,learningRate=LR,l2=L2,
                members=members,hidden=HIDDEN,device=device,torch=str(torch.__version__),graph=capture,
                dtype='float64',loss='Exponential per-opening weights, MSE + L2',rmse=rmse)}
    return model,pred


def dump(root, name, value):
    root.mkdir(parents=True, exist_ok=True)
    path = root / (name + '.json')
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    tmp.replace(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--device',choices=['cpu','cuda','auto'],default='auto')
    ap.add_argument('--benchmark',action='store_true')
    ap.add_argument('--eager',action='store_true')
    ap.add_argument('--output-dir',type=Path,default=ROOT,help='导出目录，输入仍取自第六轮历史数据')
    args = ap.parse_args()
    device = ('cuda' if torch.cuda.is_available() else 'cpu') if args.device == 'auto' else args.device
    if (device == 'cuda' or args.benchmark) and not torch.cuda.is_available():
        ap.error('需要可用的 CUDA 环境，未执行训练')
    data = [json.loads((ROOT/(s+'-data.json')).read_text(encoding='utf-8')) for s in STAGES]
    devices = ['cpu','cuda'] if args.benchmark else [device]
    trials = 11 if args.benchmark else 1
    bench = dict(steps=STEPS, members=MEMBERS, cpuThreads=1, graph='cuda' in devices and not args.eager,
                 rows=[len(d['rows']) for d in data], torch=str(torch.__version__),
                 trials=trials, warmup=args.benchmark, selected=device)
    print('Training on', device, torch.cuda.get_device_name() if device == 'cuda' else '1 thread')
    if 'cuda' in devices:
        bench['gpu'] = torch.cuda.get_device_name()
    predictions, times = {}, {dev: [] for dev in devices}
    if args.benchmark:
        for dev in devices:
            for d in data:
                fit_batch(d, dev, graph=not args.eager)
        torch.cuda.synchronize()
    if 'cuda' in devices:
        torch.cuda.reset_peak_memory_stats()

    # Interleave the devices so a burst of background load is less likely to
    # affect only one of them. Measure equal work, excluding JSON I/O.
    for i in range(trials):
        for dev in devices if i % 2 == 0 else devices[::-1]:
            start = time.perf_counter()
            results = [fit_batch(d, dev, graph=not args.eager) for d in data]
            if dev == 'cuda':
                torch.cuda.synchronize()
            times[dev].append(time.perf_counter()-start)
            if i == trials-1:
                predictions[dev] = torch.cat([p for _,p in results])
                if dev == device:
                    export = results
    for dev, values in times.items():
        bench[dev] = dict(seconds=values, median=statistics.median(values))
    if 'cuda' in devices:
        bench['peak_allocated_bytes'] = torch.cuda.max_memory_allocated()
    for s, (model, _) in zip(STAGES, export):
        dump(args.output_dir, s+'-net', model)
    if args.benchmark:
        bench['maxAbsDelta'] = (predictions['cpu']-predictions['cuda']).abs().max().item()
        bench['differentDecisions'] = {str(t): int(((predictions['cpu'] > t) !=
            (predictions['cuda'] > t)).sum()) for t in (0, 0.3, 0.7)}
        bench['speedup'] = bench['cpu']['median']/bench['cuda']['median']
        dump(args.output_dir, 'benchmark', bench)
    print(json.dumps(bench,ensure_ascii=False))


if __name__ == '__main__':
    main()
