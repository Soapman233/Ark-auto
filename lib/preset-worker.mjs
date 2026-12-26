import {parentPort,workerData} from 'node:worker_threads';
import assert from 'node:assert/strict';
import {simulator} from './native-style-sim.mjs';
import {policy,required} from './preset-policy.mjs';
import {windowFor} from './preset-fit.mjs';

const {gpu,replica,phase,weights}=workerData;
const sim=await simulator({gpu,required,create:(...args)=>policy(...args,weights)});
const variants={probe:['raw','desktop','guided'],train:['desktop','guided'],valid:['raw','desktop','learned']}[phase];
assert.ok(variants);
// Slots own disjoint seed intervals, independent of worker count and timing.
parentPort.on('message',async job=>{
  const {style,index,slot}=job;
  const first=windowFor(index,phase,replica)+slot*250;
  for(let seed=first;seed<first+250;seed++){
    if(!sim.eligible(style,seed))continue;
    const out=await sim.paired(style,seed,variants);
    if(out.learned&&!out.learned.overrides){
      const {first:_,...observed}=out.learned;
      const {first:__,...expected}=out.desktop;
      assert.deepEqual(observed,expected,'未干预却改变了结果');
    }
    parentPort.postMessage({id:style.id,phase,seed,skipped:seed-first,slot,out});
    return;
  }
  throw Error('未找到完整卡池 '+style.id+' '+first);
});
parentPort.postMessage('ready');
