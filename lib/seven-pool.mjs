import {Worker} from 'node:worker_threads';
import {installedModels,startPlacement,placementSettings} from './models.mjs';
import {version} from './study.mjs';

export function poolSize(total,workers,services,options={}){
  if(!Number.isInteger(total)||total<0||!Number.isInteger(workers)||workers<1||workers>20||
     !Number.isInteger(services)||services<1||services>4||services>workers)
    throw Error('无效的采样并发参数');
  if(options.probes)throw Error('固定线程探针不能使用动态调度');
  const threads=Math.min(total,workers);
  return {threads,count:Math.min(threads,services)};
}

// Keep the placement model at one state per inference. Multiple servers
// share work by worker, while workers claim complete jobs as they finish.
export async function sampleBatch(entry,seeds,workers,onPair,options={},tuning={}){
  return runPool(entry,seeds,workers,onPair,options,tuning);
}

// The web trainer can close the shared queue to new claims while jobs already
// running finish. Existing callers still require every result in the batch.
export async function runPool(entry,seeds,workers,onPair,options,tuning,control={}){
  const {threads,count}=poolSize(seeds.length,workers,tuning.services??1,options);
  const stats={completed:0,load:Array(threads).fill(0)};
  if(!threads||control.poll?.())return stats;
  if(!control.startService){
    const settings=placementSettings();
    if(settings.device!=='cpu'||settings.batch!==1)throw Error('对照采样仅使用 CPU 单条站位');
    if(!installedModels().includes('alpha_full'))throw Error('未安装完整模型');
  }
  const queue=control.queue??new SharedArrayBuffer(4),services=[],pool=[],seen=new Set();
  const wait=p=>control.failure?Promise.race([p,control.failure]):p;
  const expected=()=>control.expected?.()??seeds.length;
  let closing=false;
  const start=performance.now();
  try{
    for(let i=0;i<count;i++)services.push((control.startService??startPlacement)());
    const ready=Promise.all(services.map(s=>s.ready));
    const ports=await wait(control.pauseStartup?Promise.race([ready,control.pauseStartup]):ready);
    stats.startupMs=Math.round(performance.now()-start);
    if(control.poll?.())return stats;
    await wait(Promise.all(Array.from({length:threads},(_,i)=>new Promise((resolve,reject)=>{
      const workerData={version,placementPort:ports[i%count],workerIndex:i,seeds,options,queue,fast:!!tuning.fast};
      const w=new Worker(new URL(entry),{workerData});
      pool.push(w);
      let done=false,timer;
      function reset(){
        clearTimeout(timer);
        timer=setTimeout(()=>reject(Error('模拟线程未按时返回结果')),240000);
        timer.unref();
      }
      reset();
      w.on('error',reject);
      w.on('messageerror',reject);
      w.on('exit',()=>{clearTimeout(timer);if(!done)reject(Error('模拟线程提前退出'));});
      w.on('message',msg=>{
        if(closing||done)return;
        reset();
        if(msg==='done'){done=true;clearTimeout(timer);resolve();return;}
        try{
          const {index,outcome}=msg;
          if(!Number.isInteger(index)||index<0||index>=expected()||seen.has(index))
            throw Error('采样序号无效或重复');
          seen.add(index);
          onPair(outcome,index);
          stats.completed++;
          stats.load[i]++;
          control.poll?.();
        }catch(e){reject(e);}
      });
    }))));
    if(stats.completed!==expected())throw Error('采样不完整');
    return stats;
  }finally{
    closing=true;
    try{await Promise.all(pool.map(w=>w.terminate()));}
    finally{for(const s of services)s.close();}
  }
}
