"""Replay real Strong frames entirely offline. Run with the full kit's embedded Python."""
import json
import math
import os
from pathlib import Path
from statistics import median
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT/'.runtime/ark-full/ArkHarness'


def benchmark():
    if Path(sys.executable).resolve().parent != KIT/'runtime':
        raise SystemExit('请使用 ark-full 的 runtime/python.exe')
    os.chdir(KIT)
    os.environ['PATH'] = str(KIT/'runtime') + os.pathsep + os.environ['PATH']
    sys.path.insert(0, str(KIT))
    sys.path.insert(0,str(ROOT/'tools'))
    from ladder_performance import Profile
    os.environ.update(Profile().environment())
    import torch
    from harness.config import settings
    from harness.catalog import NEWSIM_CATALOG, NEWSIM_VERSION, load
    from harness.decision import checkpoint_backend
    from harness.sidecar import Sidecar
    torch.set_num_interop_threads(1)
    backend = checkpoint_backend(KIT/'models/strong/distill_run02_abyss_best.pt')
    gd = load(NEWSIM_CATALOG)
    sc = Sidecar(str(settings('paths').newsim_engine), version=NEWSIM_VERSION, **backend.engine_options)
    frames = []
    try:
        backend.bind_engine(sc)
        for file in sorted(Path('logs/live/strong').glob('game*/decisions.jsonl'))[-3:]:
            mode = None
            for line in file.read_text(encoding='utf8').splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                if r.get('decision') != 'prep' or not r.get('strong'):
                    continue
                st = r['state']
                if st['config']['modeId'] != mode:
                    mode = st['config']['modeId']
                    backend.configure(gd.for_mode(mode))
                frame = backend.frame(st, 'prep', sc)
                frames.append((frame, r['ctx']['actions'], r['strong']['action']))
    finally:
        sc.close()
    if not frames:
        raise SystemExit('没有可复放的 Strong 整备记录')
    result = {}
    reference = None
    for threads in [4, 2, 1]:
        torch.set_num_threads(threads)
        predict = backend.policy.predict
        for frame, steps, _ in frames[:6]:
            predict(frame, steps)
        costs, actions = [], []
        start_cpu = time.process_time()
        for frame, steps, _ in frames:
            start = time.perf_counter_ns()
            actions.append(predict(frame, steps)['action'])
            costs.append((time.perf_counter_ns()-start) / 1e6)
        cpu = time.process_time()-start_cpu
        if reference is None:
            reference = actions
        result[str(threads)] = {
            'count':len(frames), 'medianMs':round(median(costs), 2),
            'p95Ms':round(sorted(costs)[math.ceil(len(costs)*.95)-1], 2),
            'cpuMsPerDecision':round(cpu * 1000 / len(costs), 2),
            'differentFromFour':sum(a != b for a,b in zip(actions, reference)),
            'differentFromLog':sum(a != b[-1] for a,b in zip(actions, frames))
        }
        print(threads, result[str(threads)], flush=True)
    folder = ROOT/'runs/ladder'
    folder.mkdir(parents=True, exist_ok=True)
    (folder/'threads.json').write_text(json.dumps(result, indent=2)+'\n', encoding='utf8')


if __name__ == '__main__':
    benchmark()
