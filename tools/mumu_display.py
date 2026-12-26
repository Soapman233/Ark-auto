"""Inspect or configure MuMu 0 at rest. Never closes an emulator or opens a game."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BACKUP = ROOT/'.runtime/ladder/mumu-display.json'
MANAGER = Path(os.environ.get('ARK_MUMU_MANAGER', r'C:\MuMu\nx_main\MuMuManager.exe'))
TARGET = {'resolution_width.custom':'1280', 'resolution_height.custom':'720',
          'resolution_dpi.custom':'200', 'resolution_mode':'custom','max_frame_rate':'30'}


def manager(*args):
    result = subprocess.run([str(MANAGER), *args], capture_output=True, check=True,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=12)
    data = json.loads(result.stdout.decode('utf-8-sig'))
    if not isinstance(data,dict) or data.get('errcode',0) or data.get('error_code',0):
        raise RuntimeError('MuMuManager 未完成请求')
    return data


def identity(stopped=True):
    data = manager('info','-v','0')
    if str(data.get('index')) != '0' or not data.get('created_timestamp'):
        raise RuntimeError('未确认 MuMu 0 号实例')
    if stopped and (data.get('is_process_started') is not False or data.get('is_android_started') is not False):
        raise RuntimeError('只在 0 号实例已关闭时更改设置。未停止或重启游戏。')
    return str(data['created_timestamp'])


def read_display():
    values = manager('setting','-v','0',*[part for key in TARGET for part in ('-k',key)])
    if not all(k in values for k in TARGET):
        raise RuntimeError('无法读取全部显示设置')
    return {k:str(values[k]) for k in TARGET}


def equivalent(a, b):
    return all(a[k] == b[k] if k == 'resolution_mode' else float(a[k]) == float(b[k]) for k in TARGET)


def update(instance, settings):
    if identity() != instance or settings.keys() != TARGET.keys():
        raise RuntimeError('实例或配置不匹配')
    manager('setting','-v','0',*[part for key in TARGET for part in ('-k',key,'-val',settings[key])])
    current = read_display()
    if not equivalent(current, settings):
        raise RuntimeError('显示设置复查不一致。请保留备份。')
    return current


def configure(action, backup=BACKUP):
    if action not in ('show','lean','restore'):
        raise ValueError('未知显示配置')
    instance = identity(action != 'show')
    before = read_display()
    if action == 'show':
        return before
    if action == 'restore':
        prior = json.loads(backup.read_text(encoding='utf8'))
        if prior['instance'] != instance:
            raise RuntimeError('备份与当前实例不匹配')
        result = update(instance, prior['display'])
        backup.unlink()
        return result
    if equivalent(before,TARGET):
        return before
    backup.parent.mkdir(parents=True,exist_ok=True)
    with backup.open('x',encoding='utf8') as file:
        json.dump(dict(instance=instance, display=before),file,indent=2)
    try:
        return update(instance, TARGET)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        update(instance, before)
        backup.unlink()
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='仅检查或设置 MuMu 0 号实例显示参数')
    parser.add_argument('action',nargs='?',default='show',choices=['show','lean','restore'])
    action=parser.parse_args().action
    try:
        print(json.dumps(configure(action),ensure_ascii=False,indent=2))
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(str(exc),file=sys.stderr)
        raise SystemExit(2)
