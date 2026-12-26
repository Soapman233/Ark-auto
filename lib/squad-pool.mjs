import assert from 'node:assert/strict';
import {Worker} from 'node:worker_threads';
import {startEconomy} from './brick-gpu.mjs';
import {placementHost} from './desktop-onnx.mjs';

export async function pool(jobs,options,onRow){
  if(!jobs.length)return;
  const n=Math.min(options.workers??8,jobs.length);
  const gpu=startEconomy(n,'desktop_econ'),workers=[],hosts=[];
  let next=0;
  try{
    await gpu.ready;
    const g=gpu.options;
    const tasks=Array.from({length:n},(_,index)=>new Promise((ok,fail)=>{
      const host=placementHost();
      hosts.push(host);
      const w=new Worker(new URL('./squad-worker.mjs',import.meta.url),{workerData:{...options,
        buffer:host.buffer,gpu:{index,modelId:g.modelId,signal:g.signal,buffer:g.buffers[index]}}});
      workers.push(w);
      let j,done=false;
      w.on('error',fail);
      w.on('exit',code=>{if(!done)fail(Error('线程中断 '+code));});
      w.on('message',v=>{
        try{
          if(v.placement)return host.post(v.placement);
          if(v!=='ready'){
            assert.equal(v.key,j.key);
            onRow(v);
          }
          if(next===jobs.length){done=true;ok();return;}
          j=jobs[next++];
          w.postMessage(j);
        }catch(e){fail(e);}
      });
    }));
    await Promise.race([Promise.all(tasks),gpu.failure]);
  }finally{
    gpu.close();
    for(const h of hosts)h.close();
    await Promise.all(workers.map(w=>w.terminate()));
  }
}
