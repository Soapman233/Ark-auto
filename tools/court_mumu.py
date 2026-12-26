"""Reprise session, MuMu #0, #11 only. This module does not open a new game."""
import json
import time
import subprocess
import mumu_io
import live_run
from live_run import Pilot, need, Paused, CHESS, DB, ROOT, FACES, offering

STAGE=json.loads((DB/'stages.json').read_text(encoding='utf8'))['act3autochess_m11']
TERRAIN=STAGE['deployTiles']['normal']
BENCH=[920-81*i for i in range(8)]


def point(tile,drag=True,boss=False):
    r,c=map(int,tile.split('/'))
    need(9<=r<=12 and 3<=c<=9,'格位超出校准')
    pitch,y=([90,85,81,77],[435,363,300,233]) if drag else ([73,69,66,63],[354,295,239,184])
    return ((640 if drag or boss else 606)+(c-5)*pitch[r-9],y[r-9])


def session():
    target=ROOT/'.runtime/court-mumu-01'
    mumu_io.OUT=live_run.OUT=target
    live_run.SAVE=target/'state.json'
    return Court()


class Court(Pilot):
    reprise=True
    high_ground={'10/4'}
    deploy_tiles={f'{r}/{c}':point(f'{r}/{c}') for r,c in TERRAIN['melee']+TERRAIN['rangedOnly']}

    def observe(self,im):
        z=super().observe(im)
        # The hidden core's prep counter is literally "??" in the client.
        if (z['scene']=='shop' and z.get('round') is None and self.state.get('round') in (14,15)
                and any(t['text'] in ('回合??','回合？？') and 390<t['x']<550 and t['y']<60 for t in self.texts)):
            z.update(round=15,hiddenCounter=True)
            self.device.log(frame=self.device.key,reprocessed=True,observation={k:v for k,v in z.items() if k!='texts'})
        if z.get('operator') not in CHESS:
            name=next((t['text'] for t in self.texts if t['x']<190 and 160<t['y']<220 and t['text'] in CHESS),None)
            if name:z['operator']=name
        return z

    def refresh(self):
        z=self.check()
        need(z['gold']>=1 and z['cards'] and not offering(z['cards']) and not z.get('confirm')
             and self.find('刷新',1120,410),'未确认普通商店')
        self.act([1205,458],'刷新商店',.65)
        new=self.check()
        need(new['round']==z['round'] and (new['gold']==z['gold']-1 or
            new['gold']==z['gold'] and new['cards'] and new['cards']!=z['cards'] and
            '奇迹' in z.get('visibleBonds',{})),'刷新后未核实花费或免费次数')

    def hunt(self,desired,minimum):
        for _ in range(20):
            z=self.check()
            if offering(z['cards']) or z['gold']<minimum:break
            if any(c['name'] in desired and c['cost'] is not None and c['cost']<=z['gold'] for c in z['cards']):break
            self.refresh()
        self.recommend()

    def recommend(self):
        z=self.check()
        self.persist()
        spec={k:z[k] for k in ('round','hp','shop','gold','upgrade','cards','slots','visibleBonds') if k in z}
        spec={**self.state,**spec,'bonds':z.get('visibleBonds',{}),'cap':8}
        cmd=['node','tools/court-action.mjs','--brief']
        task=subprocess.run(cmd,input=json.dumps(spec,ensure_ascii=False),encoding='utf-8',capture_output=True,
                            cwd=ROOT,timeout=18)
        plan=json.loads(task.stdout)
        need(plan.get('ok'),str(plan.get('error')))
        self.device.log(frame=self.device.key,court=plan)
        a=plan['action']
        print('模型',a.get('description'),plan['court'].get('reason'),flush=True)
        if time.monotonic()-self.stamp>=2.8:
            self.read()
            need(all(z.get(k)==self.z.get(k) for k in ('scene','gold','round','cards','slots')),'商店变化')
        return a

    def move(self,old,tile,face):
        z=self.check()
        boss=z['round']==14
        need(old in self.board and tile not in self.board and face in FACES,'起点终点不符')
        need(tile in self.deploy_tiles or boss and tile in ('9/8','11/8','12/8'),'无法部署')
        name=self.board[old]
        need(tile not in self.high_ground or CHESS[name.lstrip('★')]['position']!='MELEE','无法上高台')
        x,y=point(tile)
        self.act([*point(old,False,boss),x,y,500],'移动 '+name+' '+old+' → '+tile,.44)
        f=self.z.get('facing')
        need(self.z['scene']=='facing' and f and abs(x-f['x'])<34 and abs(y-f['y'])<32 and
             self.z.get('operator')==name.lstrip('★'),'位置或干员未确认')
        self.orient(f,face)
        need(self.check()['slots']==z['slots'],'换位未生效')
        self.board[tile]=self.board.pop(old)
        self.state['faces'].pop(old,None)
        self.state['faces'][tile]=face
        self.persist()

    def sell_at(self,name,x):
        gold=self.check()['gold']
        need(name in self.state['hand'] and self.inspect_hand(x)==name and not name.startswith('★'),'出售前核对不通过')
        btn=self.find('出售',340,200,860,500)
        need(btn,'出售按钮缺失')
        self.act([btn['x'],btn['y']],'换下 '+name,.72)
        need(self.check()['gold']>gold,'出售后金币未确认')
        self.state['hand'].remove(name)
        self.persist()

    def steps(self,actions):
        for a in actions:
            op,*args=a.split(':')
            if op=='move':self.move(*args)
            elif op=='place':self.deploy(args[1],args[2],(int(args[3]),462),args[0])
            elif op=='off':self.sell_at(args[0],int(args[1]))
            elif op=='rec':self.recommend()
            elif op=='wait':
                for _ in range(44):
                    if self.z['scene'] not in ('battle','unknown'):break
                    time.sleep(3.5)
                    self.read()
                if self.z['scene']=='shop':self.check();self.persist()
            elif op=='skill':raise Paused('复奏只有被动技能')
            else:super().steps([a])
