import {test} from 'node:test';
import assert from 'node:assert/strict';
import {Worker} from 'node:worker_threads';
import {createForward} from '../lib/brick-econ-client.mjs';

function setup(){
  const buffer=new SharedArrayBuffer(160*1024),signal=new Int32Array(new SharedArrayBuffer(4));
  const state=new Int32Array(buffer,0,1),forward=createForward(buffer,signal,7);
  return {buffer,signal,state,forward};
}
function inputs(t=2,k=3){
  const ti=Int16Array.from({length:t*12},(_,i)=>i+1);
  const tf=Float32Array.from({length:t*32},(_,i)=>-i/4);
  const ptr=Array.from({length:k},(_,i)=>[i%t,-1]);
  const cands=ptr.map((_,i)=>({t:2,A:13+i,B:2,I:9,Y:1,dyn:Float32Array.from({length:92},(_,j)=>i+j/8)}));
  return [{dynW:92,pool:null},ti,tf,ptr,cands,null];
}
const noCpu=()=>assert.fail('unexpected CPU fallback');

test('worker sends little-endian token and candidate data and copies the broker response',async t=>{
  const {buffer,signal,state,forward}=setup();
  const worker=new Worker(`
    const {workerData:{buffer,signal}}=require('node:worker_threads');
    const state=new Int32Array(buffer,0,1);
    const bytes=new DataView(buffer);
    let valid=false;
    try{
      Atomics.wait(signal,0,0,5000);
      valid=Atomics.load(state,0)===1&&Atomics.load(signal,0)===1&&
        bytes.getUint32(4,true)===8+2*152+3*384&&bytes.getUint32(8,true)===2&&bytes.getUint32(12,true)===3;
      for(let i=0;i<24;i++)valid&&=bytes.getInt16(16+2*i,true)===i+1;
      for(let i=0;i<64;i++)valid&&=bytes.getFloat32(64+4*i,true)===-i/4;
      for(let i=0;i<3;i++){
        const start=320+384*i;
        valid&&=[2,13+i,2,9,1,i%2,-1,0].every((v,j)=>bytes.getInt16(start+j*2,true)===v);
        for(let j=0;j<92;j++)valid&&=bytes.getFloat32(start+16+4*j,true)===i+j/8;
      }
      new Float32Array(buffer,8,4).set([.75,-3,1,4]);
    }finally{
      Atomics.store(state,0,valid?2:-1);
      Atomics.notify(state,0,1);
    }
  `,{eval:true,workerData:{buffer,signal}});
  t.after(()=>worker.terminate());
  const out=forward(noCpu,...inputs());
  assert.equal(Atomics.load(state,0),0);
  new Float32Array(buffer).fill(0);
  assert.deepEqual(out,{value:.75,logits:new Float32Array([-3,1,4])});
  assert.equal(forward.stats.calls,1);
  assert.equal(forward.stats.fallbacks,0);
  assert.ok(forward.stats.waitMs>=0);
});

test('unsupported inputs use CPU untouched without publishing a request',()=>{
  const {forward,state,signal}=setup();
  for(const args of [inputs(0,0),inputs(257),inputs(1,257),[{dynW:92,pool:{}},...inputs().slice(1)],
    [{dynW:48},...inputs().slice(1)]]){
    assert.equal(forward((...actual)=>{
      actual.forEach((v,i)=>assert.equal(v,args[i]));
      return 'cpu';
    },...args),'cpu');
  }
  assert.equal(Atomics.load(state,0),0);
  assert.equal(Atomics.load(signal,0),0);
  assert.deepEqual(forward.stats,{calls:5,fallbacks:5,close:0,waitMs:0});
});

test('narrow or tied best scores re-run on CPU after releasing the slot, including negative scores',t=>{
  const {forward,buffer,state}=setup();
  let result;
  t.mock.method(Atomics,'wait',()=>{
    new Float32Array(buffer,8).set(result);
    Atomics.store(state,0,2);
    return 'ok';
  });
  const args=inputs();
  const cpu=(...actual)=>{
    actual.forEach((v,i)=>assert.equal(v,args[i]));
    assert.equal(Atomics.load(state,0),0);
    return 'cpu';
  };
  for(result of [[0,-1,-7,-1.01],[0,1,1,0]])assert.equal(forward(cpu,...args),'cpu');
  result=[1,3,3,8];
  assert.equal(forward(noCpu,...args).value,1);
  result=[1,-4];
  assert.equal(forward(noCpu,...inputs(1,1)).logits[0],-4);
  result=[0,...Array.from({length:256},(_,i)=>i)];
  assert.equal(forward(noCpu,...inputs(256,256)).logits[255],255);
  assert.equal(forward.stats.close,2);
  assert.equal(forward.stats.fallbacks,2);
  assert.equal(forward.stats.calls,5);
});

test('invalid results and broker failure or timeout stop the current run',t=>{
  const {forward,buffer,state}=setup();
  let result;
  t.mock.method(Atomics,'wait',(_,i,v,timeout)=>{
    assert.ok(timeout>0&&timeout<=60000);
    if(!result)return 'timed-out';
    new Float32Array(buffer,8).set(result);
    Atomics.store(state,0,result.length?2:-1);
    return 'ok';
  });
  for(result of [[NaN,1,2,3],[0,1,Infinity,3]]){
    assert.throws(()=>forward(noCpu,...inputs()),/线程 7 .*无效/);
    assert.equal(Atomics.load(state,0),0);
  }
  result=[];
  assert.throws(()=>forward(noCpu,...inputs()),/服务返回失败/);
  assert.equal(Atomics.load(state,0),-1);
  Atomics.store(state,0,0);
  result=null;
  assert.throws(()=>forward(noCpu,...inputs()),/超时/);
});
