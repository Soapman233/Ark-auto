"""Local web-engine training. No emulator, controller or game client dependencies."""
import json
import sys

import torch

from train_eleven import ARMS, PREFIX, paired
from train_silver_six import fit_batch


def run(request):
    device = request['device']
    if device == 'auto':
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
    if device not in ('cuda', 'cpu') or (device == 'cuda' and not torch.cuda.is_available()):
        raise ValueError('所选训练设备不可用')
    models = {}
    for arm, data in request.get('datasets', {}).items():
        if arm not in ARMS or data['rule'] != PREFIX + arm:
            raise ValueError('未知训练分支')
        model, _ = fit_batch(data, device, make_examples=paired, rule_prefix=PREFIX)
        models[arm] = model
    return dict(device=device, hardware=torch.cuda.get_device_name() if device == 'cuda' else 'CPU', nets=models)


if __name__ == '__main__':
    json.dump(run(json.load(sys.stdin)), sys.stdout, allow_nan=False, ensure_ascii=False)