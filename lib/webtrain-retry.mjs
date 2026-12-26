import {setTimeout as sleep} from 'node:timers/promises';

// Only transport failures from the local placement helper are recoverable.
// Never reinterpret a rejected prediction, assertion or storage error.
function transportCode(error){
  const payload=/^模型运行异常，停止对比。gen r\d+: gen: (.+)$/.exec(error?.message)?.[1];
  if(!payload)return;
  let reason;
  try{reason=JSON.parse(payload)?.error;}catch{return;}
  if(typeof reason!=='string')return;
  return /^http: Error: connect (ENOBUFS|EADDRINUSE|EADDRNOTAVAIL|ECONNREFUSED|ETIMEDOUT) 127\.0\.0\.1:\d+(?: - Local \([^)]*\))?$/.exec(reason)?.[1]
    ?? /^http: Error: (?:read |write )?(ECONNRESET|EPIPE|socket hang up)$/.exec(reason)?.[1];
}

const delays=[10,30,90];
export async function sampleWithRetry({jobs,done,workers,services,paused,report},sample,wait=sleep){
  for(let attempt=0;;attempt++){
    if(paused())return {paused:true};
    try{return await sample(jobs,workers,services);}
    catch(error){
      const code=transportCode(error);
      if(!code||attempt>=delays.length)throw error;
      // The failed pool has closed. Entries reach done only after an atomic
      // write, and parallel workers can finish in any order.
      jobs=jobs.filter(j=>!done.has(j.seed));
      if(!jobs.length)throw error;
      workers=Math.max(1,Math.floor(workers/2));
      services=Math.min(workers,services);
      const seconds=delays[attempt];
      report({code,attempt:attempt+1,seconds,workers,services,remaining:jobs.length});
      for(let ms=0;ms<seconds*1000;ms+=250){
        if(paused())return {paused:true};
        await wait(250);
      }
    }
  }
}
