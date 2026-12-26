// Validate the passive reference hooks against direct simulation without any adapter interception.
import assert from 'node:assert/strict';
import {workerData,parentPort,isMainThread} from 'node:worker_threads';
import {get,put,benchmark} from '../lib/eleven-store.mjs';
import {sampleBatch} from '../lib/seven-pool.mjs';
if(isMainThread){
  const seeds=benchmark.filter((_,i)=>i%20===0);
  await sampleBatch(import.meta.url,seeds,8,(raw,i)=>{
    const seed=seeds[i],{court,gains,...ref}=get('alpha/'+seed);
    assert.deepEqual(raw,ref,'直接运行 AlphaArk 与只读记录不一致 '+seed);
  },{},{services:1,fast:false});
  put('reference-check',{identical:true,seeds});
  console.log('unmodified direct engine',seeds.length,'identical');
}else{
  const {simulate}=await import('../lib/sim.mjs');
  const queue=new Int32Array(workerData.queue);
  for(;;){
    const index=Atomics.add(queue,0,1);
    if(index>=workerData.seeds.length)break;
    const seed=workerData.seeds[index];
    const outcome=await simulate({level:20,target:'total'},{id:'alpha_full',seed,phase:'alpha'});
    parentPort.postMessage({index,outcome});
  }
  parentPort.postMessage('done');
}