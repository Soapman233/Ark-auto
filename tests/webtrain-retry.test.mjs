import {test} from 'node:test';
import assert from 'node:assert/strict';
import {sampleWithRetry} from '../lib/webtrain-retry.mjs';

const failure=Error('模型运行异常，停止对比。gen r4: gen: {"error":"http: Error: connect ENOBUFS 127.0.0.1:59681 - Local (undefined:undefined)"}');
function fixture(){
  const reports=[];
  return {jobs:[1,2,3,4].map(seed=>({seed})),workers:8,services:2,done:new Map(),paused:()=>false,
    report:r=>reports.push(r),reports};
}

test('a local placement error retries only uncommitted jobs, even after out-of-order writes',async()=>{
  const cfg=fixture(),runs=[];
  let elapsed=0;
  const result=await sampleWithRetry(cfg,async(jobs,workers,services)=>{
    runs.push([jobs.map(j=>j.seed),workers,services]);
    if(runs.length===1){
      cfg.done.set(3,{}).set(1,{});
      throw failure;
    }
    if(runs.length===2){
      cfg.done.set(4,{});
      throw Error('模型运行异常，停止对比。gen r12: gen: {"error":"http: Error: socket hang up"}');
    }
    return {paused:false};
  },ms=>{elapsed+=ms;});
  assert.deepEqual(result,{paused:false});
  assert.deepEqual(runs,[[[1,2,3,4],8,2],[[2,4],4,2],[[2],2,2]]);
  assert.deepEqual(cfg.reports.map(r=>[r.code,r.remaining]),[['ENOBUFS',2],['socket hang up',1]]);
  assert.equal(elapsed,40000);
  assert.equal(cfg.workers,8);
});

test('persistent local connection failures exhaust three backoffs and preserve the last error',async()=>{
  const cfg=fixture();
  let runs=0,elapsed=0;
  const last=Error(failure.message);
  await assert.rejects(sampleWithRetry(cfg,()=>{throw ++runs===4?last:failure;},ms=>{elapsed+=ms;}),e=>e===last);
  assert.equal(runs,4);
  assert.equal(elapsed,130000);
  assert.deepEqual(cfg.reports.map(r=>[r.seconds,r.workers,r.services]),[[10,4,2],[30,2,2],[90,1,1]]);
});

test('pause interrupts backoff promptly and leaves completed entries intact',async()=>{
  const cfg=fixture();
  let elapsed=0;
  cfg.paused=()=>elapsed>0;
  const result=await sampleWithRetry(cfg,()=>{
    cfg.done.set(2,{});
    throw failure;
  },ms=>{elapsed+=ms;});
  assert.deepEqual(result,{paused:true});
  assert.equal(elapsed,250);
  assert.equal(cfg.reports.length,1);
  assert.ok(cfg.done.has(2));
});

test('a bad prediction, write error or unrelated network failure is never retried',async()=>{
  for(const e of [Error('模型运行异常，停止对比。gen r4: gen: {"error":"bad output"}'),
    Error('write ENOBUFS'),Error(failure.message.replace('127.0.0.1','203.0.113.1'))]){
    const cfg=fixture();
    await assert.rejects(sampleWithRetry(cfg,()=>{throw e;},assert.fail),err=>err===e);
    assert.equal(cfg.reports.length,0);
  }
});
