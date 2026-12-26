import { Worker } from 'node:worker_threads';
import { writeFileSync, mkdirSync,renameSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { installedModels,startPlacement } from '../lib/models.mjs';
import { version,validate,rank } from '../lib/study.mjs';

// Parallelism is across seeds. Within a seed the same worker runs all policies.
const extended=process.argv.includes('--confirm');
const config=validate({level:20,target:'total',goal:300,seed:extended?9301:8201,
  choices:extended?['alpha_full']:['band_bonus','pairs','alpha_econ','alpha_full'],
  count:extended?64:16,check:0},[]);
if(!installedModels().includes('alpha_full')) throw Error('请先运行 python setup_alpha.py');
const root=fileURLToPath(new URL('../runs/',import.meta.url));
mkdirSync(root,{recursive:true});
const name=Date.now()+'-'+randomUUID()+'.json';
const result={name,version,config,status:'running',rows:[],created:new Date().toISOString()};
const service=startPlacement();
const workers=new Set();
const blocks=[];
const shards=4;
const jobs=[];
try {
  const placementPort=await service.ready;
  for(let i=0;i<shards;i++){
    const count=config.count/shards;
    const part={...config,count,seed:config.seed+i*count};
    const w=new Worker(new URL('../lib/worker.mjs',import.meta.url),{workerData:{version,config:part,placementPort}});
    workers.add(w);
    const block=blocks[i]=[];
    jobs.push(new Promise((resolve,reject)=>{
      let timeout,done=false;
      function reset(){
        clearTimeout(timeout);
        timeout=setTimeout(()=>reject(Error('模拟超时')),120000);
        timeout.unref();
      }
      reset();
      w.on('error',reject);
      w.on('exit',code=>{
        clearTimeout(timeout);
        workers.delete(w);
        if(!done || block.length!==part.count*part.choices.length) reject(Error('模拟进程意外退出'));
        else resolve();
      });
      w.on('message',msg=>{
        reset();
        if(msg.row){
          const r=msg.row;
          block.push(r);
          console.log(r.seed,r.id,r.passed,r.total,r.hiddenCleared?'hidden':r.win?'main':'loss');
        }
        if(msg.done){done=true;w.terminate();} // worker may own an upstream service connector
      });
    }));
  }
  await Promise.all(jobs);
  result.rows=blocks.flat();
  result.status='done';
  const path=root+name;
  writeFileSync(path+'.tmp',JSON.stringify(result));
  renameSync(path+'.tmp',path);
  console.log(name);
  console.table(rank(config,result.rows));
} finally {
  for(const w of workers) w.terminate();
  service.close();
}
