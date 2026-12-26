"""MuMu instance 0 only. Web capture has no input or general shell interface."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import uuid4
import cv2 as cv
import numpy as np

from field_vision import MAA, Vision, normalized
from field_learning import MODEL, predict

ROOT = Path(__file__).resolve().parents[1]
FIELD = ROOT / 'field'
ADB = MAA / 'adb/platform-tools/adb.exe'
MANAGER = Path(os.environ.get('ARK_MUMU_MANAGER', r'C:\MuMu\nx_main\MuMuManager.exe'))
SERIAL = '127.0.0.1:16384'
PACKAGE = 'com.hypergryph.arknights'


def run(*args):
    task = subprocess.run(args, capture_output=True, timeout=9, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if task.returncode:
        raise RuntimeError('本地设备命令失败，请确认 MuMu 0 号设备正在运行且已开启 ADB')
    return task.stdout


def adb(*args):
    return run(ADB, '-s', SERIAL, *args)


def connect():
    info = json.loads(run(MANAGER, 'info', '-v', '0').decode('utf-8-sig', errors='replace'))
    if (str(info.get('index')) != '0' or not info.get('is_android_started') or
            f"{info.get('adb_host_ip')}:{info.get('adb_port')}" != SERIAL):
        raise RuntimeError('MuMu 0 号设备或端口不匹配，停止采集')
    if not re.search(rb'^127\.0\.0\.1:16384\s+device\b', run(ADB, 'devices'), re.M):
        run(ADB, 'connect', SERIAL)
    if adb('get-state').strip() != b'device':
        raise RuntimeError('MuMu ADB 未就绪')


def foreground():
    top = adb('shell', 'dumpsys', 'activity', 'activities').decode('utf-8', errors='ignore')
    active = [line for line in top.splitlines() if 'topResumedActivity=' in line]
    if len(active) != 1 or ' '+PACKAGE+'/' not in active[0]:
        raise RuntimeError('官服明日方舟不在前台，已停止')


def capture():
    foreground()
    data = adb('exec-out', 'screencap', '-p')
    foreground()
    return data


def now(timestamp=None):
    return datetime.fromtimestamp(timestamp if timestamp is not None else time.time(), timezone.utc).isoformat(timespec='milliseconds')


def record(vision, data, when=None):
    im, w, h = normalized(data)
    scene, obs = vision.observe(im)
    if scene == 'unknown':
        raise RuntimeError('未确认卫戍协议页面，未保存截图或点击。请检查是否有弹窗、加载或界面变化')
    if MODEL.is_file():
        obs['visualCheck'] = predict(im)
    return {'scene':scene, 'observation':obs, 'width':w, 'height':h,
            'sha256':hashlib.sha256(data).hexdigest(), 'capturedAt':when or now()}


def directory():
    FIELD.mkdir(exist_ok=True)
    if FIELD.resolve() != FIELD:
        raise RuntimeError('采集目录必须位于项目内')
    for name in ('frames.jsonl', 'actions.jsonl', 'step.lock'):
        if (FIELD/name).resolve() != FIELD/name:
            raise RuntimeError('采集路径无效')


def append(name, row):
    with (FIELD/name).open('a', encoding='utf-8') as output:
        output.write(json.dumps(row, ensure_ascii=False)+'\n')


def save(row, data):
    directory()
    if row['scene'] in ('strategy', 'squad'):
        # Omit the local player's name, tag and portrait. Keep the strategy grid.
        image = cv.imdecode(np.frombuffer(data, np.uint8), cv.IMREAD_COLOR)
        right = 318 if row['observation'].get('candidate') else 426
        image[round(row['height']*328/720):round(row['height']*467/720), :round(row['width']*right/1280)] = 0
        data = cv.imencode('.png', image)[1].tobytes()
        row = dict(row, sha256=hashlib.sha256(data).hexdigest())
    index = FIELD/'frames.jsonl'
    if index.exists():
        for line in reversed(index.read_text(encoding='utf-8').splitlines()):
            old = json.loads(line)
            if old['sha256'] == row['sha256']:
                return old
    uid = uuid4().hex
    row = dict(row, id=uid, file=uid+'.png')
    with (FIELD/row['file']).open('xb') as output:
        output.write(data)
    append('frames.jsonl', row)
    return row


# No retries on input. The web API never exposes these CLI actions.
STEPS = {
    'enter': ('terminal', (1068, 243), 'lobby'),
    'solo': ('lobby', (1120, 650), 'difficulty'),
    'start15': ('difficulty', (1146, 656), 'briefing'),
    'confirm-reprise': ('strategy', (1105, 660), 'squad'),
}


def check_step(action, row):
    expected, _, _ = STEPS[action]
    if row['scene'] != expected:
        raise RuntimeError('当前场景与动作不符，未点击')
    obs = row['observation']
    if action == 'solo' and '个人模拟已选中' not in obs.get('hints', []):
        raise RuntimeError('未确认个人模拟，未点击')
    if action == 'start15' and obs.get('level') != 15:
        raise RuntimeError('未确认规程 15，未点击')
    if action == 'confirm-reprise' and not (
        obs.get('level') == 15 and obs.get('candidate') == '复奏' and obs.get('repriseButton')
        and 6 <= obs.get('seconds', 0) <= 70
    ):
        raise RuntimeError('复奏、规程 15、确认按钮或倒计时不符合要求，未点击')


def step(vision, action):
    directory()
    lock = FIELD/'step.lock'
    with lock.open('x', encoding='utf-8') as output:
        output.write(str(os.getpid()))
    try:
        _, (x, y), expected = STEPS[action]
        for i in range(2):
            captured = time.monotonic()
            data = capture()
            row = record(vision, data)
            check_step(action, row)
            if i == 0:
                first = row
                time.sleep(.28)
            elif (any(row[k] != first[k] for k in ('width','height','scene'))
                  or row['observation'].get('level') != first['observation'].get('level')):
                raise RuntimeError('页面变化，未点击')
        before = save(row, data)
        event = {'action': action, 'before': before['id'], 'at': now(), 'expected': expected, 'after': None}
        foreground()
        if action == 'confirm-reprise' and time.monotonic()-captured > 2:
            raise RuntimeError('画面已过期，未确认策略')
        try:
            adb('shell', 'input', 'tap', str(round(x*row['width']/1280)), str(round(y*row['height']/720)))
            for _ in range(6):
                time.sleep(1.05)
                data = capture()
                try:
                    after = record(vision, data)
                except RuntimeError:
                    continue
                if after['scene'] == expected:
                    event['after'] = save(after, data)['id']
                    return event
                if after['scene'] != row['scene']:
                    break
            raise RuntimeError('已点击一次，但后续画面未确认。请核对当前进度，不要重复操作')
        finally:
            append('actions.jsonl', event)
    finally:
        lock.unlink()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['capture','inspect','import','step'])
    parser.add_argument('value', nargs='?')
    opts = parser.parse_args()
    vision = Vision()
    if opts.command in ('inspect', 'import'):
        image = Path(opts.value)
        data = image.read_bytes()
        row = record(vision, data, now(image.stat().st_mtime))
        result = save(row, data) if opts.command == 'import' else row
    else:
        connect()
        if opts.command == 'step':
            if opts.value not in STEPS:
                parser.error('请选择单步操作 '+', '.join(STEPS))
            result = step(vision, opts.value)
        else:
            data = capture()
            result = save(record(vision, data), data)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except FileExistsError:
        sys.exit('已有单步操作正在执行，未继续')
    except FileNotFoundError:
        sys.exit('请检查 MAA、MuMuManager、OCR 模型与本地文件路径')
    except (RuntimeError, ValueError) as e:
        sys.exit(str(e))
    except subprocess.TimeoutExpired:
        sys.exit('设备命令超时，未重试。请核对当前游戏画面')
