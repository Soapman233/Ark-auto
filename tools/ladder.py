"""ArkHarness portable integration. Defaults to a read-only probe on MuMu 0."""
import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time
from contextlib import contextmanager

from field import ROOT, ADB
import mumu_io
from fast_mumu import FastDevice
from live_vision import scan
from field_vision import Vision
from ladder_performance import Profile

WORK=ROOT/'.runtime/ladder'
KIT=ROOT/'.runtime/ark-kit/ArkHarness'
LOG=KIT/'logs/live/alpha-ark'
EXE=KIT/'runtime/python.exe'
WORKER=ROOT/'tools/ladder_worker.py'

def require(condition, why):
    if not condition:
        raise mumu_io.Paused(why)

@contextmanager
def exclusive():
    import msvcrt
    WORK.mkdir(exist_ok=True)
    with (WORK/'mumu0.lock').open('a+b') as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            raise mumu_io.Paused('MuMu 0 已有任务，请勿重复启动')
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)

def checked_result(obs, expected):
    require(obs.get('scene')=='result' and obs.get('confirmed') and obs.get('level')==expected,
            '结算页或规程等级未能交叉确认')
    outcome=obs.get('outcome')
    require((outcome=='main' and obs['round']==14) or (outcome=='hidden' and obs['round']==15)
            or (outcome=='loss' and 0<=obs['round']<14),'结算回合不符')
    return outcome

def identify(device, vision):
    # These are repeated polling reads. The worker keeps the terminal image.
    im=device.read(save=False)
    scene,details=vision.observe(im)
    if scene in ('unknown','result'):
        z=scan(vision,im)
        if z['scene']=='result':
            return z
    return dict(scene=scene,**details)

def wait_for(device, vision, target, timeout=9):
    end=time.monotonic()+timeout
    while True:
        obs=identify(device,vision)
        if obs['scene']==target and (target!='result' or (obs.get('confirmed') and
                any(t['text']=='返回主页' for t in obs.get('texts',[])))):
            return obs
        require(obs['scene'] in ('unknown',target),'页面不符，预期 '+target+'，看到 '+obs['scene'])
        require(time.monotonic()<end, '等待结算信息和返回主页按钮确认超时' if target=='result' else '等待页面超时 '+target)
        time.sleep(.22)

def advance(device, vision, level, *, prior=None):
    z=identify(device,vision)
    if z['scene']=='result':
        if not z.get('confirmed'):
            z=wait_for(device,vision,'result')
        require(prior is not None,'未指定前一局的真实规程')
        result=checked_result(z,prior)
        require(level==prior or (level==prior+1 and result!='loss'),'新规程未与本局结算对应')
        exit_button=next((t for t in z['texts'] if t['text']=='返回主页'
                          and 1010<t['x']<1240 and 613<t['y']<704),None)
        require(exit_button,'未确认返回主页按钮')
        device.act([exit_button['x'],exit_button['y']],1.4,'结算返回活动主页')
        z=wait_for(device,vision,'lobby')
    if z['scene']=='lobby':
        require('个人模拟已选中' in z['hints'],'未确认个人模拟')
        device.act([1140,658],.95,'个人模拟进入难度页')
        z=wait_for(device,vision,'difficulty')
    require(z['scene']=='difficulty','只从规程难度选择页开新局')
    if z['level']==level-1:
        label=vision.read(device.im,(996,184,241,55),.9)
        if label!=f'规程等级{level}':
            labels=scan(vision,device.im)['texts']
            require(any(t['text']==f'规程等级{level}' and 970<t['x']<1240 and 170<t['y']<245
                        for t in labels),'上一格的规程数字未识别')
        device.act([1095,211],.94,f'选择规程 N{level}')
        z=wait_for(device,vision,'difficulty')
    require(z.get('level')==level,'等级不符，可能未解锁，未启动模拟')
    print(f'已双重确认 N{level}',flush=True)

