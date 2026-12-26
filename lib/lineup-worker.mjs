import {parentPort,workerData} from 'node:worker_threads';
import assert from 'node:assert/strict';
import {simulator} from './native-style-sim.mjs';
import {required} from './preset-policy.mjs';
import {createPolicy,stages,wants} from './lineup-policy.mjs';

const {gpu,models}=workerData;
let events,requested;
const sim=await simulator({gpu,required:s=>s.openPool?[s.main]:required(s),
  create:(_, ...args)=>createPolicy(requested,...args,models,observed=>{events=observed;})});

function* branches(phase){
  yield 'base';
  if(phase!=='test'){
    // No separate trajectory needed if there was no such legal alternative.
    for(const stage of stages)if(events[stage])yield stage;
  }else{
    // Pre-intervention play is identical. If no proposal is accepted there
    // cannot be an intervention later on that path. Reuse the baseline.
    for(const key of ['combo','accepted']){
      if(key==='accepted'&&Object.keys(models.accepted).length===Object.keys(models.combo).length)continue;
      if(Object.entries(events).some(([k,e])=>wants(models[key][k],e)))yield key;
    }
  }
}
parentPort.on('message',async job=>{
  const {style,phase,slot,first,openPool}=job;
  // The extra test stratum requires a playable main but allows missing
  // secondary bonds and cores. Do not change the requested composition.
  requested=style;
  const eligible=openPool?{...style,openPool:true,core:[]}:style;
  for(let seed=first;seed<first+250;seed++){
    if(!sim.eligible(eligible,seed))continue;
    events=null;
    const out=await sim.paired(eligible,seed,branches(phase));
    for(const [stage,event] of Object.entries(events)){
      if(phase==='test')break;
      const b=out[stage];
      assert.deepEqual(b.acted,[stage]);
      assert.deepEqual(b.events[stage],event,'干预前状态或动作发生变化');
      const earlier=v=>v.rounds.filter(r=>r.r<event.r);
      assert.deepEqual(earlier(b),earlier(out.base));
    }
    const links={};
    if(phase==='test'){
      links.combo=out.combo?'combo':'base';
      links.accepted=Object.keys(models.accepted).length===Object.keys(models.combo).length?
        links.combo:out.accepted?'accepted':'base';
    }
    parentPort.postMessage({id:style.id,phase,slot,openPool,seed,skipped:seed-first,links,out});
    return;
  }
  throw Error('未找到合格开局 '+style.id+' '+first);
});
parentPort.postMessage('ready');
