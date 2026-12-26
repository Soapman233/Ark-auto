"""N15 / solo / battlefield 05. Visual assertions on each in-game gesture."""
import json
import time
from pathlib import Path
import sys
import argparse
import re
from mumu_io import Device, OUT, ROOT, STOP, Paused, now
from field_vision import Vision
from live_vision import scan

SAVE=OUT/'state.json'
DB=ROOT/'.runtime/engine/data/versions/act3autochess-v3_1_1'
CHESS={v['name']:v for v in json.loads((DB/'chess.json').read_text(encoding='utf8')).values() if not v['isGolden'] and not v.get('isHidden')}
FACES={'D':(0,162),'U':(0,-158),'R':(163,0),'L':(-163,0)}
TILES={f'{r}/{c}':(640+(c-5)*[90,85,81,77][r-9],[435,363,300,233][r-9]) for r,c in sum(list(json.loads((DB/'stages.json').read_text(encoding='utf8'))['act3autochess_m05']['deployTiles']['normal'].values()),[])}
# Coordinates after the camera returns from dragging.
NORMAL={k:(606+(int(k[-1])-5)*[73,69,66,63][int(k.split('/')[0])-9],[354,295,239,184][int(k.split('/')[0])-9]) for k in TILES}


def need(ok, message):
    if not ok:
        raise Paused(message)


def offering(cards):
    return len(cards)==3 and all(c['cost']==0 and c['name'] in CHESS for c in cards)


def purchase_state(state,name,merged):
    if name not in CHESS:
        return
    hand=state['hand']
    board=state['board']
    places=[k for k,n in board.items() if n==name]
    if not merged:
        need(hand.count(name)+len(places)<2,'三连奖励未确认，请复核备战席')
        hand.insert(0,name)
        return
    need(hand.count(name)+len(places)==2,'三连前库存不符，请复核')
    hand[:]=[n for n in hand if n!=name]
    if places:
        # The elite inherits the leftmost, then uppermost, original tile.
        def order(k):
            r,c=map(int,k.split('/'))
            return c,-r
        keep=min(places,key=order)
        for k in places:
            del board[k]
            if k!=keep: state.get('faces',{}).pop(k,None)
        board[keep]='★'+name
    else:
        hand.insert(0,'★'+name)


