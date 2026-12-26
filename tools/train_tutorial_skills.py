"""Reproducible offline skill policy search. No game controller or web runtime."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import argparse, json, os, subprocess, threading
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
BOOK=ROOT/'training/skills/operations.json'
ENV=ROOT/'tools/reverse-curriculum.mjs'
NODE=ROOT/'.runtime/ark-full/ArkHarness/runtime/node.exe'
BASE_OUT=ROOT/'runs/desktop/assessment056/tutorial-training'
OUT=BASE_OUT
def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    temp.replace(path)

def read_book(n=10):
    book=json.loads(BOOK.read_bytes())
    if (book['game'],book['scope'],book['commander'])!=('act3autochess@V3_1_1','mode_single_10','band_prepfin'):
        raise ValueError('wrong curriculum')
    if not 10<=n<=20: raise ValueError('unsupported regulation')
    book['scope']='mode_single_'+str(n)
    return book

def compile_skills(book,ids):
    index={s['id']:s for s in book['skills']}
    if len(index)!=len(book['skills']) or len(ids)!=len(set(ids)) or any(set(g)<=set(ids) for g in book['constraints']['exclusive']):
        raise ValueError('duplicate or incompatible skills')
    params={'freeLimit':40}
    for key in ids:
        s=index[key]
        if not s['sources'] or any(book['sources'][k].get('excluded') for k in s['sources']):
            raise ValueError('unreviewed or prior-season source')
        for k,v in s['params'].items():
            if k in params or k not in ('adapt','earlyPair','invest','tin','mountain','cloud','star','silence','closure','combat','protect','bench','levelRounds','startReserve'):
                raise ValueError('skill conflict or forbidden option')
            params[k]=v
    return params

def reward(r):
    # Score both goals in the same round. Reward remains explicit for losses and failed commands.
    if not r['settled'] or r['errors'] or r['ready']!=r['rounds'] or r['maxFree']>40:
        return -30.
    layers=max(min(1,h['mira']/328,h['invest']/100) for h in r['history'])
    return (10*int(r['win'])+5*int(r['hidden'])+5*int(r['started'])+1.5*int(r['opportunity'])
            +min(3,r['profit'])*.6+.4*r['passed']+2.8*layers
            +min(1,r['damage']/1587600)-.002*r['actions']-.06*max(0,r['maxActions']-60))

class Pool:
    def __init__(self,workers):
        self.local=threading.local()
        self.procs=[]
        self.executor=ThreadPoolExecutor(max_workers=workers)
    def one(self,req):
        if not hasattr(self.local,'p'):
            self.local.p=subprocess.Popen([str(NODE),str(ENV)],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                    encoding='utf8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.procs.append(self.local.p)
        p=self.local.p
        p.stdin.write(json.dumps(req)+'\n')
        p.stdin.flush()
        out=json.loads(p.stdout.readline())
        if 'error' in out or out['seed']!=req['seed']:
            raise RuntimeError((req,out))
        out.pop('ms',None)
        return out
    def run(self,requests):
        return list(self.executor.map(self.one,requests))
    def close(self):
        self.executor.shutdown()
        for p in self.procs:
            p.stdin.close()
            p.wait(timeout=10)
            p.stdout.close()

def sample(pool,start,n,mode):
    res=[]
    while sum(x['eligible'] for x in res)<n:
        a=start+len(res)
        if a>=start+2000:raise RuntimeError('insufficient pools')
        res.extend(pool.run([dict(seed=i,modeId=mode,poolOnly=True) for i in range(a,a+48)]))
    records=[x for x in res if x['eligible']][:n]
    return records,res[:records[-1]['seed']-start+1]

def evaluate(pool,rows,plans,book):
    qs=[]
    for info,names in zip(rows,plans,strict=True):
        for ids in names:
            qs.append((ids,dict(seed=info['seed'],modeId=book['scope'],params=compile_skills(book,ids))))
    data=[]
    for i in range(0,len(qs),48):
        batch=qs[i:i+48]
        for (ids,_),r in zip(batch,pool.run([q for _,q in batch]),strict=True):
            if not r['eligible'] or r['modeId']!=book['scope'] or r['band']!=book['commander'] or r['maxFree']>40:
                raise RuntimeError('environment mismatch')
            data.append(dict(skills=ids,reward=reward(r),**r))
        print('evaluated',len(data),'/',len(qs),'errors',sum(r['errors'] for r in data),flush=True)
    return data

def gather(pool,book):
    plan=[[]]+[[s['id']] for s in book['skills']]+[
         ['pairs','invest','tier4'],['pairs','miracle','rush'],['helpers','miracle','invest'],
         ['stabilize','keep','invest'],['helpers','stabilize','miracle','pairs'],
         ['pairs','adaptive','miracle'],['adaptive','rush','invest'],['adaptive','helpers','keep']]
    split={}
    level=int(book['scope'].split('_')[-1])
    ranges=[('train',73012000,64),('validation',76012000,32),('test',77012000,96)]
    if level!=10:
        start=80000000+level*100000
        ranges=[('train',start,96),('validation',start+20000,40),('test',start+40000,128)]
    for name,start,n in ranges:
        selected,seen=sample(pool,start,n,book['scope'])
        if name=='train' and level==10:
            lesson=pool.one(dict(seed=64113844,poolOnly=True))
            assert lesson['eligible']
            selected.append(lesson)
            seen.append(lesson)
        split[name]=selected
        save(OUT/(name+'-pools.json'),seen)
        print(name, len(selected), 'of',len(seen),'pools',flush=True)
    save(OUT/'split.json',split)
    save(OUT/'design.json',dict(offline=True,deviceInputs=0,verifiedLive=False,
         book=digest(BOOK),environment=digest(ENV),opening=digest(ROOT/'lib/reverse-opening.mjs'),actions=plan))
    data=evaluate(pool,split['train'],[plan]*len(split['train']),book)
    save(OUT/'train.json',data)

def main():
    global OUT
    p=argparse.ArgumentParser()
    p.add_argument('stage',choices=['gather','learn','all'])
    p.add_argument('--difficulty',type=int,choices=range(10,21),default=20)
    p.add_argument('--workers',type=int,choices=range(1,9),default=6)
    args=p.parse_args()
    if args.difficulty!=10:
        OUT=BASE_OUT/('n'+str(args.difficulty))
    pool=Pool(args.workers)
    try:
        book=read_book(args.difficulty)
        if args.stage in ('gather','all'):gather(pool,book)
        if args.stage in ('learn','all'):learn(pool,book)
    finally:pool.close()

def context(r):
    # Only information available before shopping. No funds, seed, hidden boss or future state.
    return {'map:'+r['stage']}|{'out:'+k for k in r['disabled']}

def encode(r,names,mu):
    return np.asarray([1.]+[.6*(float(k in context(r))-a) for k,a in zip(names,mu,strict=True)])

def fit(train,rows,plans,book):
    arms=[s['id'] for s in book['skills']]
    names=sorted(set().union(*(context(r) for r in rows)))
    mu=[sum(k in context(r) for r in rows)/len(rows) for k in names]
    table={(r['seed'],tuple(r['skills'])):r for r in train}
    assert len(table)==len(train)==len(rows)*len(plans)
    y=np.array([[table[r['seed'],tuple(ids)]['reward'] for ids in plans] for r in rows])
    # Learn expected return relative to playing the unmodified baseline on the same opening.
    y-=y[:,:1].copy()
    x=np.array([encode(r,names,mu) for r in rows])
    a=np.array([[int(s in ids) for s in arms] for ids in plans],float)
    candidates={'average':np.outer(np.eye(len(mu)+1)[0],y.mean(0))}
    for penalty in [8,48]:
        reg=np.eye(x.shape[1])*penalty
        reg[0,0]=2
        direct=np.linalg.solve(x.T@x+reg,x.T@y)
        shared=direct@a@np.linalg.inv(a.T@a+np.eye(len(arms))*.5)
        candidates['ridge'+str(penalty)]=direct
        candidates['skills'+str(penalty)]=shared@a.T
    return names,mu,candidates

def recommend(model,r):
    if r.get('modeId')!=model['modeId'] or r.get('band')!=model['band'] or not r.get('eligible'):
        return []
    z=encode(r,model['features'],model['means'])@np.asarray(model['weights'])
    return list(model['plans'][int(z.argmax())])

def stats(rows):
    total=len(rows)
    assert total
    def mean(k):return round(sum(r[k] for r in rows)/total,4)
    return dict(episodes=total,win=sum(bool(r['win']) for r in rows),hidden=sum(bool(r['hidden']) for r in rows),
        opportunity=sum(r['opportunity'] for r in rows),started=sum(r['started'] for r in rows),
        trades=sum(r['trades'] for r in rows),reward=mean('reward'),passed=mean('passed'),actions=mean('actions'),
        errors=sum(r['errors'] for r in rows),maxFree=max(r['maxFree'] for r in rows),maxActions=max(r['maxActions'] for r in rows),
        ready=sum(r['ready'] for r in rows),rounds=sum(r['rounds'] for r in rows),mira=mean('mira'),invest=mean('invest'))

def learn(pool,book):
    get=lambda file:json.loads((OUT/(file+'.json')).read_bytes())
    d=get('design')
    if d['book']!=digest(BOOK) or d['environment']!=digest(ENV) or d['opening']!=digest(ROOT/'lib/reverse-opening.mjs'):
        raise ValueError('training provenance changed; gather again')
    split=get('split')
    assert all(r['modeId']==book['scope'] and r['eligible'] for rows in split.values() for r in rows)
    assert len({x['seed'] for rows in split.values() for x in rows})==sum(map(len,split.values()))
    plans=d['actions']
    train=get('train')
    defaults=dict(levelRounds=[2,5,7,9],cloud=1,silence=1,star=1,closure=1,invest=1,
                  tin=1,mountain=1,combat=1,protect=1,bench=10,earlyPair=0,freeLimit=40,startReserve=3,adapt=0)
    assert all(reward(x)==x['reward'] and x['params']=={**defaults,**compile_skills(book,x['skills'])} for x in train)
    names,mu,candidates=fit(train,split['train'],plans,book)
    prototype=dict(offline=True,deployed=False,deviceInputs=0,verifiedLive=False,book=d['book'],environment=d['environment'],
        engine=book['game'],modeId=book['scope'],band=book['commander'],features=names,means=mu,plans=plans,
        effects=[compile_skills(book,ids) for ids in plans],trainingEpisodes=len(train),fit='paired contextual ridge and skill sharing')
    def apply(weights,rows):
        model=dict(prototype,weights=weights)
        return [recommend(model,r) for r in rows]
    v=split['validation']
    choices={k:apply(weights,v) for k,weights in candidates.items()}
    choices['baseline']=[[] for _ in v]
    batches=[[list(a) for a in dict.fromkeys(tuple(preds[i]) for preds in choices.values())] for i in range(len(v))]
    data=evaluate(pool,v,batches,book)
    by_key={(r['seed'],tuple(r['skills'])):r for r in data}
    validation={k:stats([by_key[r['seed'],tuple(ids)] for r,ids in zip(v,actions)]) for k,actions in choices.items()}
    best=max(candidates,key=lambda k:(-validation[k]['errors'],validation[k]['reward'],validation[k]['win']))
    model=dict(prototype,variant=best,weights=candidates[best].tolist(),validated=validation[best]['reward']>validation['baseline']['reward'])
    save(OUT/'validation.json',data)
    save(OUT/'model.json',model)
    # A fixed model is serialized before any test match is simulated.
    model=get('model')
    pairs=evaluate(pool,split['test'],[[[],recommend(model,r)] for r in split['test']],book)
    save(OUT/'test.json',pairs)
    left,right=pairs[::2],pairs[1::2]
    assert all(a['seed']==b['seed'] and not a['skills'] for a,b in zip(left,right,strict=True))
    diff=np.array([b['reward']-a['reward'] for a,b in zip(left,right)])
    lo,hi=np.quantile(np.random.default_rng(56).choice(diff,(4096,len(diff))).mean(1),[.025,.975])
    from collections import Counter
    summary=dict(offline=True,deployed=False,deviceInputs=0,verifiedLive=False,model=digest(OUT/'model.json'),variant=best,
        splits={k:len(v) for k,v in split.items()},screened={k:len(get(k+'-pools')) for k in split},
        train=stats(train),perPlan=[dict(skills=ids,**stats([r for r in train if r['skills']==ids])) for ids in plans],
        validation=validation,validationEpisodes=len(data),test=dict(baseline=stats(left),model=stats(right),
        averageDelta=float(diff.mean()),bootstrap95=[float(lo),float(hi)],choices=Counter('+'.join(x['skills']) or 'baseline' for x in right),
        better=int((diff>0).sum()),worse=int((diff<0).sum()),ties=int((diff==0).sum())))
    save(OUT/'summary.json',summary)
    print(json.dumps(summary['test'],ensure_ascii=False),flush=True)

if __name__=='__main__':main()
