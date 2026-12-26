"""Calibrated N15 / solo #05 final assault, prepared roster only."""
from live_run import Pilot, need, Paused, FACES, NORMAL, TILES, offering

# R14 uses a centered camera and adds the right column of the boss arena.
FORMATION=[
    ('佩佩','9/8','D',3),('森蚺','9/7','L',3),('★异客','10/8','R',3),
    ('★艾雅法拉','11/8','D',3),('遥','10/7','R',2),('铃兰','11/7','D',3),
    ('华法琳','12/7','D',1),('Miss.Christine','9/5','R',2),
]


def point(tile,drag=False):
    r,c=map(int,tile.split('/'))
    need(9<=r<=12 and 3<=c<=8,'首领格位超出标定范围')
    widths,ys=([90,85,81,77],[435,363,300,233]) if drag else ([73,69,66,63],[354,295,239,184])
    return (640+(c-5)*widths[r-9],ys[r-9])


def lineup(state):
    board={k:'森蚺' if n=='★森蚺' else n for k,n in state['board'].items()}
    need(sorted(board.values())==sorted(n for n,*_ in FORMATION),'首领阵容不符')
    for n,t,d,s in FORMATION:
        need(state.get('skills',{}).get(n.lstrip('★'))==s,'首领技能不符 '+n)
    pending=[]
    copy=board.copy()
    for n,t,d,_ in FORMATION:
        old=next(k for k in copy if copy[k]==n)
        if old==t:
            need(state['faces'].get(t)==d,'当前格位朝向不符 '+n)
        else:
            need(t not in copy,'目标未腾空 '+t)
            pending.append((old,n,t,d))
            copy[t]=copy.pop(old)
    return pending


def check(p):
    z=p.check()
    need(z['round']==14 and z['slots']==0 and z['hp'] and len(p.board)==8 and
         not z.get('confirm') and not offering(z['cards']),'需处于首领战满编休整期')
    return z


def arrange(p):
    check(p)
    for old,n,t,d in lineup(p.state):
        before=check(p)
        x,y=point(t,True)
        p.act([*point(old),x,y,524],'首领站位 '+n+' '+old+' → '+t,.55)
        z=p.z
        face=z.get('facing')
        need(z['scene']=='facing' and face and z.get('operator')==n.lstrip('★')
             and abs(face['x']-x)<33 and abs(face['y']-y)<28,'换位或干员无法确认 '+n)
        p.orient(face,d)
        if p.z['slots'] is None:p.read()
        need(check(p)['gold']==before['gold'],'移动期间金币变化')
        p.board[t]=p.board.pop(old)
        p.state['faces'].pop(old,None)
        p.state['faces'][t]=d
        p.persist()
    need(not lineup(p.state),'站位尚未完成')
    p.device.log(frame=p.device.key,formation=p.state)


def launch(p):
    check(p)
    need(not lineup(p.state),'需先完成站位')
    layers=p.z.get('visibleBonds',{})
    need(all(layers.get(k,0)>=v for k,v in [('萨尔贡',65),('灵巧',65),('聚合',42),('奥术',35)]),'本局阵容未达到预演层数')
    need(not p.z.get('benchWarning'),'整备区有未处理物品')
    p.device.log(frame=p.device.key,formation=p.state,bossLayers=layers)
    p.ready()
