"""N20 archived single-intervention policy. No joint, live or cross-mode substitution."""
import json,sys
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from train_tutorial_skills import read_book, digest, save, BOOK, BASE_OUT
import numpy as np
OUT=BASE_OUT/'n20'
SOURCE=ROOT/'runs/desktop-lab/lineup-1'
STAGES=['build','hold','stack']

def inputs(e,k):
    v=e['x']
    assert len(v)==43 and e['r']==v[0]
    r,lp,level,gold,upgrade,space,gap,active,layers,members,peak,on,owned,pairs,elite,formed,prior,regret=v[:18]
    return dict(offset=1,late=r/15,life=lp/24,handRoom=space/10,deployRoom=gap/8,budget=gold>=upgrade+3,
        danger=lp<=10,tier4=level==4,active=active,members=members/5,layerProgress=min(layers,500)/500,
        needsCombat=lp<=10 and gap>0,behind=peak<r*12,fielded=on/5,holding=owned/5,
        pairs=pairs/3,elite=elite/4,formed=formed,stalled=on<prior,logitGap=regret/16,
        cheapPair=pairs>0 and r<=7,core=v[28],helper=v[29],early=r<=7,build=k=='build',
        protect=k=='hold',stack=k=='stack',preventLoss=e['from'] in ('sell','bench'),
        replenish=e['to'] in ('offer','buy','field'))

def outcome(o):
    formed=bool(o['rounds'][-1]['formed'])
    return [int(o['win']),int(o['both']),int(formed and o['both']),int(o['both'] and o['peak']>500),
            min(o['target'],999)/999]

def summarize(rows):
    return {k:int(val) for k,val in zip(('win','both','formedBoth','highBoth'),np.array(rows).sum(axis=0)[:4])}

def main():
    plan=json.loads((SOURCE/'plan.json').read_bytes())
    assert plan['mode']=='mode_single_20' and plan['model']=='econ-v0.3.0'
    assert digest(ROOT/'lib/lineup-policy.mjs')==plan['source']['lib/lineup-policy.mjs']
    book=read_book(20)
    assert plan['version']==book['game']
    samples={key:[json.loads(f.read_bytes()) for f in sorted((SOURCE/'rows').glob(key+'-*.json'))] for key in ('train','dev')}
    assert len({r['seed'] for phase in samples.values() for r in phase})==468
    assert all(set(row['id'] for row in rows)==set(plan['ids']) for rows in samples.values())
    def choices(row):
        original=row['out']['base']
        for k in STAGES:
            e=original['events'].get(k)
            if not e:continue
            alt=row['out'][k]
            assert alt['events'][k]==e and alt['acted']==[k]
            yield k,e,inputs(e,k)
    X=[]; Y=[]; support=Counter()
    for row in samples['train']:
        for k,e,x in choices(row):
            support[row['id']+'/'+k]+=1
            keys=list(x)
            X.append(list(x.values()))
            Y.append(np.subtract(outcome(row['out'][k]),outcome(row['out']['base'])))
    mat=np.asarray(X,float)
    weights=np.linalg.solve(mat.T@mat+16*np.eye(len(keys)),mat.T@np.array(Y))
    model=dict(offline=True,deployed=False,verifiedLive=False,deviceInputs=0,book=digest(BOOK),archive=digest(SOURCE/'plan.json'),
              mode=plan['mode'],includes=plan['ids'],schema=keys,training=len(X),weights=weights.tolist(),
              target=['win','both','formedBoth','highBoth','target'],support=support,
              skills=['pairs','tier4','helpers','keep','stabilize','reserve','adaptive'],penalty=16)
    assert set(model['skills'])<={s['id'] for s in book['skills']}
    save(OUT/'lineup-model.json',model)
    # Visit triggers chronologically. No access to later alternatives once a choice is made.
    result=[]
    for row in samples['dev']:
        decision='base'
        for k,e,x in sorted(choices(row),key=lambda item:item[1]['step']):
            if support[row['id']+'/'+k]<2:continue
            delta=np.array(list(x.values()))@weights
            if delta[0]>=0 and delta[1]>=0 and delta@np.array([10,8,4,2,1])>.1:
                decision=k
                break
        result.append(dict(style=row['id'],seed=row['seed'],choice=decision,
                        base=outcome(row['out']['base']),selected=outcome(row['out'][decision])))
    summary=dict(offline=True,deviceInputs=0,deployed=False,verifiedLive=False,source='lineup-1',mode=plan['mode'],
        train=len(samples['train']),pairs=len(X),validation=len(result),changed=sum(r['choice']!='base' for r in result),
        base=summarize([r['base'] for r in result]),model=summarize([r['selected'] for r in result]),
        lostBoth=sum(r['base'][1]>r['selected'][1] for r in result))
    print(summary)
    save(OUT/'lineup-summary.json',dict(summary,rows=result))

if __name__=='__main__':main()
