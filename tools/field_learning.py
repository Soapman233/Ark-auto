"""Train a compact local scene classifier from reviewed frames. It cannot issue inputs."""
from collections import defaultdict
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys
from uuid import uuid4

import cv2 as cv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'field'
MODEL = ROOT / '.runtime/field-scenes.npz'
CLASSES = {'terminal','lobby','difficulty','briefing','strategy','squad','shop','battle','bounty','result'}


def unit(v):
    return v / max(float(np.linalg.norm(v)), 1e-6)


def features(im):
    # Suppress the player panel in all scenes; measure layout, edge density and color.
    img = cv.resize(im, (320, 180), interpolation=cv.INTER_AREA)
    img[80:119, :110] = 0
    gray = cv.cvtColor(img, cv.COLOR_BGR2GRAY)
    edges = cv.Canny(gray, 60, 150)
    def pool(layer):
        pixels = cv.resize(layer, (32,18), interpolation=cv.INTER_AREA).astype('float32').ravel()
        return unit(pixels - pixels.mean())
    return unit(np.concatenate((pool(img),pool(edges))))


def read_rows(file):
    for line in file.read_text(encoding='utf-8-sig').splitlines():
        if line.strip():
            yield json.loads(line)


def fit(samples, path=MODEL):
    # Each labeled match has equal weight per class, regardless of sampling frequency.
    groups = defaultdict(list)
    ids = []
    for uid, tag, match, image in samples:
        if tag not in CLASSES:
            continue
        ids.append(uid)
        groups[tag, match].append(features(image))
    classes = defaultdict(list)
    for (tag, _), group in groups.items():
        classes[tag].append(unit(np.mean(group, axis=0)))
    if len(classes) < 2:
        raise ValueError('至少需要两种已复核的场景')
    tags = sorted(classes)
    means = np.stack([unit(np.mean(classes[tag], axis=0)) for tag in tags])
    out = path.with_name(uuid4().hex+'.npz')
    np.savez_compressed(out, tags=tags, means=means, ids=ids)
    os.replace(out, path)
    return {'count':len(ids), 'classes':tags, 'classGroups':len(groups)}


def predict(im, path=MODEL):
    with np.load(path, allow_pickle=False) as model:
        scores = model['means'] @ features(im)
        top, other = np.argsort(-scores)[:2]
        tag = str(model['tags'][top])
        if scores[top] < .72 or scores[top] - scores[other] < .08 or tag not in CLASSES:
            tag = 'unknown'
        return {'scene':tag, 'similarity':round(float(scores[top]),3), 'samples':len(model['ids'])}


def load_image(row):
    if not re.fullmatch('[a-f0-9]{32}',row['id']) or row['file'] != row['id']+'.png':
        raise ValueError('截图编号错误')
    path = DATA/row['file']
    if path.resolve() != path:
        raise ValueError('不支持链接')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != row['sha256']:
        raise ValueError('文件校验失败')
    return cv.imdecode(np.frombuffer(data,np.uint8),cv.IMREAD_COLOR)


def main():
    subprocess.run(['node', ROOT/'tools/field-report.mjs', DATA], check=True, stdout=subprocess.DEVNULL)
    frames = {row['id']:row for row in read_rows(DATA/'frames.jsonl')}
    labels = list(read_rows(DATA/'labels.jsonl'))
    if len(sys.argv) == 1:
        def sample(row):
            key = row['id']
            return key, row['scene'], row.get('matchId','unassigned'), load_image(frames[key])
        print(json.dumps(fit(map(sample, labels)), ensure_ascii=False))
    elif len(sys.argv) == 2 and sys.argv[1]=='--check':
        with np.load(MODEL, allow_pickle=False) as model:
            known = set(model['ids'])
        checks = [dict(id=uid, **predict(load_image(row))) for uid,row in frames.items() if uid not in known]
        print(json.dumps({'untrained':checks}, ensure_ascii=False))
    else:
        raise ValueError('只支持 --check 或无参数训练')


if __name__=='__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        sys.exit(str(e))
