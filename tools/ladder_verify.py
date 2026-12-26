"""Run measured solo challenges one at a time. Never retry a stopped game."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

from ladder_audit import audit
from n17_resources import STRONG, METRICS, ROOT


STOP = ROOT/'.runtime'/'STOP-MUMU'


def latest():
    return max(int(p.name[4:]) for p in STRONG.iterdir()
               if p.is_dir() and re.fullmatch('game[0-9]+',p.name))


def can_advance(proof, level):
    return (proof.get('level')==level and proof.get('unattendedClear') is True
            and proof.get('screen',{}).get('confirmed') is True)


def check_previous(number, level):
    if latest()!=number:
        raise RuntimeError('指定记录不属于最近一局')
    proof=audit(f'game{number:02d}',level)
    if not can_advance(proof,level):
        raise RuntimeError('上一规程未通过验收，保留当前页面')


def run_measured(game,level,prior,*,court='nine'):
    if court not in ('nine','ten'):
        raise ValueError('未识别的四合院模型版本')
    if STOP.exists() or (STRONG/game).exists():
        raise RuntimeError('已有停止标记或对局记录，未启动')
    command=[sys.executable,'-u','-B','-X','utf8','tools/ladder.py',
             '--solo',str(level),'--strong','--court-'+court,'--profile','lean','--rehearse-clock']
    if prior is not None:
        command.extend(['--from-result',str(prior)])
    monitor=subprocess.Popen(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',
                              str(ROOT/'tools/measure_session.ps1'),'-Game',game,'-Minutes','65'],
                             stdout=subprocess.PIPE,text=True,cwd=ROOT,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    tag=monitor.stdout.readline().strip()
    if not tag.isdigit():
        monitor.wait(timeout=15)
        raise RuntimeError('未能启动采样')
    try:
        print(f'N{level} {game} 开始采样',flush=True)
        code=subprocess.run(command,cwd=ROOT).returncode
    finally:
        (METRICS/game/('end-'+tag)).touch()
        monitor.wait(timeout=20)
    if code or monitor.returncode or STOP.exists():
        raise RuntimeError('单局或采样中止，未向下一规程发送指令')
    proof=audit(game,level)
    print(f'N{level} {game} 验收',proof,flush=True)
    return proof


def series(start,through,previous=None,*,court='nine'):
    if not 17<=start<=through<=20 or (start>17 and previous is None):
        raise ValueError('从 N17 进行验收，或指定上一规程的已验收记录')
    number=latest()
    if previous is not None:
        check_previous(previous,start-1)
    for level in range(start,through+1):
        if latest()!=number or STOP.exists():
            raise RuntimeError('已停止或出现新对局，取消递进')
        number+=1
        prior=None if previous is None and level==start else level-1
        result=run_measured(f'game{number:02d}',level,prior,court=court)
        if not can_advance(result,level):
            print('未通过本级，保留结算。',flush=True)
            return False
    return True


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--start',type=int,required=True)
    cli.add_argument('--through',type=int,required=True)
    cli.add_argument('--previous',type=int,help='从结算页递进时指定上一局 gameNN 的数字编号')
    cli.add_argument('--court',choices=['nine','ten'],default='nine')
    options=cli.parse_args()
    try:
        done=series(options.start,options.through,options.previous,court=options.court)
    except KeyboardInterrupt:
        STOP.touch()
        raise SystemExit(130)
    except (RuntimeError,ValueError) as error:
        raise SystemExit(str(error))
    raise SystemExit(0 if done else 1)
