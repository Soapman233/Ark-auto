"""One fixed CUDA economy model, batched by the parent via binary pipes."""
import hashlib
import io
import os
from pathlib import Path
import struct
import sys

# Keep imports and the upstream graph capture off the binary response channel.
output = sys.stdout.buffer
sys.stdout = sys.stderr
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1] / '.runtime' / 'alpha'
sys.path.insert(0, str(ROOT / 'training' / 'econ' / 'full' / 'attn'))
os.environ.update(INFER_DTYPE='fp32', INFER_GRAPHS='1', INFER_ENS='', INFER_ENS_MODE='logit')

import numpy as np
import torch
import infer_server as inference
from model import MAP, NCHESS, NCT, NITEM, NTYPE, NY, SECS, TF, TI

BATCH, DYN = 8, 92
CAND = np.dtype([('meta', '<i2', 8), ('dyn', '<f4', DYN)])
MAX_IDS = np.array([NCT, NCHESS, NCHESS, NITEM, NY], dtype=np.int16)
TOKEN_LIMITS = np.ones((NTYPE, TI), dtype=np.int16)
TOKEN_LIMITS[:, 0] = NTYPE
for index, section in MAP.items():
    TOKEN_LIMITS[index] = dict(SECS)[section]


def load():
    if inference.dev.type != 'cuda' or inference.BF16 or (TI, TF) != (12, 32):
        raise RuntimeError('需要 CUDA FP32 与匹配的经济模型输入')
    torch.set_num_threads(1)
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    if sys.argv[1:] == ['desktop_econ']:
        path = ROOT.parent / 'ark-full' / 'ArkHarness' / 'models' / 'alpha-ark' / 'econ-v0.3.0'
        weights_digest = 'ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131'
    elif not sys.argv[1:]:
        path = ROOT / 'econ-v0.3.1'
        weights_digest = 'bb2f8abaf42d01757da0d2415dad76da78fa77188a2cc0dfcc4f9372c853b82d'
    else:
        raise ValueError('经济模型标识无效')
    for file, digest in (
        (path, weights_digest),
        (path.with_name(path.name + '.json'), 'b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6')
    ):
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise RuntimeError('经济模型校验失败')
    net = inference.Net(str(path))
    if net.dyn != DYN or net.m.training or net.m.pool or net.m.team:
        raise RuntimeError('经济模型格式不匹配')
    net.graph(BATCH, 64, 64)
    return net


def read_exact(stream, n):
    data = stream.read(n)
    if len(data) != n:
        raise EOFError('经济推理输入不完整')
    return data


def read_row(stream):
    t, k = struct.unpack('<II', read_exact(stream, 8))
    if not (1 <= t <= 256 and 1 <= k <= 256):
        raise ValueError('经济推理输入长度越界')
    nf = t * TI * 2
    nc = nf + t * TF * 4
    data = read_exact(stream, nc + k * CAND.itemsize)
    ti = np.frombuffer(data, '<i2', t * TI).reshape(t, TI)
    tf = np.frombuffer(data, '<f4', t * TF, nf).reshape(t, TF)
    candidates = np.frombuffer(data, CAND, k, nc)
    meta, dyn = candidates['meta'], candidates['dyn']
    if (ti.min() < 0 or ti[:, 0].max() >= NTYPE or (ti >= TOKEN_LIMITS[ti[:, 0]]).any()
            or meta[:, :5].min() < 0 or (meta[:, :5] >= MAX_IDS).any()
            or meta[:, 5:7].min() < -1 or meta[:, 5:7].max() >= t):
        raise ValueError('经济推理词表或指针越界')
    # attn.mjs rounds both inputs to f16 before the f32 network.
    if not (np.abs(tf).max() < 65520 and np.abs(dyn).max() < 65520):
        raise ValueError('经济推理浮点输入无效')
    return ti, tf, meta, dyn


def bucket(n):
    return 64 if n <= 64 else 128 if n <= 128 else 256


def predict(net, rows):
    t = bucket(max(len(row[0]) for row in rows))
    k = bucket(max(len(row[2]) for row in rows))
    graph, h, device_in, host_in, device_out, host_out = net.graph(BATCH, t, k)
    # Mask unused cells, and keep one token and candidate for each padding
    # row. Do not reuse a longer previous row's pointers or candidate masks.
    host_in.zero_()
    h['cp'].fill(-1)
    h['tmask'][:, 0] = h['cmask'][:, 0] = 1
    for i, (ti, tf, meta, dyn) in enumerate(rows):
        n, m = len(ti), len(meta)
        h['ti'][i, :n] = ti
        h['tf'][i, :n] = tf
        h['tmask'][i, :n] = 1
        h['cmask'][i, :m] = 1
        for j, key in enumerate(('ct', 'cA', 'cB', 'cI', 'cY')):
            h[key][i, :m] = meta[:, j]
        h['cp'][i, :m] = meta[:, 5:7]
        h['cd'][i, :m] = dyn
    device_in.copy_(host_in, non_blocking=True)
    graph.replay()
    host_out.copy_(device_out, non_blocking=True)
    torch.cuda.current_stream().synchronize()
    raw = host_out.numpy()
    logits = raw[BATCH:].reshape(BATCH, k)
    out = np.empty(len(rows) + sum(len(row[2]) for row in rows), dtype='<f4')
    pos = 0
    for i, row in enumerate(rows):
        end = pos + 1 + len(row[2])
        out[pos] = raw[i]
        out[pos + 1:end] = logits[i, :len(row[2])]
        pos = end
    if not np.isfinite(out).all():
        raise RuntimeError('经济推理输出无效')
    return out.tobytes()


def main():
    # Under python -u the raw Windows pipe may read or write only a prefix.
    stream = sys.stdin.buffer
    if isinstance(stream, io.RawIOBase):
        stream = io.BufferedReader(stream)
    replies = io.BufferedWriter(output) if isinstance(output, io.RawIOBase) else output
    net = load()
    replies.write(b'READY\n')
    replies.flush()
    while header := stream.read(4):
        if len(header) != 4:
            raise EOFError('经济推理批次头不完整')
        count, = struct.unpack('<I', header)
        if not 1 <= count <= BATCH:
            raise ValueError('经济推理批次大小越界')
        rows = [read_row(stream) for _ in range(count)]
        replies.write(predict(net, rows))
        replies.flush()


if __name__ == '__main__':
    main()