def prepare_config(private, profile=Profile(), *, court_opening=False):
    # Keep the distribution and the user's own config untouched.
    config=(KIT/'config.yaml').read_text(encoding='utf-8-sig')
    config=config.replace('C:/platform-tools/adb.exe',ADB.as_posix()).replace(
        'C:/Program Files/Netease/MuMu','C:/MuMu')
    config=config.replace('multi: false','multi: true' if private else 'multi: false')
    if profile.optimized and not private and os.environ.get('ARK_SOLO_OCR','auto') == 'auto':
        # Let MaaFW select DirectML on capable Windows machines, CPU elsewhere.
        config=config.replace('ocr_provider: cpu','ocr_provider: default')
    if profile.training_images(private):
        config=config.replace('save_battle_layout: false','save_battle_layout: true')
    else:
        config=config.replace('save_battle_layout: true','save_battle_layout: false')
    if KIT.parent.name=='ark-full':
        config=config.replace('  policy: models/alpha-ark/econ-v0.3.0','  policy: models/strong/distill_run02_abyss_best.pt')
    if court_opening:
        require(not private and KIT.parent.name=='ark-full','复奏仅支持完整包独立模拟')
        # Use the same commander as the training runs, only for new matches.
        config,found=re.subn(r'(?m)^  commander:[^\n]*$', '  commander: band_bonus',config)
        require(found==1,'未找到唯一的指挥官配置')
    file=WORK/('private.yaml' if private else 'solo.yaml')
    file.write_text(config,encoding='utf8')
    return file

def worker_flags(profile,action):
    # Only the short-lived control worker. Never change the VM, training
    # process, foreground application or the system power plan.
    if (profile.optimized and action in ('new','resume') and
            os.environ.get('ARK_MUMU_PRIORITY')=='above'):
        return getattr(subprocess,'ABOVE_NORMAL_PRIORITY_CLASS',0)
    return 0

def start(level, action, rehearse=False, private=False, profile=Profile()):
    court=any(os.environ.get(k)=='1' for k in ('ARK_COURT_NINE','ARK_COURT_TEN'))
    cfg=prepare_config(private,profile,court_opening=court and action=='new')
    env=dict(os.environ,ARK_LADDER_LEVEL=str(level),ARK_PRIVATE_ROOM=str(int(private)),
             ARK_REHEARSE_CLOCK=str(int(rehearse)),PYTHONUTF8='1',**profile.environment())
    args=[str(EXE),'-B','-u','-X','utf8',str(WORKER),'--config',str(cfg)]
    if action:
        args.append('--'+action)
    name='probe' if action=='probe' else 'private' if private else f'n{level}'
    with (WORK/(name+'.log')).open('a',encoding='utf8') as out:
        flags=worker_flags(profile,action)
        if flags:
            print('当前单局控制进程使用 AboveNormal 调度',flush=True)
        p=subprocess.Popen(args,cwd=KIT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                           encoding='utf8',errors='replace',creationflags=flags)
        for line in p.stdout:
            out.write(line)
            out.flush()
            try:
                row=json.loads(line)
            except ValueError:
                print(line[:260].rstrip(),flush=True)
                continue
            if row.get('decision') in ('starting battle','stop','match start','match end','prep cutoff','boss timing'):
                print(name,row.get('round'),row['decision'],str(row.get('error',row.get('result','')))[:190],flush=True)
            if 'supportedRegulation' in row:
                print(row['screen'],row['supportedRegulation'],flush=True)
        code=p.wait()
    require(code==0 and not mumu_io.STOP.exists(),'本局已暂停，保留客户端和存档。日志见 '+str(out.name))

