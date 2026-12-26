import assert from 'node:assert/strict';
import {test} from 'node:test';
import {sampleBatch} from '../lib/seven-pool.mjs';
import {sampleQueue} from '../lib/webtrain-queue.mjs';

// Keep the same shared-counter protocol as playBatch, without a game engine,
// a model, a Python process or an open network port.
const entry=new URL('data:text/javascript,'+encodeURIComponent(`
  import {workerData,parentPort} from 'node:worker_threads';
  const {queue,seeds,fast,placementPort,options:{marker,bad}}=workerData;
  const next=new Int32Array(queue);
  for(;;){
    const index=Atomics.add(next,0,1);
    if(index>=seeds.length)break;
    if(marker){
      Atomics.add(new Int32Array(marker),0,1);
      // This job can only finish after the controller has closed the queue.
      const deadline=Date.now()+5000;
      while(Atomics.load(next,0)<seeds.length){
        if(Date.now()>=deadline)throw Error('queue did not close');
        Atomics.wait(next,0,Atomics.load(next,0),10);
      }
    }
    if(bad==='throw')throw Error('worker broke');
    if(bad==='exit')process.exit(0);
    if(bad==='skip')break;
    const outcome={seed:seeds[index].seed,fast,placementPort};
    if(bad==='wrong')outcome.seed+=1;
    parentPort.postMessage({index:bad==='invalid'?-1:index,outcome});
    if(bad==='duplicate')parentPort.postMessage({index,outcome});
  }
  parentPort.postMessage('done');
`));

const jobs=Array.from({length:16},(_,i)=>({seed:i+100}));
function services(){
  const opened=[],closed=[];
  return {
    start(){
      const id=opened.push(opened.length);
      return {ready:Promise.resolve(id),close:()=>closed.push(id)};
    },
    verify(n){assert.equal(opened.length,n);assert.deepEqual(closed,opened.map(i=>i+1));}
  };
}
test('empty queues and immediate pauses do not start placement servers',async()=>{
  assert.deepEqual(await sampleBatch(null,[],2,null),{completed:0,load:[]});
  assert.deepEqual(await sampleQueue(null,[],2,null),{completed:0,load:[],paused:false,startupMs:0});
  const s=services();
  assert.deepEqual(await sampleQueue(entry,jobs,2,null,{}, {shouldPause:()=>true},s.start),
    {completed:0,load:[0,0],paused:true,startupMs:0});
  s.verify(0);
});
test('pause during placement startup closes pending services without dispatch',async()=>{
  const s=services();
  let pending=false;
  const start=()=>{
    pending=true;
    return {...s.start(),ready:new Promise(()=>{})};
  };
  const stats=await sampleQueue(entry,jobs,2,null,{}, {services:2,shouldPause:()=>pending},start);
  assert.equal(stats.completed,0);
  assert.ok(stats.paused);
  s.verify(2);
});
test('workers return complete unique jobs with requested settings',async()=>{
  const s=services(),seen=[];
  const stat=await sampleQueue(entry,jobs,4,(pair,i)=>{
    assert.equal(pair.seed,jobs[i].seed);
    assert.equal(pair.fast,true);
    assert.ok([1,2].includes(pair.placementPort));
    seen.push(i);
  },{},{services:2,fast:true},s.start);
  assert.equal(stat.completed,jobs.length);
  assert.equal(stat.load.reduce((a,b)=>a+b),stat.completed);
  assert.equal(new Set(seen).size,jobs.length);
  assert.equal(stat.paused,false);
  s.verify(2);
});
test('an idle poll stops new claims, drains both in-flight jobs, then resumes the suffix',async()=>{
  const s=services(),seen=[],marker=new SharedArrayBuffer(4);
  const write=pair=>seen.push(pair.seed);
  const shouldPause=()=>Atomics.load(new Int32Array(marker),0)===2;
  const stat=await sampleQueue(entry,jobs,2,write,{marker},{shouldPause},s.start);
  assert.equal(stat.completed,2);
  assert.equal(stat.paused,true);
  assert.deepEqual(stat.load,[1,1]);
  await sampleQueue(entry,jobs.slice(stat.completed),2,write,{},{},s.start);
  assert.deepEqual(seen.sort((a,b)=>a-b),jobs.map(j=>j.seed));
  s.verify(2);
});
test('failure during a poll, write or service startup tears down the pool',async()=>{
  const marker=new SharedArrayBuffer(4),s=services();
  const shouldPause=()=>{if(Atomics.load(new Int32Array(marker),0))throw Error('poll broke');};
  await assert.rejects(sampleQueue(entry,jobs,1,()=>{},{marker},{shouldPause},s.start),/poll broke/);
  await assert.rejects(sampleQueue(entry,jobs,2,()=>{throw Error('write broke');},{},{},s.start),/write broke/);
  const start=()=>({...s.start(),ready:Promise.reject(Error('startup broke'))});
  await assert.rejects(sampleQueue(entry,jobs,2,()=>{},{},{},start),/startup broke/);
  s.verify(3);
});
test('invalid or incomplete worker replies are rejected, even on pause',async()=>{
  const s=services();
  const cases={wrong:/种子/,invalid:/序号/,duplicate:/重复/,exit:/提前退出/,throw:/worker broke/,skip:/采样不完整/};
  for(const [bad,pattern] of Object.entries(cases)){
    const marker=bad==='skip'?new SharedArrayBuffer(4):null;
    const shouldPause=()=>marker&&Atomics.load(new Int32Array(marker),0)>0;
    await assert.rejects(sampleQueue(entry,jobs,1,()=>{},{bad,marker},{shouldPause},s.start),pattern);
  }
  s.verify(Object.keys(cases).length);
});
