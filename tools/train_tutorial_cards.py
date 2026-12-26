"""Offline only. Learn the value of taking one visible shop/offer alternative.
Paired outcomes come from the same recorded four-seat game. No outcome, deck
order, seed or opponent feature is available to the decision function.
"""
from pathlib import Path
import json,sys
from collections import Counter
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tools'),str(ROOT/'.runtime/ark-full/ArkHarness')]
from train_tutorial_skills import read_book, save, digest, BOOK, OUT
from harness.catalog import load, NEWSIM_CATALOG
import numpy as np
LAB=ROOT/'runs/desktop-lab/alliance-13/mode_multi_abyss-band_bonus'
STYLES=ROOT/'client/data/styles.json'
ACTIVE={s['id']:s for s in json.loads(STYLES.read_bytes()) if s['status']=='rules'}
MODE='mode_multi_abyss'

def features(style,f,gd):
    if not f or f['proposal'] not in ('buy','offer'):return None
    w=f['fixture'];v=w['state'];o=v['self'];shop=o['shop'];r=v['match']['round']
    if v['config']['modeId']!=MODE or o['bandId']!='band_bonus':return None
    held=[p for p in o['hand']+o['board'] if p and p.get('kind')=='chess']
    owned=Counter(gd.chess(p['id'])['name'] for p in held)
    active={b['bondId']:b for b in o['bonds'] if b.get('active')}
    def card(a):
        if a['kind'] not in ('buy','offer'):return {},None
        sl=(shop['rewardOffer'] if a['kind']=='offer' else shop)['slots'][a['idx']]
        if not sl or sl.get('sold') or sl['kind']!='chess':return {},None
        c=gd.chess(sl['id']);n=c['name'];b=set(c['bonds']);cnt=owned[n]
        main=style['main'] in b
        partial={x['bondId'] for x in o['bonds'] if x.get('count') and not x.get('active')}
        spare=o['funds']-sl['price']
        return dict(pair=cnt==1,merge=cnt>=2,early_pair=r<=7 and cnt==1,
            invest='investShip' in b and (active.get('investShip',{}).get('layers') or 0)<100,
            miracle='miraShip' in b and (active.get('miraShip',{}).get('layers') or 0)<328,
            helpers=n in ('云迹','星源','淬羽赫默','可露希尔','锡人','山'),
            bridge=len(b&(partial|set(active)))>=2,missing=bool(b&partial) and not cnt,
            core=n in style['core'],flex=n in style['flex'],main=main,
            supports=bool(b&set(style['support'])),high=c['tier']>=4,price=sl['price']/4,
            limited=spare<3,low_life_high=o['lp']<=10 and c['tier']>=4),n
    new,name=card(f['action'])
    old,_=card(f['original'])
    if name!=f['name']:raise ValueError((name,f['name']))
    delta={k:float(n)-float(old.get(k,0)) for k,n in new.items()}
    return dict(offset=1.,offer=float(f['proposal']=='offer'),round=r/15,
        replaces_refresh=float(f['original']['kind']=='refresh'),low=float(o['lp']<=10),
        losing=float(o['lp']<(w['priorLp'] if w['priorLp'] is not None else o['lp'])),
        tight_hand=float(o['hand'].count(None)<3),late_clock=float(w['left']<20),
        tier4=float(shop['level']==4),short_on_board=float(o['deployCount']<o['deployCap']),**delta)

def utility(y):
    return 12*y['win']+6*y['hidden']+4*y['alive']+2*(y['formed'] and y['win'])+.25*y['passed']

def totals(outcomes):
    return dict(n=len(outcomes),win=sum(bool(a['win']) for a in outcomes),
        hidden=sum(bool(a['hidden']) for a in outcomes),alive=sum(bool(a['alive']) for a in outcomes),
        formedWin=sum(bool(a['formed'] and a['win']) for a in outcomes))

def gate(x,model):
    if not x or x['late_clock'] or x['tight_hand'] or x['short_on_board']:return False
    v=np.array([x[k] for k in model['inputs']])
    scores=v@np.array(model['weights'])
    return bool(scores[0]>.25 and scores[1]>=0 and scores[2]>=0)

def main():
    gd=load(NEWSIM_CATALOG).for_mode(MODE)
    data=[json.loads(p.read_bytes()) for p in sorted(LAB.glob('*.json'))]
    book=read_book()
    ids={s['id']:s for s in book['skills']}
    mapped={'pairs':['pair','merge','early_pair'],'invest':['invest'],'miracle':['miracle'],'helpers':['helpers'],
            'tier4':['tier4'],'stabilize':['low_life_high','losing','high'],'keep':['core','supports','bridge','missing'],
            'reserve':['limited','price']}
    assert all(not book['sources'][s].get('excluded') for key in mapped for s in ids[key]['sources'])
    assert len(data)==len({r['seed'] for r in data})==312 and len(set(r['probe'] for r in data))==1
    assert all(r['mode']==MODE and r['band']=='band_bonus' and r['version']==book['game'] for r in data)
    train=[r for r in data if r['split']=='train']
    holdout=[r for r in data if r['split']=='valid']
    assert len(train)==208 and len(holdout)==104 and set(r['style'] for r in holdout)==set(ACTIVE)
    # Fixed before accessing the historical holdout outcomes.
    xx=[];yy=[]
    for r in train:
        x=features(ACTIVE[r['style']],r['first'],gd)
        if not x: continue
        a,b=r['base'],r['guided']
        if xx: assert list(x)==keys
        keys=list(x)
        xx.append(list(x.values()))
        yy.append([utility(b)-utility(a),int(b['win'])-int(a['win']),int(b['hidden'])-int(a['hidden'])])
    x=np.array(xx)
    coef=np.linalg.solve(x.T@x+24*np.eye(x.shape[1]),x.T@np.array(yy))
    model=dict(offline=True,deployed=False,verifiedLive=False,deviceInputs=0,scope=MODE,band='band_bonus',
        book=digest(BOOK),styles=digest(STYLES),archiveProbe=data[0]['probe'],skills=mapped,
        inputs=keys,weights=coef.tolist(),targets=['utility','win','hidden'],method='paired ridge',penalty=24,
        samples=len(xx),trainSeeds=[r['seed'] for r in train])
    save(OUT/'card-model.json',model)
    rows=[]
    for r in holdout:
        x=features(ACTIVE[r['style']],r['first'],gd)
        use=gate(x,model)
        rows.append(dict(seed=r['seed'],style=r['style'],kind=r['first']['proposal'] if x else None,
            use=use,features=x,base=r['base'],selected=r['guided'] if use else r['base']))
    out=dict(offline=True,deviceInputs=0,verifiedLive=False,deployed=False,trained=len(xx),
        holdout=len(rows),eligible=sum(bool(r['features']) for r in rows),
        selected=sum(r['use'] for r in rows),base=totals([r['base'] for r in rows]),
        model=totals([r['selected'] for r in rows]),
        lostWins=sum(int(r['base']['win'] and not r['selected']['win']) for r in rows),
        perStyle={key:dict(base=totals([r['base'] for r in rows if r['style']==key]),
                      model=totals([r['selected'] for r in rows if r['style']==key]),
                      selected=sum(r['use'] for r in rows if r['style']==key)) for key in ACTIVE},rows=rows)
    save(OUT/'card-summary.json',out)
    print({k:v for k,v in out.items() if k not in ('perStyle','rows')})

if __name__=='__main__':main()