def main():
    parser=argparse.ArgumentParser()
    opt=parser.add_mutually_exclusive_group()
    opt.add_argument('--solo',type=int,choices=range(16,21),help='当前或下一档规程')
    opt.add_argument('--private-room',action='store_true',help='由本人进入私人房后使用，只打一局')
    parser.add_argument('--through',type=int,choices=range(16,21))
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--from-result',type=int,choices=range(15,21))
    parser.add_argument('--rehearse-clock',action='store_true')
    parser.add_argument('--probe',action='store_true')
    parser.add_argument('--strong',action='store_true',help='使用完整包的 Strong 模型打独立模拟')
    court=parser.add_mutually_exclusive_group()
    court.add_argument('--court-nine',action='store_true',help='叠加 court-09 保守版中期运营，需要 --strong')
    court.add_argument('--court-ten',action='store_true',help='叠加 court-10 布阵评分和终局保护，需要 --strong')
    parser.add_argument('--profile',choices=['lean','capture','baseline'],default='lean',
                        help='lean 低占用，capture 保存训练图片，baseline 使用原运行参数对照')
    parser.add_argument('--threads',type=int,choices=[1,2,4],help='Strong 模型计算线程数，低占用默认 2')
    parser.add_argument('--stop',action='store_true',help='停止当前任务，不结束正在进行的模拟')
    parser.add_argument('--unlock',action='store_true',help='仅解除停止标记，不启动任务')
    a=parser.parse_args()
    require(not (a.court_nine or a.court_ten) or (a.strong and a.solo and not a.private_room),
            '四合院模型只用于 Strong 单人局')
    os.environ['ARK_COURT_NINE']=str(int(a.court_nine))
    os.environ['ARK_COURT_TEN']=str(int(a.court_ten))
    if a.strong:
        global KIT,LOG,EXE
        require(not a.private_room,'私人房使用 AlphaArk')
        KIT=ROOT/'.runtime/ark-full/ArkHarness'
        LOG=KIT/'logs/live/strong'
        EXE=KIT/'runtime/python.exe'
    if a.stop:
        mumu_io.STOP.touch()
        print('已请求停止，不会放弃对局。')
        return
    if a.unlock:
        with exclusive():
            mumu_io.STOP.unlink(missing_ok=True)
            print('已解除停止标记。')
        return
    with exclusive():
        run(a)

def run(a):
    profile=Profile(a.profile,a.threads)
    require(a.threads is None or a.strong,'--threads 仅用于 Strong 模型')
    require(EXE.is_file() and ADB.is_file(),'请先准备 ArkHarness 和 MAA')
    require(not mumu_io.STOP.exists(),'STOP-MUMU 已设置')
    require(a.solo or not (a.through or a.resume or a.from_result or a.rehearse_clock),'这些参数需要 --solo')
    require(not (a.resume and a.from_result),'不能同时指定续局和结算')
    WORK.mkdir(exist_ok=True)
    mumu_io.OUT=WORK
    if a.probe or not a.solo:
        private=a.private_room
        return start(0 if private else a.solo or 16,'' if private and not a.probe else 'probe',
                     private=private, profile=profile)
    v=Vision()
    end=a.through or a.solo
    require(end>=a.solo,'结束规程不能小于起始规程')
    for level in range(a.solo,end+1):
        resume=level==a.solo and a.resume
        if not resume:
            device=FastDevice()
            try:
                advance(device,v,level,prior=a.from_result if level==a.solo else level-1)
            finally:
                device.close()
        else:
            runs=sorted(LOG.glob('game*/state.json'),key=lambda p:p.stat().st_mtime_ns)
            require(runs and json.loads(runs[-1].read_text(encoding='utf8'))['state']['mode_id']==f'mode_single_{level}',
                    '未确认同规程存档')
            require('"decision": "match end"' not in (runs[-1].parent/'decisions.jsonl').read_text(encoding='utf8'),
                    '该存档已结算')
        start(level,'resume' if resume else 'new',a.rehearse_clock,profile=profile)
        device=FastDevice()
        try:
            z=wait_for(device,v,'result')
            if not z.get('confirmed'):
                time.sleep(1)
                z=identify(device,v)
            outcome=checked_result(z,level)
            print('结算',level,z['round'],outcome,device.key,flush=True)
            if outcome=='loss':
                return
        finally:
            device.close()

if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        mumu_io.STOP.touch()
        print('收到中止请求，保留对局。')
        raise SystemExit(130)
    except mumu_io.Paused as exc:
        print(exc,file=sys.stderr)
        raise SystemExit(2)