class Pilot:
    deploy_tiles=TILES
    high_ground={'10/4','11/4','12/4'}
    reprise=False
    def __init__(self, device=None):
        self.device=device or Device()
        self.v=Vision()
        self.state=json.loads(SAVE.read_text(encoding='utf8')) if SAVE.is_file() else {'board':{},'shop':1,'round':1,'hand':[]}
        self.board=self.state['board']
        self.read()

    def persist(self):
        temp=SAVE.with_suffix('.tmp')
        temp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf8')
        temp.replace(SAVE)

    def observe(self,im):
        self.im=im
        self.z=scan(self.v,im)
        self.texts=self.z['texts']
        self.text=' '.join(t['text'] for t in self.texts)
        self.stamp=time.monotonic()
        self.device.log(frame=self.device.key,observation={k:v for k,v in self.z.items() if k!='texts'})
        return self.z

    def read(self):
        return self.observe(self.device.read())

    def find(self,pattern,x1=0,y1=0,x2=1280,y2=720):
        return next((t for t in self.texts if x1<=t['x']<=x2 and y1<=t['y']<=y2 and re.search(pattern,t['text'])),None)

    def act(self,coords,reason,wait=.54):
        need(time.monotonic()-self.stamp<4,'采样过期，请刷新')
        print(reason,flush=True)
        return self.observe(self.device.act(coords,wait,reason))

    def check(self):
        z=self.z
        need(z['scene']=='shop' and z['round'] and z['ready'] and z['refresh'],'不在休整商店')
        need(self.v.read(self.im,(120,18,110,32))=='规程等级15','难度不符')
        need(z['gold'] is not None and z['slots'] is not None,'金币或空位未识别')
        need(not self.find('退出|放弃|重连|是否|源石兑换|支付|切换账号'),'存在未处理提示')
        if z['shop']:
            self.state['shop']=z['shop']
        self.state['round']=z['round']
        return z

    def buy(self,name):
        z=self.check()
        c=next((c for c in z['cards'] if c['name']==name),None)
        free=offering(z['cards'])
        need(c and c['cost'] is not None and (c['cost']>0 or free) and c['cost']<=z['gold'],'未在当前商店确认可购 '+name)
        x=c['x']
        self.act([x,599],'查看 '+name,.38)
        confirm=self.z['confirm']
        need(confirm and abs(confirm['x']-x)<27 and confirm['y']>=646 and
             self.find('确认购买',x-55,645,x+55) and self.z['scene']=='shop','未确认购买按钮，停止')
        need(self.z['round']==z['round'] and self.z['gold']==z['gold'],'购买期间画面变化')
        need(self.z.get('operator') in (None,name),'购买前名称不符')
        self.act([x,682],('领取精锐奖励 ' if free else '购买 ')+name,.80)
        if self.z['gold'] is None or self.z['gold']==z['gold']:
            self.read()
        need(self.z['gold']==z['gold']-c['cost'],'购买后金币不符，请复核')
        next_offer=offering(self.z['cards'])
        if free:
            need(self.z['scene']=='shop' and not self.z.get('confirm') and
                 (any(c['cost'] for c in self.z['cards']) or
                  self.reprise and next_offer and self.z['cards']!=z['cards']),'未确认返回普通商店或下一组奖励')
        have=list(self.board.values())+self.state['hand']
        purchase_state(self.state,name,next_offer and (not free or have.count(name)==2))
        self.persist()

    def deploy(self,tile,face,src=(920,465),name=None):
        z=self.check()
        hand=self.state['hand']
        name=name or (hand[0] if hand else '')
        need(name and tile in self.deploy_tiles and face in FACES,'缺少部署信息')
        need(name in hand and self.inspect_hand(src[0])==name.lstrip('★'),'请先确认备战席位置')
        self.act([638,30],'核对 '+name)
        need(self.check()['round']==z['round'],'部署前回合变化')
        old=self.board.get(tile)
        need(old or z['slots']>0,'没有可部署空位')
        need(tile not in self.high_ground or CHESS[name.lstrip('★')]['position']!='MELEE','近战不能上高台')
        x,y=self.deploy_tiles[tile]
        self.act([*src,x,y,465],'部署 '+name+' '+tile,.38)
        target=self.z.get('facing')
        need(self.z['scene']=='facing' and target and abs(target['x']-x)<35 and abs(target['y']-y)<40,'未确认部署格位，已暂停')
        self.orient(target,face)
        if self.z['scene']!='shop' or self.z['slots'] is None:
            self.read()
        need(self.z['scene']=='shop' and self.z['slots']==z['slots']-int(not old),'部署后数量不符')
        self.board[tile]=name
        self.state.setdefault('faces',{})[tile]=face
        if name in hand:
            hand.remove(name)
        if old:
            hand.insert(0,old)
        self.persist()

    def inspect_hand(self,x=920):
        self.check()
        need(self.state['hand'],'手中无已确认干员')
        self.act([x,461],'核对备战席')
        value=self.z.get('operator')
        need(self.z['scene']=='inspect' and value in CHESS,'无法确定手中干员')
        return value

    def sell(self):
        gold=self.check()['gold']
        name=self.inspect_hand()
        need(self.state['hand']==[name],'备战席与记录不匹配，停止出售')
        btn=self.find('出售',470,200,850,495)
        need(btn,'未找到局内出售')
        self.act([btn['x'],btn['y']],'换下 '+name,.8)
        need(self.check()['gold']>gold,'换下后金币未确认')
        self.state['hand'].clear()
        self.persist()

    def transform(self):
        z=self.check()
        need(len(self.state['hand'])==1 and z['round']>=4 and self.state.get('skillRound')!=z['round'],'未确认变换对象')
        before=self.state['hand'][0]
        need(CHESS[before]['tier']<6,'目标已满级')
        self.act([1231,233,918,466,496],'昆图斯变换 '+before,.92)
        name=self.inspect_hand()
        need(CHESS[name]['tier']==CHESS[before]['tier']+1,'变换后等阶不符')
        self.state.update(skillRound=z['round'],hand=[name])
        self.persist()
        self.act([638,30],'已确认 '+name)
        self.check()
        return name

    def orient(self,target,face):
        x,y=target['x'],target['y']
        dx,dy=FACES[face]
        self.act([x,y,x+dx,y+dy,225],'朝向 '+face,.62)

    def refresh(self):
        z=self.check()
        need(z['gold']>=1 and self.find('刷新',1120,410),'不能刷新')
        self.act([1205,458],'刷新商店',.62)
        need(self.z['gold']==z['gold']-1,'刷新后金币未确认')

    def upgrade(self):
        z=self.check()
        up=z['upgrade']
        need(up and up['cost'] is not None and up['cost']<=z['gold'],'无法确认升级费')
        x=up['x']
        self.act([x,655],'查看升级',.38)
        need(self.find('确认升级',x-66,610,x+66) and self.z['round']==z['round'],'未确认升级提示')
        self.act([x,669],'升级商店',.81)
        need(self.z['gold']==z['gold']-up['cost'],'升级后资金未确认')
        self.state['shop']+=1
        self.persist()

    def ready(self):
        z=self.check()
        need(not z.get('confirm') and not offering(z['cards']),'有待处理的购买或奖励')
        need(z['slots']<8 and self.find('准备就绪',1100,60,1275,177),'准备按钮不符')
        self.persist()
        self.act([1195,110],'开始回合 '+str(z['round']),.68)
        if self.find('资金将在|确认准备|剩余资金',290,205,990,440) and '溢出' not in self.text:
            t=self.find('确认|确定',650,390,1030,570)
            if t:
                self.act([t['x'],t['y']],'确认准备',.8)
        need(self.z['scene']!='shop' or self.z['round']!=z['round'],'未确认开始回合')

    def report(self):
        print(self.device.key, {k:v for k,v in self.z.items() if k not in ('texts','ready','refresh','freeze','collapse') and v is not None},flush=True)
        if self.z['scene']!='shop' or self.z.get('confirm'):
            print(self.text[:500],flush=True)

    def steps(self,actions):
        for a in actions:
            parts=a.split(':')
            if a=='go': self.ready()
            elif a=='up': self.upgrade()
            elif a=='roll': self.refresh()
            elif a=='skill': self.transform()
            elif a=='sell': self.sell()
            elif a=='read': self.read()
            elif parts[0]=='buy': self.buy(parts[1])
            elif parts[0]=='put': self.deploy(parts[1],parts[2])
            else: raise Paused('未知动作')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('actions',nargs='*')
    args=parser.parse_args()
    bot=Pilot()
    try:
        bot.steps(args.actions)
    except Paused as e:
        print('暂停',e,flush=True)
        return 2
    finally:
        bot.report()
    return 0


if __name__=='__main__':
    sys.exit(main())
