// Historical regression case only. No results from this replay feed training.
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync} from 'node:fs';
import {simulator} from '../lib/native-style-sim.mjs';
import {desktopPick,required} from '../lib/preset-policy.mjs';
import {sequence} from '../lib/relay-sequence.mjs';
import {keepers} from '../lib/keepers.mjs';
const dir=new URL('../runs/desktop-lab/keepers-3/',import.meta.url);
const read=f=>JSON.parse(readFileSync(new URL(f,dir),'utf8'));
const style=read('../../../client/data/styles.json').find(s=>s.id==='court');
const model=read('model.json');
const history=read('../lineup-1/court-review.json').rows.find(r=>r.trial);
assert.equal(history.seed,1880601252);
assert.ok(!model.training.sourceSeeds.includes(history.seed));
const sim=await simulator({required,create(s,variant,changes,rounds){
  if(['base','learned'].includes(variant))return keepers(s,variant,changes,rounds,model,true,true);
  const logger=sequence(s,'base',[],rounds,null);
  const sold=new Set(),trace=[];
  let used=false,round=0,tracked=null;
  function pick(m,ps,cands,logits,best){
    if(round!==m.round){round=m.round;used=false;sold.clear();}
    const current=used?best:desktopPick(s,ps,cands,best,sold);
    let i=current;
    const a=cands[i].act;
    if(['sell','bench'].includes(a.kind)){
      const loc=ps.find(a.uid),p=loc?.piece;
      if(p?.kind==='chess'&&ps.gd.chess(p.id).name==='Mon3tr'){
        const field=cands.findIndex(c=>c.act.kind==='field'&&c.act.uid===a.uid);
        if(!tracked&&field>=0&&loc.area==='hand'&&a.kind==='sell'){
          i=field;
          tracked={uid:a.uid,r:round};
        }else if(a.uid===tracked?.uid&&variant!=='deploy'&&changes.filter(c=>c.round===round).length<7&&
          round<=tracked.r+Number(variant==='twoRounds')){
          const choices=[];
          for(const [j,{act:b}] of cands.entries()){
            if(b.kind==='end'&&ps.deployCount===ps.deployCap&&ps.funds<4||
              b.kind==='equip'||b.kind==='field'||b.kind==='level'||
              b.kind==='refresh'&&ps.shop.freeRefreshes>0&&!ps.shop.frozen||
              b.kind==='buy'&&ps.hand.includes(null)&&ps.shop.slots[b.idx]?.kind==='chess'&&
                !sold.has(ps.gd.baseIdOf(ps.shop.slots[b.idx].id)))
              choices.push(j);
          }
          i=choices.sort((x,y)=>logits[y]-logits[x])[0]??i;
        }
        const record={round,uid:a.uid,area:loc.area,funds:ps.funds,from:a.kind,to:cands[i].act.kind,
          free:ps.deployCap-ps.deployCount,alternatives:[...new Set(cands.map(c=>c.act.kind))]};
        trace.push(record);
        if(i!==current)changes.push(record);
      }
    }
    const action=cands[i].act;
    if(action.kind==='sell'){
      const p=ps.find(action.uid)?.piece;
      if(p?.kind==='chess')sold.add(ps.gd.baseIdOf(p.id));
    }
    if(action.kind==='buy'&&i!==best)used=true;
    return i;
  }
  return {...logger,pick,metrics:()=>({...logger.metrics(),trace})};
}});
const out=await sim.paired(style,history.seed,['base','learned','deploy','retain','twoRounds']);
assert.equal(out.base.both,history.original.both);
assert.equal(out.base.target,history.original.target);
const summary={};
for(const [key,v] of Object.entries(out)){
  const held=v.rounds.filter(r=>r.members.includes('Mon3tr')).map(r=>r.r);
  summary[key]={win:v.win,both:v.both,target:v.target,held,formed:v.formedRounds,changes:v.changes.length};
}
for(const key of ['deploy','retain','twoRounds']){
  const first=out[key].trace[0],ref=history.trial.action;
  assert.ok(first.uid===ref.uid&&first.round===ref.r&&first.funds===ref.funds&&first.to==='field');
}
const record={seed:history.seed,diagnosticOnly:true,summary,out};
writeFileSync(new URL('historical-'+history.seed+'.json',dir),JSON.stringify(record)+'\n');
console.log(JSON.stringify(summary));
