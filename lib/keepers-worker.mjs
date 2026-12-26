import {parentPort,workerData} from 'node:worker_threads';
import assert from 'node:assert/strict';
import {simulator} from './native-style-sim.mjs';
import {required} from './preset-policy.mjs';
import {keepers} from './keepers.mjs';

const {model,gpu}=workerData;
const sim=await simulator({gpu,required,create:(...args)=>keepers(...args,model,workerData.guarded,workerData.once)});
parentPort.on('message',async ({phase,style,slot,first})=>{
  for(let seed=first;seed<first+300;seed++){
    if(!sim.eligible(style,seed))continue;
    const out=await sim.paired(style,seed,phase==='train'?['base','full']:['base','full','learned']);
    for(const row of Object.values(out)){
      assert.equal(row.counters.clear,row.counters.pairs);
      if(workerData.guarded)assert.ok(row.changes.length<=5&&row.counters.clear<=1);
      if(workerData.once)assert.ok(row.counters.protect<=1);
      for(const [index,a] of row.changes.entries()){
        if(a.kind!=='clear')continue;
        const b=row.changes[index+1];
        assert.ok(b?.afterClear&&b.uid===a.uid&&a.r===b.r&&b.step===a.step+1);
      }
      assert.ok(!row.changes.some(c=>['link','skipOffer'].includes(c.to)));
    }
    if(out.learned){
      assert.deepEqual(out.full.first,out.learned.first);
      const ref=out.learned.changes.length?out.full:out.base;
      for(const k of ['rounds','changes','bonds','win','both','target'])assert.deepEqual(out.learned[k],ref[k],k);
      for(const k of ['counters','drops','decisions'])assert.deepEqual(out.learned[k],ref[k],k);
    }
    parentPort.postMessage({phase,id:style.id,slot,seed,out});
    return;
  }
  throw Error('没有可入池开局 '+style.id+' '+first);
});
parentPort.postMessage('ready');
