import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';

const local=p=>fileURLToPath(new URL(p,import.meta.url));
const python=local('../.runtime/training-cuda/'+(process.platform==='win32'?'Scripts/python.exe':'bin/python'));
const stride=160*1024;

// One shared slot per simulation worker. Only the owner writes a request,
// and it waits until the entire response has been copied back. The broker
// collects concurrent decisions without waiting for a slow game to catch up.
export function startEconomy(workers,modelId='alpha_econ'){
  assert.ok(Number.isInteger(workers)&&workers>=1&&workers<=20);
  assert.ok(['alpha_econ','desktop_econ'].includes(modelId),'经济模型标识无效');
  const buffers=Array.from({length:workers},()=>new SharedArrayBuffer(stride));
  const signal=new Int32Array(new SharedArrayBuffer(4));
  const slots=buffers.map(b=>({bytes:Buffer.from(b),flag:new Int32Array(b,0,1)}));
  const args=['-B','-u','-X','utf8',local('brick-econ.py')];
  if(modelId==='desktop_econ')args.push(modelId);
  const child=spawn(python,args,{windowsHide:true,
    stdio:['pipe','pipe','pipe'],env:{...process.env,INFER_DTYPE:'fp32',INFER_GRAPHS:'1',INFER_ENS:''}});
  const ready=Promise.withResolvers(),failure=Promise.withResolvers();
  failure.promise.catch(()=>{});
  let err='',incoming=Buffer.alloc(0),busy=[],expected=0,closing=false,started=false,cursor=0;
  const stats={calls:0,batches:0,maxBatch:0,launchMs:0};
  const start=performance.now();
  const timer=setTimeout(()=>fail(Error('CUDA 经济模型启动超时')),120000);
  function close(){
    if(closing)return;
    closing=true;
    clearTimeout(timer);
    for(const {flag} of slots){Atomics.store(flag,0,-1);Atomics.notify(flag,0);}
    Atomics.add(signal,0,1);Atomics.notify(signal,0);
    child.stdin.end();
    const cleanup=setTimeout(()=>child.kill(),5000);
    cleanup.unref();
    child.once('exit',()=>clearTimeout(cleanup));
  }
  function fail(reason){
    if(closing)return;
    const error=Error('CUDA 经济推理异常 '+reason.message+' '+err.slice(-1100));
    ready.reject(error);failure.reject(error);close();
  }
  async function dispatch(){
    try{
      while(!closing){
        const value=Atomics.load(signal,0);
        for(let i=0;i<slots.length&&busy.length<8;i++){
          const slot=slots[cursor];
          cursor=(cursor+1)%slots.length;
          if(Atomics.load(slot.flag,0)!==1)continue;
          const length=slot.bytes.readUInt32LE(4);
          const t=slot.bytes.readUInt32LE(8),k=slot.bytes.readUInt32LE(12);
          assert.ok(t&&t<=256&&k&&k<=256&&length===8+t*152+k*384&&length<=stride-8);
          busy.push({slot,length,result:(k+1)*4});
          expected+=(k+1)*4;
        }
        if(busy.length){
          const header=Buffer.alloc(4);header.writeUInt32LE(busy.length);
          stats.calls+=busy.length;stats.batches++;stats.maxBatch=Math.max(stats.maxBatch,busy.length);
          child.stdin.write(Buffer.concat([header,...busy.map(({slot,length})=>slot.bytes.subarray(8,8+length))]));
          return;
        }
        const wake=Atomics.waitAsync(signal,0,value,1000);
        if(wake.async)await wake.value;
      }
    }catch(e){fail(e);}
  }
  child.stderr.on('data',buf=>{err=(err+buf).slice(-2200);});
  child.once('error',fail);
  child.stdin.on('error',fail);
  child.stdout.on('error',fail);
  child.once('close',code=>fail(Error('服务退出 '+code)));
  child.stdout.on('data',buf=>{
    if(closing)return;
    incoming=incoming.length?Buffer.concat([incoming,buf]):buf;
    if(!started){
      const end=incoming.indexOf(10);
      if(end<0&&incoming.length<1000)return;
      if(end<0||incoming.subarray(0,end).toString().trim()!=='READY')return fail(Error('启动响应无效'));
      clearTimeout(timer);started=true;stats.launchMs=Math.round(performance.now()-start);
      incoming=incoming.subarray(end+1);
      ready.resolve();void dispatch();
      if(!incoming.length)return;
    }
    if(incoming.length<expected)return;
    if(!expected||incoming.length!==expected)return fail(Error('响应长度无效'));
    let offset=0;
    for(const {slot,result} of busy){
      incoming.copy(slot.bytes,8,offset,offset+result);
      offset+=result;
      Atomics.store(slot.flag,0,2);Atomics.notify(slot.flag,0,1);
    }
    busy=[];expected=0;incoming=Buffer.alloc(0);
    void dispatch();
  });
  return {ready:ready.promise,failure:failure.promise,close,stats,options:{buffers,signal,modelId}};
}
