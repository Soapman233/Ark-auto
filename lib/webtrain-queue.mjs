import {runPool} from './seven-pool.mjs';

// Workers use Atomics.add(counter, 0, 1) to claim each job. Exchanging that
// counter for the batch length both prevents new claims and captures the exact
// prefix we must still receive. Never discard a completed job on pause.
export async function sampleQueue(entry,jobs,workers,onPair,options={},
    {services=1,fast=false,shouldPause=()=>false}={},startService){
  const queue=new SharedArrayBuffer(Int32Array.BYTES_PER_ELEMENT);
  const next=new Int32Array(queue);
  const {promise:failure,reject}=Promise.withResolvers();
  const {promise:pauseStartup,resolve:skipWarmup}=Promise.withResolvers();
  let paused=false,expected=jobs.length;
  function poll(){
    if(!paused&&shouldPause()){
      expected=Math.min(jobs.length,Atomics.exchange(next,0,jobs.length));
      paused=true;
      skipWarmup();
    }
    return paused;
  }
  // The last worker may be in a long fight. Check even when no result arrives.
  const timer=setInterval(()=>{
    try{poll();}
    catch(error){clearInterval(timer);reject(error);}
  },150);
  timer.unref();
  try{
    const write=(pair,index)=>{
      const seed=typeof jobs[index]==='number'?jobs[index]:jobs[index]?.seed;
      if(pair==null||seed!=null&&seed!==pair.seed)
        throw Error('采样结果缺失或开局种子不符');
      onPair(pair,index);
    };
    const control={queue,failure,pauseStartup,poll,expected:()=>expected,startService};
    const stats=await runPool(entry,jobs,workers,write,options,{services,fast},control);
    return {startupMs:0,...stats,paused};
  }finally{clearInterval(timer);}
}
