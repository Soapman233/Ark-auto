import {parentPort,workerData} from 'node:worker_threads';
import assert from 'node:assert/strict';
import {nativeSimulator} from './desktop-onnx.mjs';
import {required} from './preset-policy.mjs';
import {sequence} from './relay-sequence.mjs';
const {gpu,buffer,policy,model}=workerData;
const create=policy?(await import('./'+policy+'.mjs')).create:probe;
const sim=await nativeSimulator({gpu,required,create:(...args)=>create(...args,model,scoreLineup)},buffer);
const {scoreLineup}=await import('../.runtime/alpha/training/econ/score7.mjs');
function probe(s,k,changes,rounds){
  const control=sequence(s,'base',changes,rounds);
  return {...control,layout(m,ps){
    control.layout(m,ps);
    const names=pieces=>[...pieces].filter(q=>q?.kind==='chess').map(p=>ps.gd.chess(p.id).name);
    const v=scoreLineup(ps.gd,ps,{round:m.round,enemies:15,bossId:m.bossId,breakdown:false});
    Object.assign(rounds.at(-1),{field:names(ps.board.values()),hand:names(ps.hand),score:v.total});
  }};
}
parentPort.on('message',async ({key,style,phase,first,variants})=>{
  for(let seed=first;seed<first+250;seed++){
    if(!sim.eligible(style,seed))continue;
    const prev={...sim.stats};
    const out=await sim.paired(style,seed,variants);
    const stats=Object.fromEntries(Object.entries(sim.stats).map(([k,v])=>[k,v-prev[k]]));
    assert.ok(stats.calls>0);
    parentPort.postMessage({key,phase,id:style.id,seed,out,stats});
    return;
  }
  throw Error('缺少可用开局 '+first);
});
parentPort.postMessage('ready');
