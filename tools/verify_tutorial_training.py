"""Validate offline evidence from N20, N10, archived N20 and four-seat training."""
from pathlib import Path
from copy import deepcopy
from collections import Counter
import sys, json
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from train_tutorial_skills import read_book,BOOK,BASE_OUT,ENV,save,digest,recommend,compile_skills,stats,fit,reward
from train_tutorial_cards import gate
import numpy as np

def read(path):return json.loads(path.read_bytes())

def solo(n,folder):
    data=lambda k:read(folder/(k+'.json'))
    book=read_book(n)
    split=data('split')
    train=data('train')
    val=data('validation')
    test=data('test')
    model=data('model')
    s=data('summary')
    assert model['modeId']==book['scope'] and model['engine']==book['game'] and not model['deployed']
    assert model['book']==digest(BOOK) and model['environment']==digest(ENV)
    assert s['model']==digest(folder/'model.json')
    seen=set()
    groups={}
    for key,rows in split.items():
        group={r['seed'] for r in rows}
        assert len(group)==len(rows) and group.isdisjoint(seen)
        seen.update(group)
        assert all(r['eligible'] and r['modeId']==book['scope'] for r in rows)
        groups[key]=group
    assert 64113844 not in groups['test']|groups['validation']
    assert n!=20 or 64113844 not in seen
    assert {r['seed'] for r in train}==groups['train']
    assert {r['seed'] for r in val}==groups['validation']
    assert {r['seed'] for r in test}==groups['test']
    assert len(train)==len(groups['train'])*len(model['plans'])
    assert len(test)==len(groups['test'])*2
    for r in train+val+test:
        assert r['version']==book['game'] and r['modeId']==book['scope']
        assert r['offline'] and r['deviceInputs']==0 and r['settled'] and r['errors']==0
        assert r['reward']==reward(r) and r['ready']==r['rounds']
        assert max(h['free'] for h in r['history'])==r['maxFree']<=40
        assert r['profit']==r['trades']
        assert all(r['params'][k]==v for k,v in compile_skills(book,r['skills']).items())
    features,means,variants=fit(train,split['train'],model['plans'],book)
    assert model['features']==features and model['means']==means
    assert np.allclose(variants[model['variant']],model['weights'],atol=1e-9)
    for info,a,b in zip(split['test'],test[::2],test[1::2],strict=True):
        assert a['seed']==b['seed']==info['seed'] and a['skills']==[]
        assert recommend(model,info)==b['skills'] and recommend(model,dict(info,eligible=False))==[]
        assert recommend(model,dict(info,band='band_bonus'))==[]
    assert stats(test[::2])==s['test']['baseline'] and stats(test[1::2])==s['test']['model']
    for bad in [['tier4','rush'],['tier4','adaptive'],['pairs','pairs']]:
        try:compile_skills(book,bad)
        except ValueError:pass
        else:raise AssertionError('incompatible plan')
    old=deepcopy(book)
    old['skills'][0]['sources']=['old']
    try:compile_skills(old,[old['skills'][0]['id']])
    except ValueError:pass
    else:raise AssertionError('prior-season effect')
    print('N'+str(n),len(train),'训练局，',len(val),'验证局，',len(test)//2,'对新开局。主线',s['test']['baseline']['win'],'→',s['test']['model']['win'],'，起转',s['test']['model']['started'])
    return dict(mode=book['scope'],train=len(train),validation=len(val),test=len(test),attempts=len(train)+len(val)+len(test),model=s['model'])

def alpha():
    from hashlib import sha256
    folder=BASE_OUT/'n20/alpha'
    h=sha256(BOOK.read_bytes()+(ROOT/'tools/train-tutorial-alpha.mjs').read_bytes()).hexdigest()
    seen=set()
    out={}
    for key,n in [('train',16),('valid',24)]:
        rows=[read(folder/f'{key}-{j}.json') for j in range(n)]
        for r in rows:
            assert r['mode']=='mode_single_20' and r['hash']==h and r['offline'] and r['deviceInputs']==0
            assert r['seed'] not in seen
            seen.add(r['seed'])
            assert all(a['opening']==r['out']['base']['opening'] for a in r['out'].values())
            assert all(len({e['round'] for e in a['changes']})==len(a['changes']) for a in r['out'].values())
        def score(k):
            y=[r['out'][k] for r in rows]
            return dict(episodes=n,win=sum(int(a['win']) for a in y),both=sum(a['both'] for a in y),
                changed=sum(bool(a['changes']) for a in y),windows=sum(a['window'] for a in y),
                peakMiracle=max(a['peakM'] for a in y),peakInvest=max(a['peakI'] for a in y))
        out[key]={k:score(k) for k in rows[0]['out']}
    print('N20 复奏独立验证',out['valid']['base']['episodes'],'对。双通',out['valid']['base']['both'],'→',out['valid']['cloud']['both'])
    return out

def retain():
    from hashlib import sha256
    folder=BASE_OUT/'n20/retain'
    h=sha256((ROOT/'tools/train-tutorial-retain.mjs').read_bytes()+BOOK.read_bytes()).hexdigest()
    seen=set()
    out={}
    for key,n in [('train',16),('valid',24)]:
        rows=[read(folder/f'{key}-{j}.json') for j in range(n)]
        for row in rows:
            assert row['hash']==h and row['mode']=='mode_single_20' and row['offline'] and row['deviceInputs']==0
            assert row['seed'] not in seen
            seen.add(row['seed'])
            for result in row['out'].values():
                assert result['opening']==row['out']['base']['opening']
                actions=[(e['r'],e['kind']) for e in result['changes']]
                assert len(set(actions))==len(actions)
        def score(k):
            y=[row['out'][k] for row in rows]
            return dict(episodes=n,win=sum(int(a['win']) for a in y),both=sum(a['both'] for a in y),
                changed=sum(bool(a['changes']) for a in y),windows=sum(a['window'] for a in y),
                overlapGames=sum(a['overlap']>0 for a in y),threeInvestors=sum(a['maxI']>=3 for a in y),
                peakMiracle=max(a['peakM'] for a in y),peakInvest=max(a['peakI'] for a in y),
                gained=sum(a['win'] and not r['out']['base']['win'] for a,r in zip(y,rows)),
                lost=sum(not a['win'] and r['out']['base']['win'] for a,r in zip(y,rows)))
        out[key]={k:score(k) for k in rows[0]['out']}
    name=next(k for k in out['valid'] if k!='base')
    print('N20 补齐成员验证',out['valid'][name]['episodes'],'对。主线',out['valid']['base']['win'],'→',out['valid'][name]['win'])
    return out

def main():
    assert not read(BOOK.with_name('sources.json'))['canDriveActions']
    s=solo(20,BASE_OUT/'n20')
    low=solo(10,BASE_OUT)
    a=alpha()
    j=read(BASE_OUT/'card-summary.json')
    model=read(BASE_OUT/'card-model.json')
    assert model['book']==digest(BOOK) and len(j['perStyle'])==13
    assert model['scope']=='mode_multi_abyss' and model['band']=='band_bonus'
    assert all(r['seed'] not in model['trainSeeds'] and r['use']==gate(r['features'],model) for r in j['rows'])
    assert not gate(dict(late_clock=1),model) and not gate(dict(late_clock=0,tight_hand=1),model)
    l=read(BASE_OUT/'n20/lineup-summary.json')
    lm=read(BASE_OUT/'n20/lineup-model.json')
    assert lm['book']==digest(BOOK) and lm['mode']=='mode_single_20' and len(lm['includes'])==13
    assert l['validation']==len({r['seed'] for r in l['rows']})==156
    assert all(not item['deployed'] and not item['deviceInputs'] and not item['verifiedLive'] for item in (j,model,l,lm))
    print('N20 十三个流派的历史对照',l['validation'],'局。主线',l['base']['win'],'→',l['model']['win'])
    print('四人终极模拟历史对照',j['holdout'],'局。主线',j['base']['win'],'→',j['model']['win'],'，丢失原胜局',j['lostWins'])
    save(BASE_OUT/'verified.json',dict(offline=True,verifiedLive=False,deployed=False,deviceInputs=0,
         n20=s,n10=low,alpha=a,retain=retain(),cardModel=digest(BASE_OUT/'card-model.json'),
         lineupModel=digest(BASE_OUT/'n20/lineup-model.json'),sources=read(BOOK.with_name('sources.json'))['counts']))
    print('训练记录与权重复核通过。候选未发布到客户端。')

if __name__=='__main__':main()
