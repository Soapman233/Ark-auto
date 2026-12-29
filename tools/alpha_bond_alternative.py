"""Follow-up on the same development cases, with a masked removal instead of a forced end."""
import json
import subprocess
from hashlib import sha256
from alpha_bond_keep import OUT as KEEP, driver, read, require, OLD

OUT = KEEP.parent/'alternative'


def render():
    src=driver()
    edits=[
        ('assessment085/keep','assessment085/alternative'),
        ('const sources=[',"const sources=['tools/joint_bond_alternative.mjs',"),
        ("if(retention&&arm==='candidate'){","if(retention){"),
        ("i=retention.index;", """const next=alternative(cands,logits,retention.index,+left.toFixed(3),reserve,policy.costs,index=>{
          const test=applyQuote(ps,cands,index,!!cfg.isBoss,+left.toFixed(3),disabled);
          const checked=applyPending(capturePending(ps),cands,test.index,test.quote,+left.toFixed(3),reserve,ps.deployCount);
          return {index:checked.index,quote:test.quote,pending:checked.pending};
        });
        i=next.index;actualQuote=next.quote;actualPending=next.pending;"""),
        ("else if(cmd==='--candidate'&&!arg)await execute('candidate',official);",""),
        ("else if(cmd==='--report'&&!arg)report();",""),
    ]
    for before,after in edits:
        require(src.count(before)==1,"Unexpected source: "+before)
        src=src.replace(before,after)
    return "import {alternative} from '../../../../tools/joint_bond_alternative.mjs';\n"+src


def run():
    OUT.mkdir(exist_ok=True,parents=True)
    script=OUT/'alternative.mjs'
    code=render().encode()
    if not script.exists():
        with script.open('xb') as f:
            f.write(code)
    require(script.read_bytes()==code,"Changed comparison")
    for cmd in ('--register','--baseline'):
        subprocess.run(['node',str(script),cmd],check=True)
    plans=[read(p/'plan.json') for p in (KEEP,OUT)]
    require(plans[0]['jobs']==plans[1]['jobs'] and plans[0]['replay']==plans[1]['replay']==list(OLD),"Different jobs")
    runs=[KEEP/'baseline',KEEP/'candidate',OUT/'baseline']
    tables=[read(p/'completed.json') for p in runs]
    rows=[]
    for j in plans[0]['jobs']:
        i=j['index']
        files=[p/f"{i:02}.json" for p in runs]
        for p,t in zip(files,tables):
            require(sha256(p.read_bytes()).hexdigest()==t['files'][i], "Unverified file")
        data=[read(p) for p in files]
        for r in data:
            require(r['index']==i and r['result']['verified'] and not r['result']['overBudget']
                    and not r['result']['unsupportedLinks'] and all(r[k]==data[0][k] for k in ('seed','opening','loaded')),
                    "Incompatible arm")
        base,_,trial=data
        first=next((n for n,s in enumerate(base['trace']) if s['retention']),None)
        if first is None:
            require(all(base[k]==trial[k] for k in ('trace','result','rounds')),"Unrelated change")
        else:
            require(base['trace'][:first]==trial['trace'][:first] and
                    base['trace'][first]['retention']==trial['trace'][first]['retention'],"Changed prefix")
        changes=[]
        for n,s in enumerate(trial['trace']):
            if not (g:=s['retention']):
                continue
            require(s['options'][g['original']]==dict(kind='sell',uid=g['target']) and
                    s['selected']==s['options'][s['selectedIndex']] and
                    s['selected']['kind'] in ('buy','refresh','field','level','equip','end') and
                    not s['pending']['veto'] and not (s.get('quote') or {}).get('veto'),"Unexpected action")
            end=next(r for r in trial['rounds'] if r['round']==s['round'])
            changes.append(dict(step=n,round=s['round'],bond=g['bond'],kind=s['selected']['kind'],
                                active=g['bond'] in end['roster']['active']))
        rows.append(dict(index=i,results=[{k:d['result'][k] for k in ('win','alive','hidden','formed')} for d in data],
                         changes=changes))
    totals=[]
    for subset in (rows[:len(OLD)],rows[len(OLD):]):
        totals.append([{k:sum(d['results'][n][k] for d in subset) for k in ('win','hidden','alive','formed')}
                       for n in range(3)])
    out=dict(offline=True,deployable=False,deviceInputs=0,order=['original','end','alternative'],
             regression=len(OLD),reused=True,totals=totals,rows=rows)
    p=OUT/'result.json'
    if not p.exists():
        p.write_text(json.dumps(out,indent=2)+'\n',encoding='utf8')
    require(read(p)==out,'Different result')
    print(totals)


if __name__=='__main__':
    run()
