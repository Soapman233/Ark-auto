"""A bounded proxy for the first daily lesson. No data from the page is executable."""
from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from train_tutorial_skills import Pool, sample, BASE_OUT, save, digest, ENV
from statistics import mean

def main():
    daily=ROOT/'training/skills/daily/2026-12-26.json'
    evidence=next(e for e in json.loads(daily.read_bytes())['entries'] if e['bvid']=='BV1ZvSGz6EFR')
    assert evidence['review']=='已审阅' and set(evidence['skillIds'])=={'miracle','helpers'}
    book=json.loads((ROOT/'training/skills/knowledge.json').read_bytes())
    assert any(e['url']==evidence['url'] for e in book['updates'])
    pool=Pool(6)
    try:
        starts,all_seen=sample(pool,84351000,24,'mode_single_20')
        arms={'control':{},'cloud':{'cloud':1.50},'starHelper':{'star':1.35,'silence':1.15}}
        qs=[dict(seed=start['seed'],modeId='mode_single_20',params=dict(freeLimit=40,**p),detail=True)
            for start in starts for p in arms.values()]
        games=pool.run(qs)
    finally:pool.close()
    rows=[]
    for label,r in zip(list(arms)*len(starts),games,strict=True):
        assert r['errors']==0 and r['maxFree']<=40 and r['ready']==r['rounds']
        buys=[a for a in r['log'] if a['action'] in ('buy','pickReward') and a['ok']]
        rows.append(dict(seed=r['seed'],plan=label,rounds=r['history'],passed=r['passed'],peak=r['mira'],
            win=r['win'],started=r['started'],actions=r['actions'],balanceDecreaseAtPurchase=sum(
                a['before']['funds']-a['after']['funds'] for a in buys),
            purchases={n:sum(a['name']==n for a in buys) for n in ('云迹','星源','淬羽赫默')}))
    summary={}
    for label in arms:
        ls=[x for x in rows if x['plan']==label]
        summary[label]=dict(n=len(ls),peakMiracle=round(mean(x['peak'] for x in ls),2),
            passed=round(mean(x['passed'] for x in ls),2),started=sum(x['started'] for x in ls),win=sum(x['win'] for x in ls),
            purchases={n:sum(x['purchases'][n] for x in ls) for n in ls[0]['purchases']})
    save(BASE_OUT/'n20/cloud-study.json',dict(offline=True,deviceInputs=0,deployed=False,verifiedLive=False,source=evidence['url'],
        scope='N20 solo proxy only. Initial pools identical. No forced card draws. Not a test of multiplayer efficiency, caps or charge.',
        environment=digest(ENV),sourceFile=digest(daily),screened=len(all_seen),params=arms,summary=summary,rows=rows))
    print(summary)

if __name__=='__main__':main()
