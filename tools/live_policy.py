"""N15-001 shop decisions. Read-only unless the operator passes --execute."""
import argparse
import subprocess
import json
import time
from pathlib import Path
from live_run import Pilot, CHESS, ROOT, Paused, need, offering, TILES, NORMAL, STOP

CORE=['艾雅法拉','异客','霍尔海雅','华法琳','纯烬艾雅法拉']
REWARD=['纯烬艾雅法拉','薇薇安娜','铃兰','溯光星源','鸿雪','佩佩','隐德来希','迷迭香']
EQUIPMENT=['动能加速器','源石溶剂','灵巧涡轮手套','拟态物质']
# The following stop rules are specific to the composition being trained.
KEEP={'异客','艾雅法拉','华法琳','森蚺','佩佩','遥','铃兰','Miss.Christine','霍尔海雅','纯烬艾雅法拉','薇薇安娜'}


def model(tool,state,*args):
    try:
        result=subprocess.run(['node','tools/'+tool+'.mjs',*args],input=json.dumps(state,ensure_ascii=False),
                              encoding='utf8',cwd=ROOT,capture_output=True,timeout=20)
        if result.returncode: raise Paused('模型未返回建议 '+result.stderr[-220:])
        return json.loads(result.stdout)
    except (ValueError,OSError,subprocess.TimeoutExpired) as exc:
        raise Paused('模型调用失败') from exc


def advice(state,z):
    names=list(state['board'].values())+state['hand']
    legal=[c['name'] for c in z['cards'] if c['cost'] is not None and c['cost']<=z['gold']]
    q=model('field-rl',dict(round=z['round'],hp=z['hp'],shop=z['shop'],
            canUpgrade=bool(z.get('upgrade') and (z['upgrade']['cost'] or 100)<=z['gold']),
            canBuyDuplicate=any(n in names for n in legal),
            canTransform=bool(state['hand'] and state.get('skillRound')!=z['round'] and any(
                n in CHESS and CHESS[n]['tier']<6 for n in state['hand']))),'--advice','--stdin')
    snap={k:z[k] for k in ('round','shop','hp','gold','cards','upgrade','visibleBonds') if k in z}
    alpha=model('alpha-action',{**state,**snap,'bonds':z.get('visibleBonds',{}),'cap':8})
    need(alpha.get('ok'),'读取经济动作失败')
    return q,alpha['action'] if alpha.get('engineAccepted') else {'kind':'abstain','rejected':alpha.get('action')}


def decide(state,z,q,alpha):
    board=state['board']
    names=list(board.values())+state['hand']
    available=[c['name'] for c in z['cards'] if c['cost'] is not None and 0<c['cost']<=z['gold']]
    pick=alpha.get('name')
    if offering(z['cards']):
        offers=[c['name'] for c in z['cards']]
        best=next((n for n in REWARD if n in offers),pick if pick in offers else None)
        return ('reward',best) if best else ('pause','三选一未确认')
    if any(c['cost']==0 for c in z['cards']):return ('pause','未完整读取免费奖励')
    if z['round']==1:
        if not board and not state['hand'] and z['gold']==4 and set(available)=={'杰克','慕斯','艾丝黛尔','随身身份牌'}:
            return ('opening',q['plan'])
        return ('pause','初始条件与训练开局不符')
    for n in CORE:
        if names.count(n)==2 and n in available:return ('buy',n)
    if q['action']=='upgrade' and z['shop']<4:return ('upgrade',None)
    if q['action']=='duplicate':
        duplicates=[n for n in available if n in names and n in CORE]
        if duplicates:return ('buy',max(duplicates,key=names.count))
    if q['action']=='transform' and len(state['hand'])==1 and state['hand'][0] not in KEEP:
        return ('transform',None)
    # Maintain a reserve for the first elite carry. The original deck has no income carried over.
    for n in ('艾雅法拉','异客'):
        if n in available and '★'+n not in names and len(state['hand'])<5:return ('buy',n)
    if '动能加速器' in available or ('拟态物质' in available and names.count('艾雅法拉')==2):
        return ('equip','动能加速器' if '动能加速器' in available else '拟态物质')
    if z['round']<7:return ('pause','早期变阵需要核对')
    if alpha['kind']=='buy' and pick in CORE and pick in available and '★'+pick not in names and len(state['hand'])<4:
        if '★艾雅法拉' in names or z['gold']>=7:return ('buy',pick)
    if z['gold']>0 and z['shop']==4:
        return ('roll',None)
    if z['slots'] or len(board)!=8:return ('pause','未满编')
    if z['round']>=14:return ('pause','需核对首领站位')
    return ('go',None)


def same(a,b):
    return all(a.get(k)==b.get(k) for k in ('scene','round','gold','shop','hp','slots','cards','confirm'))


def run(p,through,execute=False,budget=64,wait=150):
    until=time.monotonic()+wait
    for _ in range(budget):
        need(not STOP.exists(),'停止文件已设置')
        z=p.z
        if z['scene']=='result':
            print('结算画面，保留现场',p.device.key)
            return
        if z['scene']=='battle' or z['scene']=='unknown' and not p.find('是否|退出|放弃|重连|购买'):
            need(execute and time.monotonic()<until,'非操作画面或等待结束')
            time.sleep(5)
            p.read()
            continue
        z=p.check()
        until=time.monotonic()+wait
        need(not z.get('confirm') and z['hp'] and z['shop'],'未确认商店状态')
        if z['round']>through:return
        need(z['slots']+len(p.board)==8,'阵容与可部署上限不符')
        p.persist()
        q,alpha=advice(p.state,z)
        action,arg=decide(p.state,z,q,alpha)
        p.device.log(frame=p.device.key,policy={'q':q,'alpha':alpha,'action':action,'arg':arg,
                     'execute':execute,'state':p.state})
        print(z['round'],z['gold'],q['action'],alpha['kind'],alpha.get('name',''),'->',action,arg,flush=True)
        if not execute:return
        if time.monotonic()-p.stamp>2:
            need(same(z,p.read()),'推理期间画面变化')
        if action in ('buy','reward'):p.buy(arg)
        elif action=='roll':p.refresh()
        elif action=='upgrade':p.upgrade()
        elif action=='transform':p.transform()
        elif action=='go':p.ready()
        elif action=='opening':
            for move in arg:
                row,col,d=move['tile']
                p.buy(move['name'])
                p.deploy(f'{row}/{col}',d[0])
            p.ready()
        elif action=='equip':
            p.buy(arg)
            raise Paused('请核对装备栏 '+arg)
        else:raise Paused(str(arg))
    raise Paused('已达到单次动作上限')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--through',type=int,choices=range(1,15),default=13)
    parser.add_argument('--budget',type=int,default=64)
    args=parser.parse_args()
    p=Pilot()
    try:
        run(p,args.through,args.execute,args.budget)
    except Paused as exc:
        print('暂停',exc)
        raise SystemExit(2)
    finally:
        p.report()
